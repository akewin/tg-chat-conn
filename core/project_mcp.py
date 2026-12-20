"""Adaptador MCP stdio isolado. Repassa chamadas ao bot sem interpretar comandos."""
import json
import os
import socket
import sys

OPS = ["list", "read", "search", "replace", "create", "check", "commit"]
DESCRIPTION = ("Local project access via MCP independent of shell. Relative paths. list(path), read(path,line=1,count=200), "
               "search(path,text=literal). Empty path=root.")
if os.environ.get("TC_LEVEL") in ("2", "3"):
    DESCRIPTION += (" replace(path,old=unique,text) or replace(path,edits=[{old,text},...]) for 2-8 disjoint edits. create(path,text). "
                    "16000 chars total. "
                    "One single-use approval per write. "
                    "check(text=python-test|python-build|dotnet-test|dotnet-build|dotnet-postgres|npm-test|npm-build|git-check), "
                    "commit(text=message,tracked turn files). "
                    "dotnet-postgres requires opt-in, disposable local DB via SPOROS_TEST_POSTGRES. Checks and commits require single-use approval.")
else:
    OPS = OPS[:3]
    DESCRIPTION += " Read only."
TOOL = dict(name="project", description=DESCRIPTION, inputSchema={
    "type":"object", "additionalProperties":False, "required":["op"],
    "properties":{"op":{"type":"string","enum":OPS}, "path":{"type":"string"},
                  "line":{"type":"integer"}, "count":{"type":"integer","minimum":1,"maximum":200}, "old":{"type":"string"}, "text":{"type":"string"}}})


if "replace" in OPS:
    TOOL["inputSchema"]["properties"]["edits"] = {
        "type":"array", "minItems":2, "maxItems":8, "items":{
            "type":"object", "additionalProperties":False, "required":["old","text"],
            "properties":{"old":{"type":"string"},"text":{"type":"string"}}}}


def request(method, params):
    if method == "initialize":
        return dict(protocolVersion=params["protocolVersion"], capabilities={"tools":{}},
                    serverInfo={"name":"telecode","version":"1.37.0"})
    if method == "tools/list":
        return {"tools":[TOOL]}
    if method == "ping":
        return {}
    if method != "tools/call" or params.get("name") != TOOL["name"]:
        raise ValueError()
    try:
        packet = json.dumps([os.environ["TC_KEY"], params["arguments"]]).encode() + b"\n"
        with socket.create_connection(("127.0.0.1", int(os.environ["TC_PORT"])), timeout=2535) as channel:
            channel.sendall(packet)
            ok, text = json.loads(channel.makefile("rb").readline(262144))
    except Exception:
        ok, text = False, "Communication failure. Operation outcome unknown."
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
