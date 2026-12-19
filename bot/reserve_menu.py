"""Reserva semanal no privado pareado."""
from core import weekly_reserve as reserve
from core.desktop_profiles import workspace_label
from core.telegram_settings import names
from core.usage_profiles import list_accounts, scope_for
from bot.desktop_ui import ACCOUNTS, HOME


async def menu(update, context, panel, tag=None, page=0, op=None, value=None, expected=None, confirm=False):
    gate = context.bot_data["desktop"].gate
    owner = update.effective_user.id
    scope = scope_for(gate, owner)
    args = gate, owner, scope
    cfg = reserve.settings(*args)
    labels = names(gate, owner)
    rows = list_accounts(*args)
    titles = {r.tag: labels.get(r.tag, f"Conta {i}") + " · " + workspace_label(r.kind)
              for i, r in enumerate(rows, 1)}
    if tag and tag not in titles:
        return await panel(update, context, "Conta indisponível.", [ACCOUNTS])
    title = titles.get(tag, "Todas as contas")
    back = ("Voltar", ("reserve", tag, page))
    notice = ""
    if op:
        if cfg != expected:
            return await panel(update, context, "A configuração mudou. Revise a reserva.", [back])
        if not confirm:
            action = {"release": "Liberar até a próxima renovação semanal", "inherit": "Usar o padrão global",
                      "toggle": "Desativar a proteção global" if cfg.get("enabled") else "Ativar para contas atuais e futuras",
                      "set": f"Definir {value}%"}[op]
            return await panel(update, context, f"❄️ {title}\n\n{action}?\n\nA reserva vale em todos os projetos. "
                               "O Telecode não controla outros aplicativos nem interrompe tarefas.",
                               [("✅ Confirmar", ("reserve", tag, page, op, value, cfg, True)), back])
        reserve.change(*args, cfg, op, tag, value)
        cfg = reserve.settings(*args)
        context.bot_data.pop("account_display", None)
        context.bot_data.pop("capacity", None)
        notice = "✅ Alteração salva.\n\n"
    buttons = []
    if tag is None:
        buttons.append(("Desativar reserva" if cfg.get("enabled") else "Ativar reserva",
                        ("reserve", None, page, "toggle", None, cfg)))
    else:
        end = reserve.cycle_end(*args, tag)
        if reserve.percent(cfg, tag) and end and cfg.get("released", {}).get(tag) != end:
            buttons.append(("🔓 Liberar neste ciclo", ("reserve", tag, page, "release", end, cfg)))
        buttons.append(("Usar padrão", ("reserve", tag, page, "inherit", None, cfg)))
    if tag or page == -1:
        for n in range(0 if tag else 1, 16):
            buttons.append((f"{n}%" if n else "Excluir da reserva", ("reserve", tag, max(page, 0), "set", n, cfg)))
        buttons.append(("Voltar", ("reserve", None, max(page, 0))))
    else:
        buttons.append(("Ajustar percentual padrão", ("reserve", None, -1)))
        for row in rows[page*7:page*7+7]:
            buttons.append((titles[row.tag][:54], ("reserve", row.tag, page)))
        if page:
            buttons.append(("Anteriores", ("reserve", None, page-1)))
        if len(rows) > page*7+7:
            buttons.append(("Próximas", ("reserve", None, page+1)))
    detail = reserve.summary(cfg) + ("\n" + reserve.summary(cfg, tag, end) if tag else "")
    await panel(update, context, notice + f"❄️ Reserva semanal · {title}\n{detail}\n\n"
                "O percentual é um teto. O saldo protegido diminui conforme o tempo útil e o ritmo de consumo. "
                "A última janela considera o prazo mais próximo. Consulte /limites para atualizar.",
                buttons + [ACCOUNTS, HOME])
