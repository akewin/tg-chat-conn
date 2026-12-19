"""Um turno fixo em memória. Nunca retomar, listar ou escrever em conversas reais."""
from pathlib import Path
from uuid import uuid4

from core.desktop_rpc import DesktopError, canonical_id
from core.usage_rpc import UsageRPC

MODEL = "gpt-6-luna"
DISABLED = ("apps plugins hooks shell_tool unified_exec memories multi_agent shell_snapshot "
            "skill_mcp_dependency_install sleep_tool tool_suggest in_app_browser unbounded_connection_retries "
            "image_generation goals browser_use computer_use fast_mode code_mode_host view_image "
            "incremental_tools incremental_tools_legacy").split()


def restrict_tools(command):
    """Restringir ferramentas sem sobrescrever o modelo ou esforço de uma conversa."""
    for name in DISABLED:
        command.extend(["-c", f"features.{name}=false"])
    for value in ("features.skip_host_skill_discovery=true", 'web_search="disabled"', "mcp_servers={}",
                  "notify=[]", "project_doc_max_bytes=0", "analytics.enabled=false"):
        command.extend(["-c", value])


def restrict(command):
    restrict_tools(command)
    command.extend(["-c", 'model_reasoning_effort="low"', "-c", 'service_tier="default"'])


class CycleRPC(UsageRPC):
    tid = None
    started = False
    tokens = None

    async def prepare(self, cwd):
        if self.tid or any(cwd.iterdir()):
            raise DesktopError("Ambiente indisponível para o ciclo.")
        models = await self._request("model/list", dict(limit=100, includeHidden=False))
        if not any(x["model"] == MODEL and any(y["reasoningEffort"] == "low"
                   for y in x["supportedReasoningEfforts"]) for x in models["data"]):
            raise DesktopError("GPT-6 Luna em esforço baixo indisponível.")
        info = await self._request("thread/start", dict(
            ephemeral=True, environments=[], cwd=str(cwd), sandbox="read-only", approvalPolicy="on-request",
            model=MODEL, allowProviderModelFallback=False, baseInstructions="Reply only OK. Do not use tools.",
            developerInstructions="No tools.", dynamicTools=[], useSearchMcp=False))
        self.accept(info, cwd)

    def accept(self, info, cwd):
        t = info["thread"]
        if (self.tid or t.get("ephemeral") is not True or t.get("path") or t.get("turns")
                or not canonical_id(t["id"]) or t["sessionId"] != t["id"] or t.get("parentThreadId")
                or t.get("attachedToThreadId") or t.get("forkedFromId") or t["status"]["type"] != "idle"
                or info["model"] != MODEL or info["modelProvider"] != "openai" or t["modelProvider"] != "openai"
                or info["reasoningEffort"] != "low" or info.get("serviceTier") not in (None, "default")
                or info["approvalPolicy"] != "on-request" or info["sandbox"]["type"] != "readOnly"
                or info.get("instructionSources") or info.get("runtimeWorkspaceRoots")
                or not cwd.samefile(t["cwd"]) or not cwd.samefile(info["cwd"]) or any(cwd.iterdir())):
            raise DesktopError("O servidor não confirmou o isolamento.")
        self.tid = t["id"]

    async def _receive(self):
        event = await super()._receive()
        if self.tid and event.get("method") == "account/updated":
            raise DesktopError("Sessão alterada.")
        return event

    async def once(self):
        if self.started or not self.tid:
            raise DesktopError("Execução de ciclo recusada.")
        self.started = True
        result = await self._request("turn/start", dict(
            threadId=self.tid, clientUserMessageId=str(uuid4()), input=[dict(type="text", text="OK")],
            model=MODEL, effort="low", environments=[], serviceTierForTurn="default"))
        turn = result["turn"]["id"]
        ok = False
        while True:
            msg = await self._receive()
            p, method = msg.get("params") or {}, msg.get("method")
            if method == "turn/completed":
                return bool(ok and turn and p["turn"]["id"] == turn and p["threadId"] == self.tid
                            and p["turn"]["status"] == "completed")
            if method not in ("thread/tokenUsage/updated", "item/completed"):
                continue
            if p.get("threadId") != self.tid or p.get("turnId") != turn:
                raise DesktopError("Evento fora do ciclo.")
            if method == "thread/tokenUsage/updated":
                data = p["tokenUsage"]["total"]
                values = [data["inputTokens"], data["outputTokens"]]
                if all(type(v) is int and v >= 0 for v in values):
                    self.tokens = sum(values)
            elif p["item"]["type"] == "agentMessage":
                ok = p["item"]["text"].strip() == "OK"
            elif p["item"]["type"] not in ("userMessage", "reasoning"):
                raise DesktopError("Atividade inesperada no ciclo.")
