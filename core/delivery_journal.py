"""Diário local de entrega. Nunca guardar conteúdo, títulos ou IDs do Telegram."""
from contextlib import closing
import hashlib
import math
import sqlite3
import time

from core.desktop_rpc import DesktopError


DAY = 86400
RECOVER = 3600


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Journal:
    def setup(self, db):
        db.execute("""CREATE TABLE IF NOT EXISTS delivery(
            client TEXT PRIMARY KEY, scope TEXT NOT NULL, thread TEXT NOT NULL,
            account TEXT NOT NULL, proof TEXT NOT NULL, stage TEXT NOT NULL,
            started REAL NOT NULL, accepted REAL, completed REAL, sent REAL,
            retry REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0)""")
        self.live = {}

    def register(self, db, receipt, ticket):
        scope, started, sign = ticket
        cid = receipt.client_id
        db.execute("DELETE FROM delivery WHERE started<?", (time.time()-14*DAY,))
        db.execute("""INSERT INTO delivery(client,scope,thread,account,proof,stage,started)
                      VALUES (?,?,?,?,?,'waiting',?)""",
                   (cid, fingerprint(scope), self._key(receipt.thread_id), receipt.owner,
                    sign(cid, started), started))

    def timing(self, cid, *, completed=False):
        # As medições nunca podem invalidar um turno aceito.
        field = "completed" if completed else "accepted"
        try:
            with closing(self._db()) as db:
                db.execute(f"UPDATE delivery SET {field}=? WHERE client=? AND {field} IS NULL",
                           (time.time(), cid))
        except sqlite3.Error:
            pass

    def delivery(self, cid):
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM delivery WHERE client=?", (cid,)).fetchone()

    def backlog(self, scope):
        now = time.time()
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            return db.execute("""SELECT * FROM delivery WHERE scope=? AND stage IN ('waiting','ready')
                 AND started BETWEEN ? AND ? AND retry<=? ORDER BY retry,started LIMIT 32""",
                 (fingerprint(scope), now-RECOVER, now, now)).fetchall()

    def claim(self, cid):
        # Reserva de uma única publicação. Uma queda depois desta transição é ambígua.
        with closing(self._db()) as db:
            if db.execute("""UPDATE delivery SET stage='posting' WHERE client=? AND stage='ready'
                              AND retry<=?""", (cid, time.time())).rowcount != 1:
                raise DesktopError("Entrega em andamento ou já processada. Confira /status.")

    def outcome(self, cid, stage, delay=0):
        with closing(self._db()) as db:
            db.execute("""UPDATE delivery SET stage=?,sent=?,retry=? WHERE client=? AND stage='posting'""",
                       (stage, time.time() if stage == "sent" else None, time.time()+delay, cid))

    def recovering(self, cid):
        with closing(self._db()) as db:
            db.execute("""UPDATE delivery SET attempts=attempts+1
                          WHERE client=? AND stage IN ('waiting','ready')""", (cid,))

    def defer(self, cid, seconds):
        with closing(self._db()) as db:
            db.execute("""UPDATE delivery SET retry=max(retry,?)
                          WHERE client=? AND stage IN ('waiting','ready')""", (time.time()+seconds, cid))

    def delivery_note(self, scope, tid, *, client=None):
        with closing(self._db()) as db:
            row = db.execute("""SELECT stage,started FROM delivery WHERE scope=? AND thread=?
                AND started>=? AND (? IS NULL OR client=?) ORDER BY started DESC LIMIT 1""",
                (fingerprint(scope), self._key(tid), time.time()-DAY, client, client)).fetchone()
        if not row:
            return ""
        state, start = row
        if state == "sent":
            return "✅ Última resposta automática aceita pelo Telegram. Consulte /history para reler."
        if state in ("posting", "uncertain"):
            return "⚠️ Entrega não confirmada pelo Telegram. Abra /history antes de repetir."
        if state == "ready":
            return ("📤 Resposta pronta · entrega pendente. Consulte /history." if time.time()-start <= RECOVER
                    else "📖 Entrega automática expirada. Abra /history.")
        return ""

    def performance(self, scope):
        now = time.time()
        with closing(self._db()) as db:
            rows = db.execute("""SELECT stage,started,accepted,completed,sent,attempts FROM delivery
                 WHERE scope=? AND started BETWEEN ? AND ?""", (fingerprint(scope), now-DAY, now)).fetchall()
        def count(*states):
            return sum(r[0] in states for r in rows)
        recovered = sum(r[0] == "sent" and r[5] > 0 for r in rows)
        expired = sum(r[0] in ("waiting", "ready") and r[1] < now-RECOVER for r in rows)
        lines = ["📊 Desempenho · últimas 24h", "", f"📨 Pedidos · {len(rows)}",
                 f"✅ Aceitos pelo Telegram · {count('sent')}",
                 f"↳ Recuperados em segundo plano · {recovered}",
                 f"⏳ Em verificação ou pendentes · {count('waiting','ready') - expired}",
                 f"⌛ Prazo de recuperação encerrado · {expired}",
                 f"⚠️ Entrega incerta · {count('posting','uncertain')}",
                 f"⛔ Sem resposta final · {count('closed')}"]
        if not rows:
            return "\n".join(lines + ["", "Aguardando envios com resposta automática."])
        lines.extend(["", "⏱ Tempos · mediana e P95"])
        for label, a, b in (("Preparação",1,2),("Codex",2,3),("Entrega",3,4),("Total",1,4)):
            samples = sorted(r[b]-r[a] for r in rows if r[b] and r[a] and r[b]>=r[a])
            if samples:
                n = len(samples)
                def fmt(q):
                    return f"{samples[math.ceil(n*q)-1]:.1f}s".replace(".", ",")
                unit = "medição" if n == 1 else "medições"
                lines.append(f"{label} · {fmt(.50)} / {fmt(.95)} · {n} {unit}")
        lines += ["", "Da confirmação ao aceite do Telegram. O P95 indica o tempo que 95% das medições não ultrapassaram."]
        return "\n".join(lines)
