"""Política da instância Windows. Cada processo atende um único pareamento."""
import logging
import sqlite3
import time
from contextlib import closing
from datetime import datetime

from core.command_names import command_ref
from config import DATA_DIR
from core.desktop_rpc import DesktopError

LEVELS = ("Padrão", "Protegido", "Restrito")
EDIT_ERRORS = {
    "remote_timeout": "Tempo de execução esgotado. Confira os efeitos parciais antes de repetir.",
    "remote_binary": "Executável do comando alterado durante a revisão. Nada executado.",
    "remote_names": "Nome de arquivo ou diretório alterado durante a revisão. Nada executado.",
    "remote_acl": "Permissão ou atributo alterado durante a revisão. Nada executado.",
    "remote_profile": "O teste exige perfil PostgreSQL local autorizado e binários instalados no PC.",
    "remote_budget": "Tempo restante do turno insuficiente. Nada executado.",
    "remote_watch": "Não foi possível monitorar a pasta. Comando bloqueado.",
    "remote_no": "Comando recusado pelo usuário. Nada executado.",
    "remote_changed": "Projeto ou comando alterado durante a revisão. Nada executado.",
    "edit_overlap": "As substituições se sobrepõem no arquivo original. Nada gravado.",
    "edit_size": "Edição acima de 16.000 caracteres no total de caminho, trecho original e substituição.",
    "edit_pages": "Prévia acima de 16 partes.",
    "edit_missing": "Trecho original não encontrado.",
    "edit_many": "Trecho repetido no arquivo. A substituição exige uma correspondência única.",
    "edit_same": "Edição sem diferença ou sem trecho original.",
    "edit_changed": "Arquivo alterado durante a revisão. Nada gravado pelo bot.",
    "review_invalid": "Destino da revisão não confirmado.",
    "review_expired": "Revisão expirada ou destino alterado. Nada gravado.",
    "review_no": "Edição recusada pelo usuário. Nada gravado.",
    "rpc_request": "O Codex solicitou uma interação não suportada durante o turno.",
    "rpc_closed": "O canal do Codex encerrou antes da confirmação do turno.",
    "rpc_invalid": "Evento inválido ou grande demais no canal do Codex.",
    "rpc_turn": "Evento final de outra conversa ou turno.",
}
EVENTS = {**EDIT_ERRORS, "mode3": "PC · Desenvolvimento remoto autorizado",
          "remote_check": "Telegram · verificação autorizada", "remote_commit": "Telegram · commit autorizado",
          "cycles": "Ciclos · configuração alterada", "cycle_attempt": "Ciclos · tentativa reservada",
          "tool_read": "Projeto · consulta", "tool_approved": "Edição autorizada uma vez",
          "tool_write": "Projeto · edição gravada", "tool_denied": "Projeto · operação recusada ou falha",
          "tool_local": "Comando autorizado no PC", "tool_failed": "Comando · falha", "tool_done": "Comando · concluído",
          "mode0": "Projeto · Conversa", "mode1": "PC · Análise autorizada", "mode2": "PC · Desenvolvimento autorizado",
          "private": "Privado · identidade confirmada", "group": "Grupo · identidade confirmada",
          "deny_private": "Privado · acesso recusado", "deny_group": "Grupo · acesso recusado",
          "expired": "Sessão expirada · acesso recusado", "revoke": "Revogação solicitada",
          "pause": "Bloqueio temporário", "resume": "Bloqueio encerrado", "grant": "Sessão liberada no PC",
          "standard": "Nível Padrão", "protected": "Nível Protegido", "strict": "Nível Restrito",
          "cleanup": "Token legado removido", "timeout": "Sessão encerrada"}
LOCAL_EVENTS = frozenset(("pause", "resume", "grant", "standard", "protected", "strict", "cleanup", "timeout"))


class Audit:
    """Somente eventos enumerados. Nenhum identificador, parâmetro ou texto livre."""
    def __init__(self, path=DATA_DIR / "security.sqlite"):
        self.path = path

    def _open(self):
        if self.path.resolve() != self.path or (self.path.exists() and self.path.stat().st_nlink != 1):
            raise ValueError("Auditoria indisponível")
        return sqlite3.connect(self.path, timeout=1)

    def history(self, event=None):
        if event is not None and event not in EVENTS:
            raise ValueError("Evento desconhecido")
        now = int(time.time())
        with closing(self._open()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS access(at INTEGER NOT NULL, event TEXT NOT NULL)")
            if event:
                db.execute("INSERT INTO access VALUES(?,?)", (now, event))
            db.execute("DELETE FROM access WHERE at < ? OR rowid <= "
                       "(SELECT rowid FROM access ORDER BY rowid DESC LIMIT 1 OFFSET 500)", (now - 30*86400,))
            if event:
                return
            return [(at, code) for at, code in db.execute(
                "SELECT at,event FROM access ORDER BY rowid DESC") if code in EVENTS]

    def summary(self):
        rows = self.history()
        denied = sum(code in ("deny_private", "deny_group", "expired", "tool_denied") for _, code in rows)
        return [f"{len(rows)} eventos · {denied} recusas"] + [
            datetime.fromtimestamp(at).strftime("%d/%m  %H:%M:%S") + "    " + EVENTS[code]
            for at, code in rows]


class Policy:
    def __init__(self, level=0, until=0, audit=None):
        if type(level) is not int or level not in range(3) or type(until) is not int:
            raise ValueError("Nível inválido")
        self.level, self.until, self.audit = level, until, audit
        remain = until - time.time()
        if level == 2 and not 0 < remain <= 901:
            raise ValueError("Libere no Windows")
        self.deadline = time.monotonic() + remain

    def expired(self):
        return self.level == 2 and (time.time() >= self.until or time.monotonic() >= self.deadline)

    def require(self):
        if self.expired():
            raise DesktopError("Sessão expirada. Libere no Windows.")

    def record(self, event):
        if self.audit:
            try:
                self.audit.history(event)
            except (OSError, ValueError, sqlite3.Error):
                # Uma falha de disco não pode impedir revogação ou verificação de participantes.
                logging.getLogger(__name__).warning("Registro de segurança indisponível")

    def describe(self):
        text = "🛡 Central de Segurança\n\n🔐 " + LEVELS[self.level]
        if self.level == 2:
            text += datetime.fromtimestamp(self.until).strftime(" · até %H:%M")
        text += ("\nCópia e prévias bloqueadas para novas mensagens." if self.level else
                 "\nCópia e prévias seguem suas permissões.")
        if self.audit:
            text += "\n\n🖥 No Windows, abra Segurança para consultar acessos, bloquear ou alterar o nível."
        text += f"\n\n⚠️ {command_ref('lock')} revoga o pareamento. Para voltar, será preciso parear no PC."
        return text


policy = Policy()
