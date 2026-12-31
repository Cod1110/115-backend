import json
import os

import requests
from week5_guard import guarded, record

API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "minimaxai/minimax-m3.1-flash"
MODEL = os.getenv("MODEL", MODEL)
MAX_STEPS = int(os.getenv("MAX_STEPS", "6"))
TIMEOUT = int(os.getenv("TIMEOUT", "60"))
if MAX_STEPS < 1 or TIMEOUT < 1:
    raise ValueError("MAX_STEPS and TIMEOUT must be positive")
MAX_REPEAT = int(os.getenv("MAX_REPEAT", "2"))
if MAX_REPEAT < 1:
    raise ValueError("MAX_REPEAT must be positive")

HTTP_GET_SCHEMA = {
    "type": "function",
    "function": {
        "name": "http_get",
        "description": "Fetch only https://example.com/",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Absolute http(s) URL to fetch.",
                }
            },
            "required": ["url"],
        },
    },
}

READ_FILE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a .txt file relative to data/",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file, relative to the working directory.",
                }
            },
            "required": ["path"],
        },
    },
}


def http_get(url):
    resp = requests.get(url, timeout=10)
    return {"status_code": resp.status_code, "body_summary": resp.text[:120]}


def read_file(path):
    with open(path, encoding="utf-8") as handle:
        return {"path": path, "text": handle.read()[:200]}


TOOLS = {
    "http_get": {"schema": HTTP_GET_SCHEMA, "handler": http_get},
    "read_file": {"schema": READ_FILE_SCHEMA, "handler": read_file},
}

TOOL_SCHEMAS = [tool["schema"] for tool in TOOLS.values()]


def ok(tool, result):
    return {"ok": True, "tool": tool, "result": result}


def fail(tool, error_type, message, **extra):
    return {"ok": False, "tool": tool, "error": {"type": error_type, "message": message, **extra}}


def dispatch(name, arguments):
    tool = TOOLS.get(name)
    if tool is None:
        return fail(name, "unknown_tool", f"no tool named {name}", available=sorted(TOOLS))

    try:
        args = json.loads(arguments)
    except json.JSONDecodeError as exc:
        return fail(name, "bad_arguments_json", str(exc), received=arguments[:200])

    if not isinstance(args, dict):
        return fail(
            name, "bad_arguments_json", "arguments must be a JSON object", received=arguments[:200]
        )

    required = tool["schema"]["function"]["parameters"].get("required", [])
    missing = [key for key in required if key not in args]
    if missing:
        return fail(
            name,
            "missing_argument",
            f"missing: {', '.join(missing)}",
            expected=required,
            received=list(args),
        )

    try:
        return ok(name, tool["handler"](**args))
    except FileNotFoundError:
        return fail(name, "file_not_found", f"no file at {args.get('path')}", path=args.get("path"))
    except requests.Timeout:
        return fail(name, "timeout", "the server accepted the connection but never answered")
    except requests.RequestException as exc:
        return fail(name, "connection_error", str(exc), url=args.get("url"))
    except Exception as exc:
        return fail(name, "tool_crashed", f"{type(exc).__name__}: {exc}")


def call_model(messages, stream, step):
    api_key = os.environ["NVIDIA_API_KEY"]
    record(stream, step, "request", messages=len(messages))
    resp = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": MODEL,
            "messages": messages,
            "tools": TOOL_SCHEMAS,
            "max_tokens": 512,
            "temperature": 1,
            "top_p": 0.95,
        },
        timeout=TIMEOUT,
    )
    record(stream, step, "response", status=resp.status_code)
    print("status:", resp.status_code)
    data = resp.json()
    if not resp.ok:
        print("error:", data.get("error", data))
        raise SystemExit(1)
    return data["choices"][0]["message"]


def run(task, stream, dry_run=False):
    messages = [{"role": "user", "content": task}]
    seen = {}

    for step in range(1, MAX_STEPS + 1):
        before = len(messages)
        try:
            message = call_model(messages, stream, step)
        except requests.Timeout:
            record(stream, step, "stop", reason="timeout")
            return None
        calls = message.get("tool_calls") or []

        if not calls:
            record(stream, step, "stop", reason="final")
            print(f"step {step} final  messages {before}  stop: no tool_calls")
            print("reply:", message.get("content"))
            return message.get("content")

        messages.append(message)
        for call in calls:
            name = call["function"]["name"]
            try:
                key = (name, json.dumps(json.loads(call["function"]["arguments"]), sort_keys=True))
            except (ValueError, TypeError):
                key = (name, str(call["function"]["arguments"]))
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > MAX_REPEAT:
                record(stream, step, "stop", reason="repeat_limit")
                print(f"step {step} stop  repeat_limit  {name}")
                return None
            result = guarded(name, call["function"]["arguments"], dry_run)
            record(stream, step, "tool", tool=name, call_id=call["id"],
                   ok=result["ok"], preview=result.get("result", {}).get("preview", False),
                   error=result.get("error", {}).get("type"))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            print(
                f"step {step} tool_call  {result['tool']}  ok {result['ok']}"
                f"  messages {before} -> {len(messages)}"
            )

    record(stream, step, "stop", reason="max_steps")
    print(f"max_steps {MAX_STEPS} reached  messages {len(messages)}")
    return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    with open("demo.jsonl", "w", encoding="utf-8") as stream:
        run(args.task, stream, dry_run=args.dry_run)
