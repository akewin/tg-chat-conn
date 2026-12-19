"""Recibos mínimos de envio. Não armazenar prompts, títulos, respostas ou tokens."""

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from uuid import uuid4

from config import DATA_DIR
from core.desktop_rpc import DesktopError


@dataclass(frozen=True)
class Receipt:
    client_id: str
    owner: str
    thread_id: str
    state: str

    @property
    def accepted(self):
        return self.state in {
            "running", "clients", "writer", "proxy", "identity", "events", "cancelled", "session",
            "client_path", "client_exit", "client_timeout", "client_inventory", "client_version", "client_io",
        }


class Outbox:
    def __init__(self, path=DATA_DIR / "desktop-queue.sqlite"):
        self.path = path
        with closing(self._db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS pending (
                thread_tag TEXT PRIMARY KEY, client_id TEXT UNIQUE NOT NULL,
                account_tag TEXT NOT NULL, state TEXT NOT NULL)""")

    def _db(self):
        return sqlite3.connect(self.path, timeout=2, isolation_level=None)

    @staticmethod
    def _key(tid):
        return hashlib.sha256(tid.encode()).hexdigest()

    def pending(self, tid):
        with closing(self._db()) as db:
            row = db.execute("SELECT client_id,account_tag,state FROM pending WHERE thread_tag=?",
                             (self._key(tid),)).fetchone()
        return Receipt(row[0], row[1], tid, row[2]) if row else None

    def busy(self):
        with closing(self._db()) as db:
            return bool(db.execute("SELECT 1 FROM pending LIMIT 1").fetchone())

    def matching(self, tids):
        """Listar apenas recibos dos tópicos já autorizados, em uma única leitura."""
        with closing(self._db()) as db:
            rows = {key: (client, account, state) for key, client, account, state in
                    db.execute("SELECT thread_tag,client_id,account_tag,state FROM pending")}
        for tid in tids:
            row = rows.get(self._key(tid))
            if row:
                yield Receipt(row[0], row[1], tid, row[2])

    def busy_for(self, account_tag):
        with closing(self._db()) as db:
            return bool(db.execute("SELECT 1 FROM pending WHERE account_tag IN (?, '') LIMIT 1",
                                   (account_tag,)).fetchone())

    def finish_review(self, receipt):
        with closing(self._db()) as db:
            deleted = db.execute("""DELETE FROM pending WHERE thread_tag=? AND client_id=?
                                    AND account_tag=? AND state=?""",
                                 (self._key(receipt.thread_id), receipt.client_id, receipt.owner, receipt.state))
            if deleted.rowcount != 1:
                raise DesktopError("Recibo alterado. Confira /status.")

    def owned_by(self, account_tag):
        with closing(self._db()) as db:
            return db.execute("SELECT 1 FROM pending WHERE account_tag<>? LIMIT 1",
                              (account_tag,)).fetchone() is None

    def reserve(self, tid, account_tag):
        receipt = Receipt(str(uuid4()), account_tag, tid, "unknown")
        try:
            with closing(self._db()) as db:
                db.execute("INSERT INTO pending VALUES (?,?,?,?)",
                           (self._key(tid), receipt.client_id, account_tag, receipt.state))
        except sqlite3.IntegrityError:
            raise DesktopError("Já existe um envio pendente nesta conversa. Consulte /status.") from None
        return receipt

    def mark(self, receipt, state):
        with closing(self._db()) as db:
            db.execute("UPDATE pending SET state=? WHERE client_id=? AND account_tag=?",
                       (state, receipt.client_id, receipt.owner))

    def finish(self, receipt):
        with closing(self._db()) as db:
            db.execute("DELETE FROM pending WHERE client_id=? AND account_tag=?",
                       (receipt.client_id, receipt.owner))
