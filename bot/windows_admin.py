"""Administração local do painel Windows. Nunca devolve provas ou credenciais à janela."""
import asyncio
from pathlib import Path
import secrets
import time
from types import SimpleNamespace

from telegram import Bot
from core import cycles
from core.command_names import command_ref
from bot.account_lifecycle import archived_routes, change
from bot.forum import Forum, inspect_group, title_forum, group_names
from bot.topic_import import control, enqueue, plan as import_plan, progress
from bot.topic_sync import isolated
from bot.topic_sync import configure as sync_mode, apply_batch, preview, detached, MODES as SYNC_MODES
from bot.selection import account_proof, snapshot, forget_route
from core.account_desktop import AccountDesktop
from core.consumption import current as current_plan, configure, describe, INVALID
from core.desktop_rpc import DesktopError
from core.conversation_routes import project_key
from core.desktop_profiles import workspace_label
from core.desktop_usage import collect_usage
from core.limit_display import pace_indicator
from core.usage_goals import fmt
from core.telegram_settings import (capacity_threshold, forums, preferences, priority_thread, rename,
                                    set_switch, save_selection)
from core.usage_profiles import (confirm_at_pc, enroll, list_accounts, read_catalog,
                                 registration_lock, scope_for, verify_scope)
from core.usage_rpc import login_destinations, retire_profile


def _windows_pace(status):
    pace = pace_indicator(status) if status else None
    if not pace:
        return None
    minimum = status.goal.minimum_left
    return dict(position=pace.position, color=pace.color, label=pace.label,
                windowLines=status.window_lines,
                warning=f"Sobra mínima estimada · {fmt(minimum)} pp" if minimum >= .005 else None)


class PanelError(Exception):
    pass


def require(condition, message="Os dados mudaram. Atualize o painel e tente novamente."):
    if not condition:
        raise PanelError(message)


