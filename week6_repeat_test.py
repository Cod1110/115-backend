import json

import harness


def make_stand_in(script):
    def stand_in(messages, stream, step):
        n = len([m for m in messages if m["role"] == "tool"])
        if n < len(script):
            return {"role": "assistant", "content": None,
                    "tool_calls": [{"id": f"call_{n + 1}", "type": "function",
                                    "function": {"name": "read_file",
                                                 "arguments": json.dumps({"path": script[n]})}}]}
        return {"role": "assistant", "content": "done"}
    return stand_in


cases = {
    "same_file_repeated": ["notes.txt"] * 5,
    "two_different_files": ["notes.txt", "missing.txt"],
}

with open("repeat_trace.jsonl", "w", encoding="utf-8") as stream:
    for name, script in cases.items():
        harness.call_model = make_stand_in(script)
        harness.record(stream, 0, "case", name=name)
        harness.run("test", stream)
