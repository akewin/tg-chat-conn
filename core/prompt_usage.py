"""Preferências e medições locais, sem texto do prompt ou da resposta."""
import hashlib
import re
import time

from core.command_names import command_ref
from core.consumption import record
from core.conversation_routes import project_key
from core.desktop_rpc import DesktopError
from core.limit_display import availability

EFFORT = {"none":"Sem esforço", "minimal":"Mínimo", "low":"Baixo", "medium":"Médio",
          "high":"Alto", "xhigh":"Extra alto", "max":"Máximo", "ultra":"Ultra"}


def valid_level(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value))


def level_label(value):
    return EFFORT.get(value, value.capitalize() if valid_level(value) else "Auto")
FIELDS = ("totalTokens", "inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def model_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", value) else ""


def title(pair):
    return " · ".join((model_id(pair[0]) or "Padrão", level_label(pair[1])))


async def catalog(rpc, defaults=None):
    result = []
    cursor = None
    for _ in range(10):
        page = await rpc.models(cursor)
        for item in page["data"]:
            model = model_id(item.get("model"))
            if model and not item.get("hidden"):
                if defaults is not None:
                    defaults[model] = item.get("defaultReasoningEffort")
                for effort in item.get("supportedReasoningEfforts", []):
                    level = effort.get("reasoningEffort")
                    if valid_level(level) and (model, level) not in result:
                        result.append((model, level))
        cursor = page.get("nextCursor")
        if not cursor:
            return result
    raise DesktopError("Catálogo incompleto. Tente novamente.")


def store(service, owner, view, scope):
    key = "prompt:" + digest(project_key(service.project) + "/" + view.thread_id + "/" + view.session)
    return record(service.gate, owner, scope, key, time.time())


def recent_account(service, owner, view, scope, now):
    with store(service, owner, view, scope) as state:
        latest = max(state.get("usage", {}).values(), key=lambda row: row[0], default=None)
        return latest[1] if latest and 0 <= now - latest[0] <= 600 else None


def choice(service, owner, view, scope):
    with store(service, owner, view, scope) as state:
        return tuple(state.get("once") or state.get("fixed") or ())


def configure(service, owner, view, scope, pair, mode, previous):
    if mode not in ("once", "fixed", "auto"):
        raise DesktopError("Opção inválida.")
    if mode != "auto" and (not pair or not model_id(pair[0]) or not valid_level(pair[1])):
        raise DesktopError("Modelo ou esforço inválido.")
    with store(service, owner, view, scope) as state:
        if tuple(state.get("once") or state.get("fixed") or ()) != previous:
            raise DesktopError("Modelo alterado. Consulte novamente.")
        state.pop("once", None)
        if mode == "auto":
            state.pop("fixed", None)
        else:
            state[mode] = [*pair, mode]


async def options(service, owner, view, *, details=False):
    route = service.route
    if not route or service.running or service.outbox.pending(view.thread_id):
        raise DesktopError("Escolha uma conta autorizada e aguarde o fim do envio.")
    async with service._connection(owner) as (rpc, account):
        await service._visible(rpc, view.thread_id)
        thread = (await rpc.call("thread/read", {"threadId": view.thread_id, "includeTurns": False}))["thread"]
        if (account.stamp != view.stamp or thread.get("id") != view.thread_id
                or thread.get("sessionId") != view.session or not service._in_scope(thread)):
            raise DesktopError(f"Vínculo alterado. Use {command_ref('refresh')}.")
        defaults = {}
        pairs = await catalog(rpc, defaults)
    service._check(owner, route)
    if details:
        return pairs, defaults, (thread.get("model"), thread.get("reasoningEffort"))
    return pairs


def week(data):
    status = availability(data, time.time())
    return status.remaining[1], status.resets[1]


async def effective_pair(rpc, original, preference):
    defaults = getattr(rpc, "defaults", None) or original
    if preference:
        return preference[:2], "escolha do Telegram"
    model, effort = original
    if not model_id(model) or not valid_level(effort):
        return defaults, "padrão da sessão"
    if original != defaults and original not in await catalog(rpc):
        raise DesktopError(f"Modelo ou esforço da conversa indisponível. Escolha em {command_ref('model')}.")
    return original, "herdado da conversa"


