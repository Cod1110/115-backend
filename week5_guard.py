import json
from pathlib import Path

import requests
from week4_multi_tools import dispatch, fail, ok

ROOT = (Path(__file__).parent / "data").resolve()


def guarded(name, arguments, dry_run=False):
    try:
        args = json.loads(arguments)
    except (ValueError, TypeError):
        return fail(name, "bad_arguments_json", "expected JSON")
    if name == "http_get":
        if args != {"url": "https://example.com/"}:
            return fail(name, "denied", "URL not allowed")
        if dry_run:
            return ok(name, {"preview": True})
        try:
            resp = requests.get(args["url"], timeout=10, allow_redirects=False)
        except requests.Timeout:
            return fail(name, "timeout", "GET timed out")
        except requests.RequestException:
            return fail(name, "connection_error", "GET failed")
        return ok(name, {"status_code": resp.status_code,
                         "body_summary": resp.text[:120]})
    if name != "read_file":
        return fail(name, "denied", "tool not allowed")
    try:
        path = args["path"]
        if not isinstance(path, str) or set(args) != {"path"}:
            raise ValueError
        target = (ROOT / path).resolve()
        target.relative_to(ROOT)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        return fail(name, "denied", "invalid arguments or outside data")
    if target.suffix != ".txt":
        return fail(name, "denied", "only .txt files")
    if dry_run:
        return ok(name, {"preview": True})
    return dispatch(name, json.dumps({"path": str(target)}))


def record(stream, step, event, **fields):
    print(json.dumps(dict(step=step, event=event, **fields)), file=stream)


if __name__ == "__main__":
    cases = [("notes.txt", False), ("../notes.txt", False),
             ("notes.txt", True), ("missing.txt", False)]
    with open("trace.jsonl", "w", encoding="utf-8") as stream:
        for step, (path, preview) in enumerate(cases, 1):
            result = guarded("read_file", json.dumps({"path": path}), preview)
            outcome = "preview" if preview else "read"
            if not result["ok"]:
                outcome = result["error"]["type"]
            record(stream, step, "tool", tool="read_file",
                   path=path, outcome=outcome)
