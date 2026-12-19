"""Eventos públicos do turno. Não registrar conteúdo, argumentos, comandos ou saídas."""
import re
import unicodedata

from core.desktop import check_visible
from core.desktop_rpc import DesktopError

ACTIVITY = {
    "reasoning": "Analisando o pedido", "plan": "Preparando o plano",
    "agentMessage": "Escrevendo a resposta", "webSearch": "Pesquisando na web",
    "commandExecution": "Executando uma verificação", "fileChange": "Atualizando arquivos",
    "mcpToolCall": "Consultando uma ferramenta", "dynamicToolCall": "Usando uma ferramenta",
    "contextCompaction": "Organizando o contexto", "imageView": "Analisando uma imagem",
}
PROJECT = {"list": "Listando arquivos", "read": "Lendo arquivo", "search": "Pesquisando no projeto",
           "create": "Criando arquivo", "replace": "Editando arquivo", "check": "Verificando o projeto",
           "commit": "Registrando alterações"}
# Descartar toda a seção em caso de dúvida, inclusive em credenciais divididas entre deltas.
PRIVATE = re.compile(
    r"(?i)@|[/\\\x00-\x08\x0b-\x1f\x7f<>{}\[\]\x60$|=]|"
    r"\b(?:password|passwd|passphrase|secret|token|senha|segredo|credencia[il]|bearer|authorization|"
    r"api[ _-]?key|chave|oauth|private key|cookie|ssh|powershell|pwsh|cmd|curl|wget|sudo|"
    r"git |npm |dotnet |python |bash |sk-|gh[pousr]_|github_pat_|akia)|"
    r"(?:\w[.-]?){28,}|\d{6,}|\w+\.[a-z]{2,}\b|\.env\b|-----"
)


def safe_section(value):
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    try:
        text = unicodedata.normalize("NFKC", check_visible(value))
        if PRIVATE.search(check_visible(text)) or any(
                unicodedata.category(c) in ("Cf", "Cs") for c in text):
            return ""
    except DesktopError:
        return ""
    text = " ".join(text.replace("**", "").split())
    return text if len(text) <= 480 else text[:480].rsplit(" ", 1)[0] + "…"


class LiveProgress:
    """Vive apenas no medidor em memória até o final do turno confirmado."""
    def __init__(self, summaries):
        self.summaries = summaries
        self.active = {}
        self.waiting = ""
        self.recent = []
        self.summary = ""
        self.reason = None
        self.index = -1
        self.buffer = None

    def clear(self):
        self.active.clear()
        self.waiting = ""
        self.recent.clear()
        self.summary = ""
        self.reason = self.buffer = None
        self.summaries = False

    def event(self, method, p):
        if method in ("item/reasoning/summaryPartAdded", "item/reasoning/summaryTextDelta"):
            self._part(method, p)
            return
        if method not in ("item/started", "item/completed"):
            return
        item = p.get("item")
        if not isinstance(item, dict):
            return
        key, kind = item.get("id"), item.get("type")
        if (not isinstance(key, str) or not 0 < len(key) <= 150 or
                not isinstance(kind, str) or kind not in ACTIVITY):
            return
        if method == "item/started":
            if len(self.active) >= 12 or key in self.active:
                return
            label = ACTIVITY[kind]
            if kind == "mcpToolCall" and item.get("server") == "telecode" and item.get("tool") == "project":
                args = item.get("arguments")
                if isinstance(args, dict) and isinstance(args.get("op"), str):
                    label = PROJECT.get(args["op"], label)
            self.active[key] = (kind, label)
            if kind == "reasoning" and self.summaries:
                self.reason, self.index, self.buffer = key, -1, None
            return
        current = self.active.get(key)
        if not current or current[0] != kind:
            return
        del self.active[key]
        if kind == "reasoning" and key == self.reason:
            # Só publicar uma seção completa. O campo content nunca é usado.
            parts = item.get("summary")
            if isinstance(parts, list) and parts:
                self.summary = safe_section(parts[-1])
            elif self.buffer:
                self.summary = safe_section(self.buffer)
            self.reason = self.buffer = None
        if kind not in ("reasoning", "agentMessage") and item.get("status") not in ("failed", "declined"):
            self.recent = [s for s in self.recent if s != current[1]][-1:] + [current[1]]

    def _part(self, method, p):
        idx = p.get("summaryIndex")
        if (not self.summaries or not self.reason or p.get("itemId") != self.reason
                or type(idx) is not int or idx < 0 or idx < self.index):
            return
        if idx != self.index:
            if self.buffer:
                self.summary = safe_section(self.buffer)
            self.index, self.buffer = idx, ""
        if method == "item/reasoning/summaryTextDelta" and self.buffer is not None:
            delta = p.get("delta")
            if isinstance(delta, str) and len(delta) + len(self.buffer) <= 2048:
                self.buffer += delta
            else:
                self.buffer = None
