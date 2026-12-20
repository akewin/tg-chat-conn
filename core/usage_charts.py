"""Gráficos PNG compartilhados pela bandeja e pelo Telegram. Renderização offline."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path

from core.token_history import UNKNOWN, collect
from core.reset_history import probable_weekly_reset

MODES = ("Modelo", "Esforço", "Modelo + esforço", "Semanas", "Chats", "Contas", "Horários", "Cotas", "Ciclos", "Capacidade", "Metas", "Prompts", "Resets · 90 dias", "Evolução do saldo")
COLORS = ("#1266ba", "#00937f", "#8857cf", "#dc7532", "#c14375", "#428ba1", "#67778a")
INK, NOTE, BLUE, TEAL, TRACK = "#102940", "#50677c", COLORS[0], COLORS[1], "#eaf0f6"


def number(n):
    return f"{n:,}".replace(",", ".")


def short(n):
    unit = 1_000_000 if n >= 1_000_000 else 1000 if n >= 1000 else 1
    return (f"{n/unit:.1f}".replace(".", ",") + (" mi" if unit > 1000 else " mil")) if unit > 1 else str(n)


@lru_cache(maxsize=32)
def font(size, bold):
    from PIL import ImageFont
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return ImageFont.truetype(str(fonts / ("segoeuib.ttf" if bold else "segoeui.ttf")), size)


def weeks(rows, now):
    monday = now.date() - timedelta(days=now.weekday())
    result = [[0] * 7 for _ in range(2)]
    for stamp, _, _, _, _, total, *_ in rows:
        days = (stamp.date() - monday).days
        if -7 <= days <= 6:
            result[int(days >= 0)][days % 7] += total
    return result


def daily_capacity(history, tags, dates, now, held=None):
    # A mesma conta só contribui uma vez por dia. Não preencher lacunas com zeros.
    daily = defaultdict(dict)
    for tag in tags:
        for stamp, week, _, five in history.get(tag, ()):
            day = now.fromtimestamp(stamp).date()
            if stamp <= now.timestamp() and day in dates and None not in (week, five):
                daily[day][tag] = max((stamp, five, week, (held or {}).get(tag, {}).get(str(stamp), 0)), daily[day].get(tag, ()))
    return [(len(daily[d]), *(sum(v[i] for v in daily[d].values()) / len(daily[d])
                              if daily[d] else None for i in ((1, 2, 3) if held is not None else (1, 2)))) for d in dates]


def render(data, mode=0, account="all", days=14):
    from PIL import Image, ImageDraw
    now = data["now"]
    labels = data["labels"]
    if account not in ("all", "unknown") and account not in labels:
        raise ValueError()
    if mode not in range(len(MODES)) or days not in (7, 14):
        raise ValueError()
    if mode == 3:
        days = 14
    if mode == 12:
        days = 90
    start = now.date() - timedelta(days=days-1)
    events = sorted(((datetime.fromtimestamp(e["at"]), tag, e)
                     for tag, items in data.get("resets", {}).items() if account in ("all", tag)
                     for e in items if start <= datetime.fromtimestamp(e["at"]).date() <= now.date()),
                    key=lambda item: item[0], reverse=True)
    rows = [r for r in data["rows"] if start <= r[0].date() <= now.date()
            and (mode != 4 or r[2] is not None)
            and (account == "all" or (r[1] or "unknown") == account)]
    if mode == 3:
        start = now.date() - timedelta(days=7+now.weekday())
        rows = [r for r in rows if r[0].date() >= start]
    name = "Todas as contas" if account == "all" else labels.get(account, UNKNOWN)
    total, inputs, cached, outputs, reasoning = [sum(r[i] for r in rows) for i in range(5, 10)]
    cycles = [event for tag, log in data.get("cycles", {}).items() if account in ("all", tag)
              for event in log if start <= datetime.fromtimestamp(event["at"]).date() <= now.date()]
    show_cycles = mode < 7 and bool(cycles)
    image = Image.new("RGB", (1200, 1200 if show_cycles else 1150), "#f0f5fa")
    pen = ImageDraw.Draw(image)

    def text(x, y, value, size=25, color=INK, bold=False, width=1100, anchor="lm"):
        face = font(size, bold)
        value = str(value)
        while len(value) > 2 and pen.textlength(value, font=face) > width:
            value = value[:-2] + "…"
        pen.text((x, y), value, font=face, fill=color, anchor=anchor)

    def box(x, y, w, h, color, radius=0):
        if w >= 1 and h >= 1:
            pen.rounded_rectangle((x, y, x+w-1, y+h-1), radius, color)

    box(0, 0, 1200, 174, INK)
    text(50, 44, "TELECODE AI     /     CONSUMO", 23, "#7ce4d2", True)
    text(1150, 44, f"{start:%d/%m} – {now:%d/%m/%Y}    ·    {now:%H:%M}", 24, "white", anchor="rm")
    text(49, 111, MODES[mode], 48, "white", True)
    text(1150, 115, name, 29, "white", width=580, anchor="rm")
    if mode in (12, 13):
        from core.reset_history import LABELS, gain
        from core.usage_goals import fmt, intervals
        palette = dict(zip(LABELS, (COLORS[3], COLORS[2], BLUE, TEAL, COLORS[5], COLORS[4], NOTE)))
        totals = Counter(k for _, _, event in events for k in event["kinds"])
        points = sum(gain(e) for _, _, e in events)
        box(36, 198, 1128, 470, "white", 20)
        text(68, 244, "Eventos por dia" if mode == 12 else "Saldo observado", 30, INK, True)
        text(1130, 244, f"+{fmt(points)} pp semanais observados", 23, BLUE, True, anchor="rm")
        if mode == 12:
            grouped = defaultdict(Counter)
            for stamp, _, event in events:
                grouped[(stamp.date()-start).days].update(event["kinds"])
            peak = max([1]+[sum(v.values()) for v in grouped.values()])
            for i, (kind, color) in enumerate(palette.items()):
                x, y = 68+i%4*270, 302+43*(i//4)
                box(x, y-8, 16, 16, color, 4)
                label = ("Bancado provável", "Antecipada", "Semanal", "5h", "Recebido", "Expirado provável", "Indefinido")[i]
                text(x+24, y, f"{label} · {totals[kind]}", 19, NOTE, width=239)
            text(1120, 373, f"Pico diário · {peak}" if events else "", 18, NOTE, anchor="rm")
            for i in range(days):
                x, y = 76+i*11.7, 592
                box(x, y, 9, 3, TRACK)
                for kind, n in grouped[i].items():
                    h = n*200/peak
                    box(x, y-h, 9, h, palette[kind])
                    y -= h
                if i%14 == 0:
                    text(x, 622, (start+timedelta(days=i)).strftime("%d/%m"), 19, NOTE)
            if not events:
                text(600, 478, "Ainda não há eventos neste período", 27, NOTE, anchor="mm")
        else:
            tags = [t for t in labels if account in ("all", t)]
            series = [p for t in tags for p in data["history"].get(t, [])
                      if start <= datetime.fromtimestamp(p[0]).date() <= now.date()]
            text(70, 298, "5h", 22, TEAL, True)
            text(148, 298, "Semanal", 22, BLUE, True)
            text(300, 298, "Recarga", 22, COLORS[3], True)
            text(1130, 298, "Média diária por conta" if len(tags)>1 else "Leituras locais", 20, NOTE, anchor="rm")
            for v in range(0,101,25):
                y = 580-2.33*v
                text(145, y, f"{v}%", 20, NOTE, anchor="rm")
                box(162, y, 956, 2, TRACK)
            def xpos(stamp):
                return 162+956*((stamp.date()-start).days+(stamp.hour+stamp.minute/60)/24)/days
            for i in range(days):
                text(162+956*(i+.5)/days, 618, (start+timedelta(days=i)).strftime("%d"), 20, NOTE, anchor="mm")
            for stamp, _, event in events:
                if any(a>b for a,b in zip(event["after"][:2],event["before"][:2])):
                    box(xpos(stamp), 337, 2, 247, COLORS[3])
            for index, color in ((3, TEAL), (1, BLUE)):
                pairs = [(datetime.fromtimestamp(p[0]), p[index]) for p in series if p[index] is not None]
                if len(tags)>1:
                    grouped = defaultdict(list)
                    for t in tags:
                        byday = defaultdict(list)
                        for p in data["history"].get(t, []):
                            day = datetime.fromtimestamp(p[0]).date()
                            if day >= start and p[index] is not None:
                                byday[day].append(p[index])
                        for day, vals in byday.items():
                            grouped[day].append(sum(vals)/len(vals))
                    pairs = sorted((datetime.combine(day, datetime.min.time()).replace(hour=12), sum(v)/len(v))
                                   for day,v in grouped.items())
                prev = None
                for stamp, value in pairs:
                    xy = (xpos(stamp), 580-2.33*value)
                    if prev and (stamp-prev[0]).total_seconds() <= (86400 if len(tags)>1 else 21600):
                        pen.line([prev[1], xy], fill=color, width=4)
                    box(xy[0]-3,xy[1]-3,6,6,color,3)
                    prev = stamp, xy
            if not series:
                text(625, 455, "Sem leituras no período", 24, NOTE, anchor="mm")
        box(36, 692, 1128, 309, "white", 20)
        text(67, 739, "Últimas detecções", 28, INK, True)
        for i, (stamp, tag, e) in enumerate(events[:4]):
            y = 798+i*52
            text(67, y, stamp.strftime("%d/%m %H:%M"), 21, NOTE)
            text(240, y, labels.get(tag, UNKNOWN), 22, INK, True, 225)
            text(480, y, " · ".join(LABELS[k] for k in e["kinds"]), 21, NOTE, width=400)
            idx = 1 if gain(e) else 0 if e["after"][0] > e["before"][0] else 2
            unit = "%" if idx != 2 else ""
            label = ("5h", "semanal", "créditos")[idx]
            left, right = e["before"][idx], e["after"][idx]
            change = f"{fmt(left)}{unit} → {fmt(right)}{unit} {label}" if None not in (left,right) else "Indisponível"
            text(1130, y, change, 20, BLUE, width=237, anchor="rm")
        if mode == 13:
            spent = sum(a[1]-b[1] for t in tags for a,b in intervals(data["history"].get(t, []))
                        if datetime.fromtimestamp(a[0]).date() >= start)
            last = [samples[-1][1] for t in tags if (samples := data["history"].get(t))
                    and datetime.fromtimestamp(samples[-1][0]).date() >= start]
            capacity = spent + sum(last)
            use = f"   ·   Aproveitamento estimado {fmt(100*spent/capacity)}%" if capacity else ""
            text(50, 1043, f"Consumo semanal observado · {fmt(spent)} pp" + use, 24, INK, True)
        else:
            text(50, 1043, "Uma leitura pode indicar mais de um evento. Horários de detecção locais.", 23, INK, True)
        text(50, 1090, "Pontos percentuais somados entre contas. Recargas incluem renovações regulares.", 21, NOTE)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    if mode == 11:
        prompts = [p for p in data.get("prompts", []) if start <= p[0].date() <= now.date()
                   and (account == "all" or (p[1] or "unknown") == account)]
        box(36, 200, 1128, 490, "white", 20)
        text(66, 248, "Maiores consumos por prompt", 30, INK, True)
        text(1132, 248, f"{len(prompts)} turnos", 23, NOTE, anchor="rm")
        ordered = sorted(prompts, key=lambda p: p[5], reverse=True)
        for i, prompt in enumerate(ordered[:6]):
            stamp, tag, chat, model, effort, count = prompt[:6]
            confidence = prompt[6] if len(prompt) > 6 else "unknown"
            y = 312 + 63*i
            text(65, y-11, f"{stamp:%d/%m %Hh}   {chat or 'Sessão sem título'}", 21, INK, True, 427)
            kind = {"confirmed": "Confirmada", "estimated": "Estimada"}.get(confidence)
            detail = f"{kind} · {labels[tag]}" if kind and tag in labels else "Conta desconhecida"
            text(65, y+13, detail, 18, TEAL if confidence == "confirmed" else BLUE if kind else NOTE, width=427)
            text(500, y, f"{model} · {effort}", 21, NOTE, width=267)
            box(780, y-9, 194*count/max(1, ordered[0][5]), 18, TEAL, 7)
            text(1134, y, short(count), 22, BLUE, True, 145, "rm")
        box(36, 712, 1128, 294, "white", 20)
        text(66, 757, "Média por modelo e esforço", 29, INK, True)
        groups = defaultdict(list)
        for _, _, _, model, effort, n, *_ in prompts:
            groups[model, effort].append(n)
        for i, ((model, effort), values) in enumerate(sorted(groups.items(), key=lambda r: -len(r[1]))[:4]):
            y = 817 + i*47
            text(66, y, model+" · "+effort, 22, INK, width=545)
            text(695, y, f"{len(values)} turnos", 22, NOTE)
            text(1130, y, number(round(sum(values)/len(values)))+" tk", 22, BLUE, True, anchor="rm")
        if not ordered:
            text(600, 465, "Nenhum turno identificado no período", 28, NOTE, anchor="mm")
        text(50, 1045, ("Leitura parcial · atualize para revisar" if data["partial"] else
                         "Turnos identificados no projeto · inclui tokens em cache"), 24, INK, True)
        text(50, 1092, "Horário local do último registro. Estimativas usam ciclos de cota e saldos compatíveis.", 21, NOTE)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    if mode == 10:
        from core.usage_goals import daily_goals, fmt
        dates = [start + timedelta(days=i) for i in range(days)]
        tags = [tag for tag in labels if account in ("all", tag)]
        readings = daily_goals(data["history"], data.get("goals", {}), tags, dates)
        valid = [r for r in readings if r is not None]
        planned, used = [sum(r[i] for r in valid) for i in (0, 1)]
        cards = [("Meta acumulada", planned, BLUE), ("Consumo real", used, TEAL),
                 ("Abaixo da meta" if used < planned else "Acima da meta" if used > planned else "Diferença",
                  abs(used-planned), INK)]
        for i, (title, amount, color) in enumerate(cards):
            x = 36 + 380*i
            box(x, 204, 368, 145, "white", 18)
            text(x+24, 244, title, 25, NOTE)
            text(x+24, 301, fmt(amount)+" pp" if valid else "—", 37, color, True, 320)
        box(36, 373, 1128, 630, "white", 22)
        text(68, 423, "Cota semanal por dia", 32, INK, True)
        for i, (title, color) in enumerate((("Meta", BLUE), ("Real", TEAL))):
            box(832+i*155, 411, 24, 24, color, 6)
            text(868+i*155, 423, title, 24, color, True)
        scale = max([1] + [max(r) for r in valid])
        for level in (0, .25, .5, .75, 1):
            y = 909 - level*408
            box(145, y, 975, 2, TRACK)
            text(126, y, fmt(scale*level), 19, NOTE, width=78, anchor="rm")
        step = 972 / days
        for j, (date, reading) in enumerate(zip(dates, readings)):
            x = 146 + step*(j+.5)
            text(x, 953, date.strftime("%d"), 23, INK, True, anchor="mm")
            if reading is None:
                text(x, 883, "—", 22, NOTE, anchor="mm")
                continue
            for i, color in enumerate((BLUE, TEAL)):
                h = reading[i]*408/scale
                box(x + (i-1)*step*.36+2, 909-h, step*.36-4, h, color, 4)
        if not valid:
            text(635, 699, "Aguardando duas leituras com meta no mesmo ciclo", 28, NOTE, True, anchor="mm")
        text(48, 1040, "Pontos percentuais (pp) somados nos intervalos observados", 25, INK, True)
        text(48, 1080, "A meta usa o saldo e o prazo no início de cada intervalo. Inclui uso fora do projeto.", 22, NOTE)
        text(48, 1120, "Traço indica ausência de comparação   ·   Hoje em andamento", 22, NOTE)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    if mode == 9:
        dates = [start + timedelta(days=i) for i in range(days)]
        tags = [tag for tag in labels if account in ("all", tag)]
        readings = daily_capacity(data["history"], tags, dates, now, data.get("held", {}))
        for i, (label, color) in enumerate((("5 horas", TEAL), ("Semanal", BLUE))):
            top = 198 + i*408
            box(36, top, 1128, 385, "white", 22)
            text(68, top+44, label + "   /   saldo médio disponível", 30, INK, True)
            text(1130, top+44, "Dia do mês", 21, NOTE, anchor="rm")
            step = 984 / days
            for level in (100, 50, 0):
                y = top+288-level*1.85
                text(120, y, str(level)+"%", 19, NOTE, anchor="rm")
                box(134, y, 995, 2, TRACK)
            for j, (day, reading) in enumerate(zip(dates, readings)):
                value = reading[i+1]
                x = 144 + (j+.5)*step
                if value is not None:
                    height = max(2, value*1.85)
                    box(x-21, top+288-height, 42, height, color, 4)
                    if i == 1 and reading[3]:
                        frozen = min(height, max(2, reading[3] * 1.85))
                        box(x-21, top+288-frozen, 42, frozen, "#8544b9", 1)
                    text(x, top+270-height, round(value), 20, color, True, anchor="mm")
                else:
                    text(x, top+264, "—", 22, NOTE, anchor="mm")
                text(x, top+312, day.strftime("%d"), 22, INK, True, anchor="mm")
                text(x, top+350, f"{reading[0]}/{len(tags)}", 17, NOTE, anchor="mm")
        text(48, 1040, "Cobertura abaixo do dia · contas com leitura completa / contas do filtro", 24, INK, True)
        text(48, 1082, "Última leitura completa de cada conta no dia. Os saldos incluem uso fora do projeto.", 22, NOTE)
        text(48, 1120, "Roxo · reserva semanal observada   /   Traço · sem leitura   /   Hoje em andamento", 22, NOTE)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    ratio = f"{100*cached/inputs:.1f}%".replace(".", ",") if inputs else "—"
    for i, (label, value) in enumerate([("Tokens observados", number(total)), ("Entrada", short(inputs)),
                                         ("Saída", short(outputs)), ("Entrada em cache", ratio)]):
        x = 36 + 284*i
        box(x, 198, 273, 123, "white", 18)
        text(x+19, 232, label, 23, NOTE)
        text(x+19, 279, value, 33, INK, True, 239)
    box(36, 342, 1128, 660, "white", 22)
    title = ("Tokens por dia",)*3 + ("Esta semana × semana anterior", "Chats · maiores consumos",
             "Tokens por conta", "Atividade por hora local", "Último saldo observado por dia", "Aproveitamento semanal por conta")
    text(68, 389, title[mode], 34, INK, True)
    subtitle = f"Raciocínio registrado · {number(reasoning)} tokens"
    dates = [start + timedelta(days=i) for i in range(days)]
    if mode <= 3:
        daily = defaultdict(Counter)
        if mode == 3:
            before, current = weeks(rows, now)
            keys = ["Semana anterior", "Semana atual"]
            axis = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
            for i in range(7):
                daily[i].update(dict(zip(keys, (before[i], current[i]))))
            previous = sum(before[:now.weekday()+1])
            change = (f"   ·   {(sum(current)/previous-1)*100:+.1f}%".replace(".", ",") if previous else "")
            subtitle = f"Segunda a hoje · {number(sum(current))}   /   Mesmos dias anteriores · {number(previous)}{change}"
        else:
            axis = [day.strftime("%d") for day in dates]
            sums = Counter()
            for stamp, tag, chat, model, effort, n, *_ in rows:
                key = (model, effort, model+" / "+effort)[mode]
                sums[key] += n
                daily[(stamp.date()-start).days][key] += n
            keys = sorted(sums)
            if len(keys) > 6:
                keys = [k for k, _ in sums.most_common(5)] + ["Outros"]
                for values in daily.values():
                    values["Outros"] = sum(values.pop(k) for k in list(values) if k not in keys[:5])
        for i, key in enumerate(keys):
            x, y = 70 + i%3*355, 456 + (i//3)*42
            box(x, y-10, 20, 20, COLORS[i], 5)
            text(x+30, y, key, 23, NOTE, width=315)
        maximum = max([1]+[(max(v.values()) if mode==3 else sum(v.values())) for v in daily.values()])
        for j in range(5):
            y = 901 - j*86
            box(195, y, 931, 2, TRACK)
            text(183, y, short(round(maximum*j/4)), 21, NOTE, anchor="rm")
        width = 931 / len(axis)
        for i, token in enumerate(axis):
            x = 195 + width*(i+.5)
            text(x, 940, token, 23, NOTE, anchor="mm")
            y = 901
            for j, key in enumerate(keys):
                h = daily[i][key]*344/maximum
                if mode == 3:
                    box(x-43+j*45, 901-h, 41, h, COLORS[j], 4)
                else:
                    y -= h
                    if h > 0:
                        box(x-width*.34, min(y, 899), width*.68, max(2, h), COLORS[j])
        if mode < 3 and total:
            marks = {(stamp.date()-start).days for stamp, _, e in events
                     if probable_weekly_reset(e)}
            for i in marks:
                box(195+width*(i+.5)-6, 962, 12, 12, COLORS[3], 6)
            if marks:
                text(1124, 992, "Ponto laranja · provável reset semanal antecipado", 19, NOTE, anchor="rm")
    elif mode == 5:
        groups = defaultdict(Counter)
        for row in rows:
            kind = row[10] if len(row) > 10 else ("confirmed" if row[1] else "unknown")
            groups[row[1]][kind] += row[5]
        for x, label, color in [(70, "Conta", NOTE), (677, "Confirmada", TEAL),
                                (891, "Estimada", BLUE), (1125, "Total", INK)]:
            text(x, 451, label, 22, color, True, anchor="lm" if x == 70 else "rm")
        ordered = sorted(groups.items(), key=lambda p: -sum(p[1].values()))
        if len(ordered) > 9:
            named = [p for p in ordered if p[0]]
            limit = 7 if None in groups else 8
            ordered = named[:limit] + [("others", sum((v for _, v in named[limit:]), Counter()))]
            if None in groups:
                ordered.append((None, groups[None]))
        for i, (tag, values) in enumerate(ordered):
            y = 504 + i*56
            amount = sum(values.values())
            label = "Outras contas" if tag == "others" else labels.get(tag, "Desconhecida")
            text(70, y, label, 22, INK, True, 433)
            for x, kind, color in [(677, "confirmed", TEAL), (891, "estimated", BLUE)]:
                text(x, y, short(values[kind]) if values[kind] else "—", 22, color, True, anchor="rm")
            text(1125, y, short(amount) + f" · {100*amount/max(1, total):.1f}%".replace(".", ","), 21, INK, True, 225, "rm")
            box(70, y+18, 1055, 6, TRACK)
            left = 70
            for kind, color in (("confirmed", TEAL), ("estimated", BLUE), ("unknown", NOTE)):
                width = 1055 * values[kind] / max(1, total)
                box(left, y+18, width, 6, color)
                left += width
        subtitle = "Confirmada por recibo · Estimada pelo ciclo e saldo · Desconhecida sem evidência única"
    elif mode == 4:
        sums = Counter()
        for r in rows:
            sums[r[2]] += r[5]
        for i, (key, value) in enumerate(sums.most_common(10)):
            y = 453 + i*54
            text(70, y, f"{i+1:02}", 21, NOTE)
            text(119, y, key, 23, INK, width=444)
            box(585, y-9, 277, 18, TRACK, 9)
            box(585, y-9, 277*value/max(sums.values()), 18, BLUE if i else TEAL, 9)
            text(1028, y, short(value), 23, INK, True, 158, "rm")
            text(1130, y, f"{100*value/total:.1f}%".replace(".", ","), 22, NOTE, anchor="rm")
        subtitle = "Até 10 posições · participação nos tokens observados no período"
    elif mode == 6:
        heat = Counter()
        for stamp, *_, n, _i, _c, _o, _r in rows:
            heat[stamp.weekday(), stamp.hour] += n
        for i, day in enumerate(["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]):
            text(70, 494+i*67, day, 24, NOTE)
            for h in range(24):
                if i == 0 and h%3 == 0:
                    text(157+h*41, 438, f"{h:02}h", 21, NOTE)
                value = heat[i, h]
                color = ("#ecf1f7", "#b9e4e4", "#74cbc5", "#209993", "#126387", INK)[
                    1+round(value*4/max(heat.values())) if value else 0]
                box(152+h*41, 469+i*67, 37, 54, color, 6)
        subtitle = "Tons mais escuros indicam maior consumo de tokens."
    elif mode == 8:
        # Exigir uma leitura perto do fechamento. Não transformar uma semana incompleta em perda.
        closed = []
        for tag in labels:
            if account not in ("all", tag):
                continue
            last = None
            for stamp, week, end, _ in data["history"][tag]:
                if not 0 < end-stamp <= 1800 or not start <= now.fromtimestamp(end).date() or end > now.timestamp():
                    continue
                if last and abs(end-last[0]) <= 300:
                    closed.pop()
                last = (end, tag, week, stamp)
                closed.append(last)
        text(70, 446, "Conta   /   renovação", 23, NOTE)
        text(580, 446, "Utilizado", 23, TEAL)
        text(1125, 446, "Saldo final observado", 23, NOTE, anchor="rm")
        for i, (end, tag, value, stamp) in enumerate(sorted(closed, reverse=True)[:8]):
            y = 509+i*61
            text(70, y, labels[tag], 23, INK, True, 222)
            text(310, y, now.fromtimestamp(end).strftime("%d/%m %H:%M"), 22, NOTE)
            box(487, y-9, 329, 18, TRACK, 9)
            box(487, y-9, 329*(1-value/100), 18, TEAL, 9)
            text(922, y, f"{100-value:g}%", 22, TEAL, True, 103, "rm")
            text(1125, y, f"{value:g}%  ·  {(end-stamp+59)//60} min antes", 20, INK, False, 192, "rm")
        if not closed:
            text(600, 680, "Ainda sem leituras próximas da renovação semanal.", 27, NOTE, anchor="mm")
        subtitle = "Até 8 renovações · última leitura nos 30 min anteriores. O saldo pode ter mudado."
    else:
        # Cotas independentes. Células sem leitura ficam vazias, mesmo em dias de renovação.
        tags = [t for t in labels if account in ("all", t)]
        text(70, 438, "Semanal / 5h em %   ·   dia do mês   ·   — sem leitura", 23, NOTE)
        for j, day in enumerate(dates):
            text(350+j*780/days, 489, day.strftime("%d"), 22, NOTE, anchor="mm")
        for i, tag in enumerate(tags[:8]):
            y = 539+i*58
            text(68, y, labels[tag], 23, INK, True, 237)
            readings = {}
            for stamp, week, end, five in data["history"][tag]:
                readings[now.fromtimestamp(stamp).date()] = (week, five)
            for j, day in enumerate(dates):
                x = 350+j*780/days
                for k, value in enumerate(readings.get(day, (None, None))):
                    text(x, y-12+k*24, "—" if value is None else round(value), 20,
                         NOTE if value is None else "#c44141" if value==0 else TEAL if k==0 else BLUE, True, anchor="mm")
        subtitle = "Até 8 contas · filtre a conta para ver as demais. Cotas incluem uso fora do projeto."
        if not tags:
            text(600, 700, "Selecione uma conta cadastrada para ver a cota.", 28, NOTE, anchor="mm")
    if not total and mode < 7:
        box(60, 425, 1080, 553, "white")
        text(600, 694, "Sem tokens registrados neste filtro", 34, NOTE, True, anchor="mm")
    text(50, 1041, subtitle, 24, INK, True, 1100)
    coverage = "Leitura parcial · atualize para revisar" if data["partial"] else "Hoje em andamento"
    if data.get("hidden"):
        coverage += f"   ·   {data['hidden']} sessões fora das permissões"
    elif data.get("anonymous") and account in ("all", "unknown"):
        coverage += "   ·   Sem sessões anônimas no ranking" if mode == 4 else "   ·   Inclui totais anônimos"
    text(50, 1085, "Tokens do projeto   ·   " + coverage, 22, NOTE)
    missing = sum(r[5] for r in rows if not r[1])
    estimated = sum(r[5] for r in rows if len(r) > 10 and r[10] == "estimated")
    if mode < 7:
        text(50, 1120, f"Confirmada · {number(total-missing-estimated)}    Estimada · {number(estimated)}    "
             f"Desconhecida · {number(missing)}", 21, NOTE, width=1100)
    if show_cycles:
        measured = [e["tokens"] for e in cycles if e.get("tokens") is not None]
        text(50, 1163, f"Ciclos de 5h das contas · {number(sum(measured))} tokens fora do total do projeto"
             f" · {len(measured)}/{len(cycles)} medidos", 22, INK, True)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def report(service, owner, scope, mode, account, days):
    if mode in (12, 13):
        from core.consumption import record
        from core.token_history import accounts
        now = datetime.now()
        labels = accounts(service.gate, owner, scope)
        data = dict(now=now, labels=labels, history={}, resets={}, rows=[])
        for tag in labels:
            if account in ("all", tag):
                with record(service.gate, owner, scope, tag, now.timestamp()) as state:
                    data["history"][tag] = state.get("history", [])
                    data["resets"][tag] = state.get("resets", [])
    else:
        data = collect(service, owner, scope)
    return render(data, mode, account, days)
