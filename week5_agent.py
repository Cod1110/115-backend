import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests

# ---------- 設定（全部可由環境變數覆蓋；API key 只從環境讀，不印、不記錄）----------
API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = os.environ.get("MODEL", "minimaxai/minimax-m3.1-flash")
MAX_STEPS = int(os.environ.get("MAX_STEPS", "6"))
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "10"))
MODEL_TIMEOUT = float(os.environ.get("MODEL_TIMEOUT", "60"))
WORKDIR = Path(os.environ.get("WORKDIR", ".")).resolve()
TRACE_PATH = os.environ.get("TRACE_PATH", "trace.jsonl")
ALLOWED_HOSTS = {
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS", "example.com,example.org,127.0.0.1,localhost"
    ).split(",")
    if host.strip()
}

DEFAULT_TASK = "先讀 notes.txt；讀不到就抓 https://example.com，並說明兩次結果的差別。"


class RunError(Exception):
    """整個 run 必須停止（例如模型 API 失敗）。"""


class GuardError(Exception):
    """工具呼叫越權，被護欄拒絕。"""


# ---------- trace ----------
def short(value, limit=200):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "..."


class Trace:
    def __init__(self, path):
        self.run_id = uuid.uuid4().hex[:8]
        self.file = open(path, "a", encoding="utf-8")

    def event(self, step, kind, **data):
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "run_id": self.run_id,
            "step": step,
            "type": kind,
            **data,
        }
        self.file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.file.flush()

    def close(self):
        self.file.close()


# ---------- 工具 schema ----------
HTTP_GET_SCHEMA = {
    "type": "function",
    "function": {
        "name": "http_get",
        "description": "Fetch a URL over HTTP GET. Return the status code and a short body summary. Only allowed hosts can be fetched; redirects are not followed.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Absolute http(s) URL to fetch."}
            },
            "required": ["url"],
        },
    },
}

READ_FILE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a UTF-8 text file inside the working directory. Return the first 200 characters. Paths outside the working directory are denied.",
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


# ---------- 護欄：執行前檢查，通過才回傳「預計動作」----------
def guard_read_file(path):
    if not isinstance(path, str):
        raise GuardError("path must be a string")
    target = (WORKDIR / path).resolve()  # resolve 會展開 ../ 和 symlink
    if not target.is_relative_to(WORKDIR):
        raise GuardError("path is outside the working directory")
    relative = target.relative_to(WORKDIR)
    if any(part == ".git" or part.startswith(".env") for part in relative.parts):
        raise GuardError("secret and version-control files are not readable")
    return {"action": "read_file", "path": relative.as_posix()}


def guard_http_get(url):
    if not isinstance(url, str):
        raise GuardError("url must be a string")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise GuardError("only http(s) URLs are allowed")
    if parsed.hostname not in ALLOWED_HOSTS:
        raise GuardError(f"host not in ALLOWED_HOSTS: {parsed.hostname}")
    return {"action": "http_get", "url": url}


# ---------- 工具實作 ----------
def http_get(url):
    resp = requests.get(url, timeout=HTTP_TIMEOUT, allow_redirects=False)
    result = {"status_code": resp.status_code, "body_summary": resp.text[:120]}
    if 300 <= resp.status_code < 400:
        result["location"] = short(resp.headers.get("Location", ""), 200)
    return result


def read_file(path):
    target = (WORKDIR / path).resolve()
    with open(target, encoding="utf-8") as handle:
        return {"path": Path(path).as_posix(), "text": handle.read(200)}


TOOLS = {
    "http_get": {"schema": HTTP_GET_SCHEMA, "guard": guard_http_get, "handler": http_get},
    "read_file": {"schema": READ_FILE_SCHEMA, "guard": guard_read_file, "handler": read_file},
}
TOOL_SCHEMAS = [tool["schema"] for tool in TOOLS.values()]


# ---------- 統一信封 ----------
def ok(tool, result):
    return {"ok": True, "tool": tool, "result": result}


def fail(tool, error_type, message, **extra):
    return {"ok": False, "tool": tool, "error": {"type": error_type, "message": message, **extra}}


