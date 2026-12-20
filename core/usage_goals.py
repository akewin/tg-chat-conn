"""Metas da cota semanal em pontos percentuais, sem conversão de tokens."""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta


def fmt(value):
    if 0 < value < .005:
        return "<0,01"
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def intervals(history):
    for a, b in zip(history, history[1:]):
        if (0 < b[0] - a[0] <= 21600 and abs(a[2] - b[2]) <= 300
                and b[0] <= a[2] and a[1] > 0 and a[1] >= b[1]):
            yield a, b


def recent(history, now):
    seconds = spent = 0
    for a, b in intervals(history):
        if now - 86400 <= a[0] and b[0] <= now:
            seconds += b[0] - a[0]
            spent += a[1] - b[1]
    return (spent * 3600 / seconds, seconds / 3600) if seconds >= 7200 else None


def window_share(history, resets):
    """Pontos semanais por 100% de 5h. Só comparar leituras dos mesmos ciclos."""
    weekly = short = samples = 0
    for a, b in intervals(history):
        end = resets.get(str(a[0]))
        if (not end or end != resets.get(str(b[0])) or b[0] >= end
                or a[3] is None or b[3] is None or b[1] <= 0 or b[3] >= a[3]):
            continue
        weekly += a[1] - b[1]
        short += a[3] - b[3]
        samples += 1
    if samples >= 3 and short >= 100 and 0 < weekly <= short:
        return 100 * weekly / short
    return 15.0


@dataclass(frozen=True)
class Goal:
    balance: float
    start: float
    target: float
    forecast: float
    actual: tuple | None
    share: float = 15
    short: float = 100
    renewal: float | None = None

    def duration(self, speed):
        """Horas desde start, incluindo esperas se a janela curta acabar."""
        if speed <= 0:
            return math.inf
        hours = self.balance / speed
        remaining = self.balance - self.short * self.share / 100
        if not self.renewal or remaining <= 0:
            return hours
        # Cada nova janela começa no primeiro uso após a renovação.
        complete = max(0, math.ceil(remaining / self.share) - 1)
        tail = remaining - complete * self.share
        after_reset = complete * max(5, self.share / speed) + tail / speed
        return max(hours, max((self.renewal - self.start) / 3600,
                              self.short * self.share / 100 / speed) + after_reset)

    def projected(self, until, speed):
        hours = max(0, (until - self.start) / 3600)
        if speed <= 0 or not self.renewal:
            return min(self.balance, hours * max(0, speed))
        first = self.short * self.share / 100
        elapsed = hours - max((self.renewal - self.start) / 3600, first / speed)
        if elapsed <= 0:
            return min(self.balance, first, hours * speed)
        cycles, tail = divmod(elapsed, max(5, self.share / speed))
        return min(self.balance, first + cycles * self.share + min(self.share, tail * speed))

    @property
    def minimum_left(self):
        if not self.renewal:
            return 0
        windows = max(0, math.ceil((self.target - self.renewal) / 18000))
        return max(0, self.balance - (windows + self.short / 100) * self.share)

    @property
    def rate(self):
        return self.balance * 3600 / (self.target - self.start) if self.target > self.start else None

    @property
    def left(self):
        return round(self.balance - self.projected(self.target, self.forecast), 8)

    def amount(self, until):
        return min(self.balance, (self.rate or 0) * max(0, until - self.start) / 3600)

    def lines(self, now):
        rate = self.rate
        if rate is None:
            return ["🎯 Sem tempo útil até o prazo", f"Sobra prevista · {fmt(self.left)} pp"]
        lines = [f"🎯 Meta semanal · {fmt(rate)} pp/h · {fmt(rate*24)} pp/dia equivalentes"]
        if self.start > now:
            lines.append("Ritmo após renovar as 5h")
        lines.append("Próximas 1h / 5h / 24h / 48h · " +
                     " / ".join(fmt(self.amount(now+h*3600)) for h in (1, 5, 24, 48)) + " pp")
        if self.actual:
            speed, hours = self.actual
            gap = speed - rate
            diff = "na meta" if abs(gap) < .005 else fmt(abs(gap)) + " pp/h " + ("abaixo" if gap < 0 else "acima")
            lines.append(f"Real · {fmt(speed)} pp/h · {fmt(speed*24)} pp/dia equivalentes")
            lines.append(f"{fmt(hours)}h observadas nas últimas 24h · {diff}")
        else:
            lines.append("Real · aguardando 2h de leituras úteis")
        lines.append(f"Sobra prevista no prazo · {fmt(self.left)} pp")
        if not self.left and self.forecast > 0:
            finish = datetime.fromtimestamp(self.start + self.duration(self.forecast) * 3600)
            hours = (self.start - now) / 3600 + self.duration(self.forecast)
            lines.append(f"Saldo semanal chega a zero em cerca de {fmt(hours)}h ({finish:%d/%m %H:%M})")
        return lines


def goal_summary(entries, now):
    lines = ["", "🎯 Metas de consumo semanal", "pp = pontos percentuais · soma das cotas"]
    for title, group in entries:
        goals = [s.goal for _, s in group if s.goal]
        active = [g for g in goals if g.rate is not None]
        if not goals:
            if group:
                lines.append(f"{title} · sem saldo semanal com meta calculável")
            continue
        rate = sum(g.rate for g in active)
        lines.append(f"{title} · {len(active)}/{len(goals)} com tempo útil")
        if active:
            lines.append(f"{fmt(rate)} pp/h · {fmt(rate*24)} pp/dia equivalentes")
            lines.append(f"Próximas 24h · {fmt(sum(g.amount(now+86400) for g in active))} pp")
        measured = [g for g in active if g.actual]
        if measured:
            speed = sum(g.actual[0] for g in measured)
            required = sum(g.rate for g in measured)
            lines.append(f"Real · {fmt(speed)} de {fmt(required)} pp/h · {len(measured)}/{len(active)} medidas")
        lines.append(f"Sobra prevista nos prazos · {fmt(sum(g.left for g in goals))} pp")
    return lines if len(lines) > 3 else []


def daily_goals(history, snapshots, tags, dates):
    """Somar apenas intervalos com meta registrada, repartidos à meia-noite local."""
    totals = {date: [0., 0.] for date in dates}
    seen = set()
    for tag in tags:
        samples = {stamp: (start, target) for stamp, start, target in snapshots.get(tag, [])}
        for a, b in intervals(history.get(tag, [])):
            if a[0] not in samples:
                continue
            start, target = samples[a[0]]
            goal = Goal(a[1], start, target, 0, None)
            if goal.rate is None:
                continue
            cursor = a[0]
            while cursor < b[0]:
                date = datetime.fromtimestamp(cursor).date()
                stop = min(b[0], datetime.combine(date + timedelta(days=1), datetime.min.time()).timestamp())
                if date in totals:
                    seen.add(date)
                    totals[date][0] += goal.amount(stop) - goal.amount(cursor)
                    totals[date][1] += (a[1] - b[1]) * (stop - cursor) / (b[0] - a[0])
                cursor = stop
    return [totals[d] if d in seen else None for d in dates]
