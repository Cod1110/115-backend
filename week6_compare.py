import json
import os
import sys

import harness


def stand_in(messages, stream, step):
    n = len([m for m in messages if m["role"] == "tool"])
    if n < 5:
        return {"role": "assistant", "content": None,
                "tool_calls": [{"id": f"call_{n + 1}", "type": "function",
                                "function": {"name": "read_file",
                                             "arguments": json.dumps({"path": "notes.txt"})}}]}
    return {"role": "assistant", "content": "done"}


label = sys.argv[1]
harness.MAX_REPEAT = int(sys.argv[2])
harness.MAX_STEPS = 8
harness.call_model = stand_in
with open(f"compare_{label}.jsonl", "w", encoding="utf-8") as stream:
    harness.run("Read notes.txt over and over.", stream)
