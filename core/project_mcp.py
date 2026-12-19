"""Adaptador MCP stdio isolado. Repassa chamadas ao bot sem interpretar comandos."""
import json
import os
import socket
import sys

OPS = ["list", "read", "search", "replace", "create", "check", "commit"]
DESCRIPTION = ("Use for project work. list(path=directory or empty), read(path, line=1), "
               "search(path=directory or empty, text=literal). In development only: "
               "replace(path, old=exact unique fragment, text=replacement), create(path,text). "
               "check(text=python-test, python-build, dotnet-test, dotnet-build, npm-test, npm-build or git-check), "
               "commit(text=message, only tracked files changed in this turn). "
               "Paths are relative. Each edit requires a single-use review. Limit 16000 characters combined "
               "(path + old + text). Prefer minimal unique edits. Reviews are automatically paginated. "
               "Never repeat refused writes or run tools outside this project interface. Checks and commits require PC consent.")
if os.environ.get("TC_LEVEL") != "2":
    OPS = OPS[:3]
    DESCRIPTION = DESCRIPTION.split(" In development")[0] + " Read only. Use relative paths."
TOOL = dict(name="project", description=DESCRIPTION, inputSchema={
    "type":"object", "additionalProperties":False, "required":["op"],
    "properties":{"op":{"type":"string","enum":OPS}, "path":{"type":"string"},
                  "line":{"type":"integer"}, "old":{"type":"string"}, "text":{"type":"string"}}})


def request(method, params):
    if method == "initialize":
        return dict(protocolVersion=params["protocolVersion"], capabilities={"tools":{}},
                    serverInfo={"name":"telecode","version":"1.33.1"})
    if method == "tools/list":
        return {"tools":[TOOL]}
    if method == "ping":
        return {}
    if method != "tools/call" or params.get("name") != TOOL["name"]:
        raise ValueError()
    try:
        packet = json.dumps([os.environ["TC_KEY"], params["arguments"]]).encode() + b"\n"
        with socket.create_connection(("127.0.0.1", int(os.environ["TC_PORT"])), timeout=170) as channel:
            channel.sendall(packet)
            ok, text = json.loads(channel.makefile("rb").readline(262144))
    except Exception:
        ok, text = False, "Operation unavailable. Do not retry writes."
    return {"content":[{"type":"text","text":text}],"isError":not ok}


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if "id" not in message:
            continue
        response = dict(jsonrpc="2.0", id=message["id"])
        try:
            response["result"] = request(message["method"], message.get("params", {}))
        except Exception:
            response["error"] = dict(code=-32601, message="Unsupported request")
        print(json.dumps(response), flush=True)