async def manage(req):
    data = req["options"]
    action = data["op"]
    project = Path(req["project"])
    key = project_key(project)
    enabled = req.get("input") is True
    service = AccountDesktop(project, enabled)
    gate = service.gate
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    if action == "performance":
        return dict(summary=service.outbox.performance(scope))
    prefs = preferences(gate, owner, scope)
    routes = service.routes(owner)
    accounts = list_accounts(gate, owner, scope)
    groups = forums(prefs)
    local = {str(cid): g for cid, g in groups.items() if g["project"] == key}
    target = data.get("group")
    group = local.get(target) if target else next(iter(local.values()), None)
    if target == "new":
        group = None
    elif target and not group and action == "panel":
        group = next(iter(local.values()), None)
    elif target and not group:
        raise PanelError("Grupo indisponível neste projeto.")
    topics = group["topics"] if group else {}
    selected = prefs.get("selection") or {}
    auto = key in prefs.get("auto_switch", [])
    restoring = prefs.get("auto_restore", True)
    exclusive = set(prefs.get("exclusive_chats", {}).values()) - {None}

    def can_prioritize(saved):
        route = ids.get(saved.get("account"))
        return bool(enabled and restoring and route and route.granted and saved.get("thread_id")
                    and saved["thread_id"] not in exclusive and saved.get("tree"))

    # Identificadores opacos e descartáveis. Uma posição da lista nunca identifica a conta.
    from core import reset_plan
    from core import weekly_reserve as reserve
    reservation = reserve.settings(gate, owner, scope)
    forecast = reset_plan.read(gate, owner, scope)
    plans = {a.tag: current_plan(gate, owner, scope, a.tag) for a in accounts}
    threshold = prefs.get("capacity_threshold", 0)
    # Uma troca de emoji não invalida o painel. Conta, sessão, versão e permissões continuam na prova.
    revision_group = group
    transient = {"indicator", "applied_icon", "icon_uncertain"}
    if group and any(transient.intersection(row) for row in topics.values()):
        revision_group = dict(group, topics={num: {k: v for k, v in row.items() if k not in transient}
                                             for num, row in topics.items()})
    cycle_on, hours, eligible, chosen, manual, cycle_rev = cycles.settings(service, owner)
    revision = gate.usage_catalog_proof(owner, "windows:v1:" + scope,
        [key, enabled, auto, restoring, cycle_rev, selected, prefs.get("priority_threads", []), prefs["names"], read_catalog(gate, owner, scope),
         [a.tag for a in accounts], revision_group, list(local), plans, forecast, reservation, threshold, prefs.get("exclusive_chats", {})])
    ids = {account_proof(service, owner, scope, r): r for r in routes}
    archived = {account_proof(service, owner, scope, r): r for r in archived_routes(service, owner)}
    deadline_ids = {gate.usage_catalog_proof(owner, "deadline:" + scope, a.tag): a for a in accounts}
    if action == "charts":
        from base64 import b64encode
        from core.token_history import accounts as chart_accounts, anonymous_stats, match_stats
        from core.usage_charts import MODES, report
        code = data.get("refId") or "all"
        require(code in ("all", "unknown") or code in deadline_ids)
        tag = deadline_ids[code].tag if code in deadline_ids else code
        mode, days = data.get("value", "").split("/")
        require(mode.isdigit() and int(mode) in range(len(MODES)) and days in ("7", "14"))
        include = anonymous_stats(gate, owner, scope, key)
        match = match_stats(gate, owner, scope, key)
        png = await asyncio.to_thread(report, service, owner, scope, int(mode), tag, int(days))
        require(accounts == list_accounts(gate, owner, scope))
        require(include == anonymous_stats(gate, owner, scope, key) and match == match_stats(gate, owner, scope, key))
        options = [dict(refId="all", name="Todas as contas")]
        labels = chart_accounts(gate, owner, scope)
        options.extend(dict(refId=ref, name=labels[a.tag]) for ref, a in deadline_ids.items())
        options.append(dict(refId="unknown", name="Sem atribuição"))
        return dict(image=b64encode(png).decode("ascii"), rows=options)
    if action == "panel":
        rows = []
        for i, (ref, a) in enumerate(deadline_ids.items(), 1):
            plan = plans[a.tag]
            cycle_end = reserve.cycle_end(gate, owner, scope, a.tag) if reserve.percent(reservation, a.tag) else None
            mode = plan[0] if plan else "off"
            deadline = (str(plan[1]) if mode == "lead" else describe(plan)) if plan else ""
            route = next((r for r in routes if r.tag == a.tag), None)
            rows.append(dict(id=account_proof(service, owner, scope, route) if route else "",
                             refId=ref, mode=mode, deadline=deadline, reserveInfo=reserve.summary(reservation, a.tag, cycle_end),
                             reserveEnd=str(cycle_end or "") if reservation.get("released", {}).get(a.tag) != cycle_end else "", cycle=route in chosen,
                             name=prefs["names"].get(a.tag, f"Conta {i}"),
                             kind=workspace_label(a.kind), label=a.label or "E-mail indisponível",
                             active=bool(route and route.granted and selected.get("account") ==
                                         account_proof(service, owner, scope, route)),
                             granted=bool(route and route.granted)))
        inactive = [dict(id=ref, name=r.name, label=r.label, kind=workspace_label(r.kind), archived=True)
                    for ref, r in archived.items()]
        names = {}
        if local:
            try:
                async with asyncio.timeout(6), Bot(req["token"]) as bot:
                    names = await group_names(bot, local.values())
            except Exception:
                pass
        job = (group or {}).get("job")
        lines, events = cycles.overview(service, owner, eligible, chosen)
        return dict(reserveOn=bool(reservation.get("enabled")), reservePercent=reservation.get("percent", 3),
                    reserveInfo=reserve.summary(reservation), forecast=reset_plan.summary(forecast), hasForecast=bool(forecast),
                    cycleManual=manual, cycleEnabled=cycle_on, cycleHours=hours,
                    cycleDetails="\n\n".join(lines) or "Nenhuma conta autorizada para ciclos.",
                    cycleLog=cycles.history(events, limit=None), revision=revision, threshold=threshold, rows=rows, archived=inactive, linked=bool(group), plain=bool(group and group.get("plain")),
                    groups=[dict(id=k, name=names.get(int(k), "Grupo indisponível · …" + k[-4:])) for k in local] +
                           [dict(id="new", name="＋ Vincular outro grupo")],
                    project=project.name, automatic=auto, restoring=restoring,
                    privateReady=can_prioritize(selected), privateExclusive=selected.get("thread_id") in exclusive,
                    privatePriority=can_prioritize(selected) and priority_thread(gate, owner, scope, key, selected),
                    group=str(group["chat"]) if group else "",
                    sync=(group or {}).get("sync", "assist"),
                    reverse=(group or {}).get("reverse", "assist"),
                    importStatus=progress(job) if job else "", paused=bool(job and job["paused"] and job["queue"]),
                    retryPending=bool(job and not job["queue"] and job.get("pending")),
                    syncId=((group or {}).get("sync_account") or {}).get("account"),
                    browsers=[dict(id=k, name=v) for k, v in login_destinations().items()],
                    topics=[dict(id=k, recovery=bool(row.get("recovery")),
                                 priority=bool(row.get("priority")), exclusive=row["saved"]["thread_id"] in exclusive,
                                 canPrioritize=can_prioritize(row["saved"]) and not row.get("native_topic") and not row.get("recovery") and not row.get("desktop_mode"),
                                 name=("🔒 Exclusiva · " if row["saved"]["thread_id"] in exclusive else "") +
                                 ("🖥 Integrado · " if row.get("desktop_mode") else "") +
                                 ("⚡ " if row.get("priority") else "") +
                                 ("🔒 Histórico pendente · " if row.get("recovery") else "") +
                                 ("Conversa" if group.get("plain") else "Tópico " + k) + " · " +
                                 (ids[row["saved"]["account"]].name if row["saved"]["account"] in ids
                                  else "Conta indisponível")) for k, row in topics.items()])
    require(data.get("revision") == revision)
    if action in ("cycle_manual", "cycle_auto", "cycle_start", "cycle_pause", "cycle_hours", "cycle_add", "cycle_remove"):
        require(enabled)
        op = action.removeprefix("cycle_")
        value = ids.get(data.get("account")) if op in ("add", "remove") else data.get("value")
        try:
            cycles.change(service, owner, cycle_rev, op, value)
        except DesktopError as exc:
            raise PanelError(str(exc)) from None
        return dict(message="Alteração salva.")
    if action == "forecast_preview":
        date, _, margin = data.get("value", "").rpartition("|")
        require(margin in ("0", "30", "60", "120"))
        try:
            stamp, source = reset_plan.interpret(date, time.time())
            return dict(summary=reset_plan.preview(stamp, int(margin), source),
                        cursor=time.strftime("%d/%m/%Y %H:%M UTC", time.gmtime(stamp)) + "|" + margin)
        except DesktopError as exc:
            raise PanelError(str(exc)) from None
    if action == "limits":
        if not accounts:
            return dict(ranking=[], limits=[])
        ranking, overview, reports = [], {}, []
        blocks = await collect_usage(gate, owner, scope, project_ref=key, nicknames=prefs["names"], ranking=ranking,
                                     overview_data=overview, report_rows=reports)
        require(accounts == list_accounts(gate, owner, scope))
        verify_scope(gate, owner, scope)
        require([tag for tag, _, _ in reports] == [a.tag for a in accounts])
        return dict(summary=overview.get("text"), bars=overview.get("bars"),
                    paces=[_windows_pace(status) for _, status, _ in reports],
                    ranking=ranking, limits=["\n".join(b.splitlines()[2:]) for b in blocks])
    require(not service.outbox.busy(), "Há um envio pendente. Conclua-o antes de alterar o cadastro.")
    route = ids.get(data.get("account"))
    value = data.get("value", "")
    if group and group.get("migration") and action in ("sync", "import", "control", "recover", "batch", "create", "attach", "change", "detach", "topic_priority", "exclusive_topic"):
        raise PanelError(f"Migração pendente. Abra {command_ref('topics')} no privado para continuar.")
    if action in ("models", "model_save"):
        from core.prompt_usage import options as model_options, configure as save_model, pin_detail, title as model_title
        tid = data.get("thread")
        require(enabled and route and route.granted and isinstance(tid, str) and tid)
        await service.choose(owner, route)
        view, _, _, _ = await service.history(owner, tid, structured=True)
        pairs = await model_options(service, owner, view)
        proof = gate.usage_catalog_proof(owner, "models:" + scope,
                                        [snapshot(service, owner, scope, view), view.preference, pairs])
        if action == "models":
            return dict(summary=pin_detail(service, owner, scope, view, route.tag),
                        rows=[dict(id=proof + "/" + str(i), name=model_title(pair)) for i, pair in enumerate(pairs)],
                        cursor=proof)
        parts = value.split("/")
        require(len(parts) == 3 and parts[0] == proof and parts[1].isdigit())
        index, mode = int(parts[1]), parts[2]
        require(mode == "auto" or (mode in ("once", "fixed") and index < len(pairs)))
        save_model(service, owner, view, scope, None if mode == "auto" else pairs[index], mode, view.preference)
        return dict(message=f"Preferência salva. Use {command_ref('refresh')} para atualizar o fixado no Telegram.")
    if action == "reserve":
        account = deadline_ids.get(data.get("refId"))
        op, _, number = value.partition("|")
        require(op in ("set", "toggle", "individual", "inherit", "release"))
        local = op in ("individual", "inherit", "release")
        require(not local or account is not None)
        require(not number or (len(number) <= 12 and number.isascii() and number.isdigit()))
        try:
            reserve.change(gate, owner, scope, reservation, "set" if op == "individual" else op,
                           account.tag if local else None, int(number) if number else None)
        except DesktopError as exc:
            raise PanelError(str(exc)) from None
        return dict(message="Reserva atualizada. Consulte os limites para atualizar o saldo.")
    if action == "threshold":
        require(value in ("0","10","20","30","40","50"))
        capacity_threshold(gate, owner, scope, int(value))
        return dict(message="Alerta de capacidade atualizado.")
    if action in ("forecast_set", "forecast_clear"):
        try:
            stamp, minutes = None, 0
            if action == "forecast_set":
                date, _, margin = value.partition("|")
                require(margin in ("0", "30", "60", "120"))
                stamp = reset_plan.parse_time(date, time.time())
                minutes = int(margin)
            else:
                require(forecast is not None)
            updated = reset_plan.save(gate, owner, scope, forecast, stamp, minutes)
        except DesktopError as exc:
            raise PanelError("Confira a previsão e atualize o painel." if str(exc) not in
                             (reset_plan.INVALID, reset_plan.STALE) else str(exc)) from None
        return dict(message=reset_plan.summary(updated))
    if action == "deadline":
        account = deadline_ids.get(data.get("refId"))
        require(account)
        try:
            plan = configure(gate, owner, scope, account, plans[account.tag], data.get("mode"), value)
        except DesktopError as exc:
            raise PanelError(INVALID if str(exc) == INVALID else "Atualize o painel para editar o prazo.") from None
        return dict(message="Prazo atualizado · " + describe(plan))
    if action == "add":
        require(value in login_destinations())
        await enroll(gate, owner, scope, destination=value, confirm_local=True)
    elif action == "exclusive_private":
        from bot.exclusive import prepare
        require(enabled and restoring and route and route.granted)
        active, view, _ = await prepare(service, owner, route, route.title)
        require((preferences(gate, owner, scope).get("selection") or {}) == selected)
        save_selection(gate, owner, scope, snapshot(active, owner, scope, view))
        return dict(message=f"Conversa exclusiva selecionada. Abra {command_ref('refresh')} no privado.")
    elif action == "select":
        require(selected.get("thread_id") not in exclusive, "A conta desta conversa é fixa.")
        require(enabled and restoring and route and route.granted,
                "A seleção requer envio autorizado e retomada automática.")
        await service.choose(owner, route)
        view = None
        if selected.get("thread_id"):
            view, _, _, _ = await service.history(owner, selected["thread_id"], structured=True)
        saved = snapshot(service, owner, scope, view)
        require(saved and saved["thread_id"] == selected.get("thread_id") and
                saved["tree"] == selected.get("tree"),
                "A conversa original não foi confirmada. Seleção mantida.")
        require((preferences(gate, owner, scope).get("selection") or {}) == selected)
        if can_prioritize(selected) and priority_thread(gate, owner, scope, key, selected):
            priority_thread(gate, owner, scope, key, selected, False)
        save_selection(gate, owner, scope, saved)
    elif action == "private_priority":
        require(can_prioritize(selected))
        priority_thread(gate, owner, scope, key, selected, not priority_thread(gate, owner, scope, key, selected))
    elif action == "switch":
        require(enabled)
        set_switch(gate, owner, scope, key, not auto)
    elif action in ("remove", "archive", "restore"):
        ref = data.get("account")
        route = route or archived.get(ref)
        require(route)
        try:
            return dict(message=await change(service, owner, route, ref in archived, action, retire=retire_profile))
        except DesktopError as exc:
            raise PanelError(str(exc)) from None
    elif action in ("rename", "permission"):
        require(route)
        if action == "rename":
            with registration_lock():
                row = next(a for a in accounts if a.tag == route.tag)
                rename(gate, owner, scope, row, value.strip() or None)
            if any(ref[64:] == row.tag for ref in preferences(gate, owner, scope).get("exclusive_renames", [])):
                return dict(message="Apelido salvo. O bot atualizará a conversa exclusiva e os tópicos ao conectar.")
        elif action == "permission":
            require(enabled or route.granted)
            await service.permission(owner, route, not route.granted)
            if route.granted:
                forget_route(service, owner, route)
    elif action == "chats":
        require(enabled and route and route.granted)
        await service.choose(owner, route)
        query = data.get("query", "")
        require(isinstance(query, str) and len(query) <= 120)
        chats, cursor = await service.topic_candidates(owner, query, value or None)
        linked = {t["saved"]["thread_id"] for t in topics.values()}
        return dict(chats=[dict(id=tid, name=("🔗 " if tid in linked else "") + title_forum(name) + " · " + tid[-8:],
                                linked=tid in linked) for tid, name, _ in chats], cursor=cursor or "")
    else:
        if action == "group":
            require(enabled and not group and len(value) <= 17 and value.startswith("-") and value[1:].isascii()
                    and value[1:].isdigit() and 0 < -int(value) < 2**52, "Informe o ID negativo do grupo.")
            require(int(value) not in groups, "Esse grupo já pertence a um projeto. Desvincule na origem.")
        forum = Forum(None, service, int(value) if action == "group" else (group or {}).get("chat"))
        current = forum.load(owner)
        if action == "unlink":
            require(current)
            forum.remove(owner)
            from bot.group_commands import unregister
            try:
                async with Bot(req["token"]) as bot:
                    await unregister(bot, owner, current["chat"])
            except Exception:
                return dict(message="Grupo desvinculado. Não foi possível confirmar a remoção das sugestões.")
        elif action == "exclusive_topic":
            from bot.exclusive import bind
            require(enabled and restoring and current and not current.get("plain") and route and route.granted)
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                name = await inspect_group(bot, owner, current["chat"])
                notice = (f"Grupo · {name}\nProjeto · {project.name}\nConta · {route.title}\n\n"
                          "Criar ou vincular a conversa exclusiva? O grupo verá título e limites. "
                          "A conta será fixa. Nenhum prompt será enviado.")
                require(await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Tópico exclusivo"), "Cancelado.")
                result = await bind(forum, owner, current["key"], route, route.title)
                return dict(message=result or "A conversa exclusiva já está vinculada neste grupo.")
        elif action == "topic_priority":
            row = topics.get(value)
            require(current and row and can_prioritize(row["saved"]) and not row.get("native_topic")
                    and not row.get("recovery"))
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                await inspect_group(bot, owner, current["chat"], plain=current.get("plain", False))
                forum.set_priority(owner, current["key"], int(value), row["version"], not row.get("priority"))
        elif action == "detach":
            require(current and value in topics)
            forum.save(owner, detached(current, value))
        elif action == "group":
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                chat = int(value)
                plain = not bool((await bot.get_chat(chat)).is_forum)
                name = await inspect_group(bot, owner, chat, plain=plain)
                forum.request = (time.monotonic(), chat, None, name, secrets.token_hex(8), plain)
                await forum.authorize_group(owner, forum.request)
        elif action == "recover":
            require(enabled and restoring and current and value in topics and topics[value].get("recovery"))
            from bot.topic_recovery import recover
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                return dict(message=await recover(forum, owner, current["key"], int(value), topics[value]["version"]))
        elif action == "control":
            if value == "reserve":
                require(enabled and restoring and current and not current.get("plain"))
            require(current and current.get("job"))
            return dict(message=control(forum, owner, current["key"], current["job"]["token"], value))
        elif action == "import":
            require(enabled and current and current.get("sync_account") and restoring,
                    "Defina a conta padrão com Aplicar ao grupo e habilite a retomada.")
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                session = await isolated(forum, owner, current["sync_account"])
                rows, summary = await import_plan(forum, owner, session, current["key"])
                if not rows:
                    return dict(message=summary)
                notice = (f"{forum.group_name} · {project.name}\nConta padrão · {session.route.title}\n\n{summary}"
                          "\n\nCriar os tópicos com títulos e limites? O bot fará a importação quando estiver ativo.")
                require(await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Importar"), "Cancelado.")
                await forum.check(owner, current["key"])
                enqueue(forum, owner, current["key"], current["sync_account"], rows)
                return dict(message=f"Importação agendada. Acompanhe em {command_ref('topics')} ou atualize este painel.")
        elif action in ("sync", "batch"):
            require(enabled and current and not current.get("plain") and restoring)
            if action == "sync" and value == "manual" and not data.get("reverse"):
                sync_mode(forum, owner, current["key"], value, None)
                return dict(message="Sincronização manual.")
            require(route and route.granted)
            await service.choose(owner, route)
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                name = await inspect_group(bot, owner, current["chat"])
                notice = f"{name} · {project.name}\nConta · {route.title}\n\n"
                if action == "sync":
                    reverse = data.get("reverse", current.get("reverse", "assist"))
                    require(value in SYNC_MODES and reverse in SYNC_MODES)
                    notice += (f"Codex → Telegram · {SYNC_MODES[value]}\nTelegram → Codex · {SYNC_MODES[reverse]}\n\n"
                               "Aplicar esta conta padrão aos novos vínculos e encerrar sugestões anteriores? "
                               "No automático, títulos e limites podem ser publicados ou uma conversa vazia "
                               "pode ser criada sem nova confirmação.")
                else:
                    tids = data.get("threads")
                    require(isinstance(tids, list) and all(isinstance(t, str) for t in tids))
                    batch = await preview(forum, owner, service, tids)
                    notice += "\n".join(f"• {title} · {s['thread_id'][-8:]}" for s, title, _ in batch)
                    if any(getattr(ctx, "reservation", None) for _, _, ctx in batch):
                        notice += "\n🔒 Conversas ocupadas terão o envio bloqueado até validar o histórico."
                    notice += ("\n\nCriar tópicos com títulos e limites? Cada envio confirmado poderá "
                               "compartilhar o histórico original com esta conta.")
                require(await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Tópicos"), "Cancelado.")
                if action == "batch":
                    return dict(message=await apply_batch(forum, owner, service, current["key"], batch))
                await forum.check(owner, current["key"])
                sync_mode(forum, owner, current["key"], value, service, reverse=reverse)
                return dict(message="Conta padrão e sincronização salvas.")
        elif action in ("create", "change", "attach"):
            require(enabled and current and route and route.granted and restoring,
                    "Confira o grupo, a autorização de envio e a retomada automática.")
            require(action != "change" or value in topics)
            if action == "change":
                require(not topics[value].get("desktop_mode"), f"Volte ao modo isolado no tópico com {command_ref('mode')}.")
                require(topics[value]["saved"]["thread_id"] not in exclusive, "A conta deste tópico é fixa.")
            old = topics.get(value) if action == "change" else None
            require(not (old or {}).get("recovery"), "Recupere o histórico antes de trocar a conta.")
            service.topic_origin = (old or {}).get("origin")
            tid = old["saved"]["thread_id"] if old else data["thread"]
            await service.choose(owner, route)
            view, name, _, _ = await service.history(owner, tid, structured=True)
            context = SimpleNamespace(user_data=dict(link=view, selected=tid))
            expected = forum.selection(owner, context)
            title = title_forum(name)
            topic = None
            if current.get("plain"):
                require(action != "attach" and (old or not topics), "Desvincule primeiro a conversa do grupo.")
                topic = 1 if old else None
            elif action != "create":
                require(value.isascii() and value.isdigit() and 1 < int(value) < 2**31,
                        "Informe o número do tópico, exceto o Geral.")
                topic = int(value)
                require(old or str(topic) not in topics)
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                group_name = await inspect_group(bot, owner, current["chat"], plain=current.get("plain", False))
                destination = "Conversa do grupo" if current.get("plain") else f"Tópico · {topic or 'Novo'}"
                notice = (f"Grupo · {group_name}\n{destination}\n"
                          f"Conversa · {title}\nConta · {route.title} · {route.label}\n\n"
                          "O título e os limites ficarão visíveis no grupo. Cada envio confirmado poderá "
                          "compartilhar o contexto original com essa conta. Continuar?")
                require(await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Vincular tópico"),
                        "Vínculo cancelado.")
                return dict(message=await forum.link(owner, context, current["key"], topic, expected,
                                                      title, old["version"] if old else None))
        else:
            raise PanelError("Ação desconhecida.")
    verify_scope(gate, owner, scope)
    return dict(message="Alteração salva.")