def dispatch(name, arguments, trace, step, dry_run=False):
    trace.event(step, "tool_call", tool=name, arguments=short(arguments))

    def done(result):
        trace.event(
            step,
            "tool_result",
            tool=name,
            ok=result["ok"],
            error_type=None if result["ok"] else result["error"]["type"],
            summary=short(result),
        )
        return result

    tool = TOOLS.get(name)
    if tool is None:
        return done(fail(name, "unknown_tool", f"no tool named {name}", available=sorted(TOOLS)))

    try:
        args = json.loads(arguments)
    except json.JSONDecodeError as exc:
        return done(fail(name, "bad_arguments_json", str(exc), received=arguments[:200]))

    if not isinstance(args, dict):
        return done(
            fail(name, "bad_arguments_json", "arguments must be a JSON object", received=arguments[:200])
        )

    required = tool["schema"]["function"]["parameters"].get("required", [])
    missing = [key for key in required if key not in args]
    if missing:
        return done(
            fail(
                name,
                "missing_argument",
                f"missing: {', '.join(missing)}",
                expected=required,
                received=list(args),
            )
        )

    try:
        plan = tool["guard"](**args)  # 先過護欄，dry-run 也一樣會檢查
        if dry_run:
            trace.event(step, "dry_run_skip", tool=name, plan=plan)
            return done(ok(name, {"dry_run": True, "would_run": plan}))
        return done(ok(name, tool["handler"](**args)))
    except GuardError as exc:
        trace.event(step, "guard_denied", tool=name, reason=str(exc))
        return done(fail(name, "permission_denied", str(exc), received=short(args)))
    except FileNotFoundError:
        return done(fail(name, "file_not_found", f"no file at {args.get('path')}", path=args.get("path")))
    except requests.Timeout:
        return done(fail(name, "timeout", "the server accepted the connection but never answered"))
    except requests.RequestException as exc:
        return done(fail(name, "connection_error", str(exc), url=args.get("url")))
    except Exception as exc:
        return done(fail(name, "tool_crashed", f"{type(exc).__name__}: {exc}"))


# ---------- 模型呼叫 ----------
def call_model(messages, trace, step):
    api_key = os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        raise RunError("NVIDIA_API_KEY is not set")

    trace.event(step, "model_request", model=MODEL, messages=len(messages), tools=sorted(TOOLS))
    try:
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
            timeout=MODEL_TIMEOUT,
        )
    except requests.RequestException as exc:
        trace.event(step, "model_error", error=short(f"{type(exc).__name__}: {exc}"))
        raise RunError("model request failed")

    try:
        data = resp.json()
    except ValueError:
        data = {}

    if not resp.ok:
        trace.event(step, "model_error", status=resp.status_code, error=short(data.get("error", data)))
        raise RunError(f"model API returned {resp.status_code}")

    choice = data["choices"][0]
    message = choice["message"]
    calls = message.get("tool_calls") or []
    trace.event(
        step,
        "model_response",
        status=resp.status_code,
        finish_reason=choice.get("finish_reason"),
        usage=data.get("usage"),
        tool_calls=[call["function"]["name"] for call in calls],
        content=short(message.get("content") or "", 120),
    )
    return message


# ---------- 迴圈 ----------
def run(task, dry_run, trace):
    messages = [{"role": "user", "content": task}]
    trace.event(
        0,
        "run_start",
        task=short(task),
        model=MODEL,
        max_steps=MAX_STEPS,
        http_timeout=HTTP_TIMEOUT,
        workdir=WORKDIR.name,
        allowed_hosts=sorted(ALLOWED_HOSTS),
        dry_run=dry_run,
    )
    step = 0
    stop = "max_steps"
    try:
        for step in range(1, MAX_STEPS + 1):
            message = call_model(messages, trace, step)
            calls = message.get("tool_calls") or []

            if not calls:
                stop = "final_answer"
                print(f"step {step} final  messages {len(messages)}  stop: no tool_calls")
                print("reply:", message.get("content"))
                break

            messages.append(message)
            for call in calls:
                result = dispatch(
                    call["function"]["name"], call["function"]["arguments"], trace, step, dry_run
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
                line = f"step {step} tool_call  {result['tool']}  ok {result['ok']}"
                if not result["ok"]:
                    line += f"  error.type {result['error']['type']}"
                print(line)
    except RunError as exc:
        stop = "run_error"
        print("run error:", exc)

    if stop == "max_steps":
        print(f"max_steps {MAX_STEPS} reached  messages {len(messages)}")
    trace.event(step, "run_end", stop_reason=stop, messages=len(messages))
    return 0 if stop == "final_answer" else 1


def main():
    parser = argparse.ArgumentParser(description="Week 5 agent with trace and guardrails")
    parser.add_argument("task", nargs="?", default=DEFAULT_TASK)
    parser.add_argument("--dry-run", action="store_true", help="只顯示預計動作，不實際執行工具")
    args = parser.parse_args()

    trace = Trace(TRACE_PATH)
    try:
        code = run(args.task, args.dry_run, trace)
    finally:
        trace.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