class Meter:
    def __init__(self, client, tid, pair, emit=None):
        self.client, self.tid, self.pair, self.emit = client, tid, pair, emit
        self.started = time.monotonic()
        self.total = [0]*5
        self.previous = None
        self.measurements = 0
        self.tools = set()
        self.origin = ""
        self.changed = False
        self.switched = False
        self.next_emit = 0
        self.partial = False
        self.live = True
        self.progress = None
        self.elapsed = None
        self.finished = False
        self.delta = None
        self.window = None

    def update(self, usage):
        try:
            total, last = [[usage[k][f] for f in FIELDS] for k in ("total", "last")]
            if any(type(x) is not int or not 0 <= x < 10**15 for x in total+last):
                raise ValueError()
            if total == self.previous:
                return
            delta = last
            if self.previous:
                if all(a >= b for a, b in zip(total, self.previous)):
                    delta = [a-b for a,b in zip(total, self.previous)]
                else:
                    self.partial = True
            if not delta[0] or delta[0] > total[0]:
                self.partial = True
                return
            self.measurements += 1
            self.previous = total
            self.total = [a+b for a,b in zip(self.total, delta)]
            window = usage.get("modelContextWindow")
            if type(window) is int and window > 0:
                self.window = min(100, round(100*last[0]/window))
            self.publish()
        except (KeyError, TypeError, ValueError, OverflowError):
            self.partial = True

    def observe_item(self, item):
        if not isinstance(item, dict) or item.get("type") not in (
                "mcpToolCall", "dynamicToolCall", "commandExecution", "fileChange",
                "webSearch", "imageView", "collabAgentToolCall", "imageGeneration"):
            return
        key = item.get("id")
        if isinstance(key, str) and 0 < len(key) <= 150 and len(self.tools) < 1000:
            self.tools.add(key)

    def efficiency(self):
        rows = [f"Medições de uso · {self.measurements}  ·  Ações de ferramentas · {len(self.tools)}"]
        if self.origin:
            rows.append("Modelo e esforço · " + self.origin)
        if self.changed:
            rows.append("Modelo ou esforço diferente do histórico")
        if self.switched:
            rows.append("Conta diferente do último envio recente pelo Telegram")
        if self.measurements > 1:
            rows.append("A entrada pode incluir contexto processado várias vezes.")
        if self.previous and self.total[1] and not self.total[2]:
            rows.append("Nenhum token de entrada em cache registrado.")
        return rows

    def publish(self, final=False):
        self.finished = final
        if final:
            if self.progress:
                self.progress.clear()
                self.progress = None
            self.elapsed = int(time.monotonic() - self.started)
        if self.emit and (final or time.monotonic() >= self.next_emit):
            self.next_emit = time.monotonic() + 5
            try:
                self.emit(self.text())
            except Exception:
                pass

    def text(self):
        n, inputs, cache, output, reasoning = [f"{x:,}".replace(",", ".") for x in self.total]
        elapsed = self.elapsed if self.finished else int(time.monotonic() - self.started)
        label = "Medição encerrada" if self.finished else "Processando"
        lines = [f"{label} · {elapsed//60}min {elapsed%60:02}s · {title(self.pair)}"]
        if self.previous:
            lines += [f"{n} tokens" + (" · parcial" if self.partial else ""),
                      f"Entrada {inputs} · cache {cache}", f"Saída {output} · raciocínio {reasoning}"]
            if self.window is not None:
                lines.append(f"Contexto da última chamada · ≈{self.window}%")
        else:
            lines.append("Sem contagem confirmada" if self.finished else "Aguardando a primeira medição")
        if self.finished:
            lines.extend(self.efficiency())
        if self.total[0] >= 1_000_000:
            lines.append("⚠️ Consumo alto · 1 milhão de tokens ou mais, incluindo cache")
        if self.delta is not None:
            lines.append(f"Variação semanal da conta · ≈{self.delta:g} pp")
        return "\n".join(lines)


def save_meter(service, owner, view, route, meter, turn):
    now = int(time.time())
    with store(service, owner, view, route.scope) as state:
        rows = state.setdefault("usage", {})
        for key in list(rows):
            if rows[key][0] < now-86400:
                del rows[key]
        rows[digest(view.thread_id+"/"+turn)] = [now, route.tag, meter.total[0], meter.delta]


def pin_metrics(service, owner, scope, view, tag):
    try:
        now = time.time()
        with store(service, owner, view, scope) as state:
            pair = state.get("once") or state.get("fixed")
            rows = {k:v for k,v in state.get("usage", {}).items() if now-86400 <= v[0] <= now}
        label = title(pair or view.model_pair)
        if pair and pair[2] == "once":
            label += " 1×"
        # Somar os turnos do bot ainda ausentes do índice, sem duplicar os já indexados.
        from core.token_history import anonymous_stats
        project = project_key(service.project)
        key = ("stats-full:" if anonymous_stats(service.gate, owner, scope, project) else "stats:") + project
        with record(service.gate, owner, scope, key, now) as stats:
            indexed = stats.get("files", {}).get(digest(view.thread_id), {}).get("rows", [])
        totals = {k:v[2] for k,v in rows.items()}
        observed = {}
        for stamp, turn, _, _, values in indexed:
            if now-86400 <= stamp <= now:
                observed[turn] = observed.get(turn, 0) + values[0]
        for turn, value in observed.items():
            totals[turn] = max(totals.get(turn, 0), value)
        tokens = sum(totals.values())
        amounts = [r[3] for r in rows.values() if r[1] == tag]
        percent = f"≈{sum(amounts):g}%" if amounts and None not in amounts else "—"
        count = f"{tokens:,}".replace(",", ".") if tokens else "—"
        from core.project_access import indicator
        return f"{indicator(service).split()[0]} {label}", count, percent
    except Exception:
        from core.project_access import indicator
        return f"{indicator(service).split()[0]} Modelo · —", "—", "—"


def pin_detail(service, owner, scope, view, tag):
    label, count, percent = pin_metrics(service, owner, scope, view, tag)
    return f"{label} · 24h {count} tk · Δ7d {percent}"
