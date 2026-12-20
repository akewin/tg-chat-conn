"""Preferências assinadas do pareamento. As contas ainda exigem autorização própria."""

import hmac
import json
import re
import unicodedata
from uuid import uuid4

from core.command_names import command_ref
from core import security
from core.desktop_rpc import DesktopError
from core.usage_profiles import catalog_path, list_accounts, scope_for, verify_scope

_INVALID = "Preferências do Telegram inválidas. Confira o cadastro no PC."


def nickname(text):
    name = unicodedata.normalize("NFC", text.strip())
    if (not 1 <= len(name) <= 20 or not name[0].isalpha()
            or any(not (ch.isalnum() or ch in " _-") for ch in name)
            or "  " in name or re.fullmatch(r"conta[ _-]*\d+", name.casefold())):
        raise DesktopError("Use de 1 a 20 caracteres, começando com uma letra. "
                           "Você pode incluir números, espaços, hífen e sublinhado.")
    return name


def _path(scope):
    return catalog_path(scope).with_suffix(".telegram.json")


def _proof(gate, owner, scope, values):
    return gate.usage_catalog_proof(owner, "telegram-menu:v1:" + scope, values)


def preferences(gate, owner, scope):
    verify_scope(gate, owner, scope)
    path = _path(scope)
    if path.resolve() != path:
        raise DesktopError(_INVALID)
    if not path.exists():
        return {"names": {}, "pin": None}
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        values = record["values"]
        if not hmac.compare_digest(record["proof"], _proof(gate, owner, scope, values)):
            raise DesktopError(_INVALID)
        if values.get("language", "auto") not in ("auto", "pt", "en"):
            raise DesktopError(_INVALID)
        pin = values["pin"]
        if pin is not None and (type(pin) is not int or pin <= 0):
            raise DesktopError(_INVALID)
        if any(type(values.get(k, False)) is not bool for k in ("allow_copy", "pin_copy", "alert_previews", "monitor", "live_summaries", "usage_detailed", "private_reviews")):
            raise DesktopError(_INVALID)
        if type(values.get("auto_restore", True)) is not bool:
            raise DesktopError(_INVALID)
        if type(values.get("alerts", True)) is not bool:
            raise DesktopError(_INVALID)
        bindings = values.get("exclusive_chats", {})
        if not isinstance(bindings, dict):
            raise DesktopError(_INVALID)
        seen = set()
        for key, tid in bindings.items():
            if (not re.fullmatch("[a-f0-9]{128}", key) or (tid is not None
                    and (not re.fullmatch("[a-zA-Z0-9_-]{1,128}", tid) or tid in seen))):
                raise DesktopError(_INVALID)
            if tid is not None:
                seen.add(tid)
        pending = values.get("exclusive_renames", [])
        if not isinstance(pending, list) or any(not bindings.get(ref) for ref in pending):
            raise DesktopError(_INVALID)
        keys = values.get("priority_threads", [])
        if (not isinstance(keys, list) or (keys and not values.get("auto_restore", True))
                or any(not re.fullmatch("[a-f0-9]{64}", key) for key in keys)):
            raise DesktopError(_INVALID)
        followers = values.get("global_threads", [])
        if (not isinstance(followers, list) or not set(followers).issubset(keys)
                or ("global_account" in values and not re.fullmatch("[a-f0-9]{64}", values["global_account"]))):
            raise DesktopError(_INVALID)
        projects = values.get("auto_switch", [])
        if not isinstance(projects, list) or any(not re.fullmatch("[a-f0-9]{64}", key) for key in projects):
            raise DesktopError(_INVALID)
        if "selection" in values:
            saved = values["selection"]
            if (not values.get("auto_restore", True)
                    or set(saved) != {"account", "session", "thread_id", "tree"}
                    or not all(re.fullmatch("[a-f0-9]{64}", saved[k]) for k in ("account", "session"))):
                raise DesktopError(_INVALID)
            tid = saved["thread_id"]
            if tid is None:
                if saved["tree"] is not None:
                    raise DesktopError(_INVALID)
            elif not re.fullmatch("[a-zA-Z0-9_-]{1,128}", tid) or not re.fullmatch("[a-f0-9]{64}", saved["tree"]):
                raise DesktopError(_INVALID)
        for tag, label in values["names"].items():
            if not re.fullmatch("[a-f0-9]{64}", tag) or nickname(label) != label:
                raise DesktopError(_INVALID)
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        raise DesktopError(_INVALID) from None
    verify_scope(gate, owner, scope)
    return values


def _save(gate, owner, scope, values):
    # As alterações são síncronas no único loop do bot. Nunca gravar no
    # catálogo de permissões, mesmo durante um cadastro ou uma reconexão.
    verify_scope(gate, owner, scope)
    path = _path(scope)
    document = {"values": values, "proof": _proof(gate, owner, scope, values)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as output:
            json.dump(document, output)
        verify_scope(gate, owner, scope)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def isolated_epoch(gate, owner):
    try:
        return gate.isolated_menu_proof(owner, "epoch")
    except ValueError:
        raise DesktopError(_INVALID) from None


def isolated_language(gate, owner, epoch, value=None):
    """Guardar apenas a assinatura da escolha, separada das permissões do Desktop."""
    if isolated_epoch(gate, owner) != epoch:
        raise DesktopError(_INVALID)
    path = gate.path.with_suffix(".language")
    if path.is_symlink():
        raise DesktopError(_INVALID)
    try:
        if value is None:
            if path.is_file() and path.stat().st_size == 64:
                saved = path.read_bytes()
                for code in ("pt", "en"):
                    if hmac.compare_digest(saved, gate.isolated_menu_proof(owner, code).encode("ascii")):
                        return code
            return "auto"
        if value not in ("pt", "en", "auto"):
            raise DesktopError(_INVALID)
        tmp = path.with_suffix("." + uuid4().hex + ".tmp")
        try:
            with tmp.open("x", encoding="ascii") as output:
                output.write(gate.isolated_menu_proof(owner, value))
            if isolated_epoch(gate, owner) != epoch:
                raise DesktopError(_INVALID)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return value
    except (ValueError, OSError):
        raise DesktopError(_INVALID) from None


def set_language(gate, owner, scope, value):
    if value not in ("auto", "pt", "en"):
        raise DesktopError("Idioma inválido.")
    settings = preferences(gate, owner, scope)
    settings["language"] = value
    _save(gate, owner, scope, settings)


def names(gate, owner):
    try:
        return preferences(gate, owner, scope_for(gate, owner))["names"]
    except (DesktopError, OSError, ValueError, TypeError):
        # A leitura das conversas continua disponível com o rótulo padrão.
        return {}


def registered_name(gate, owner, scope, tag):
    labels = names(gate, owner)
    for number, row in enumerate(list_accounts(gate, owner, scope), 1):
        if row.tag == tag:
            return labels.get(tag, f"Conta {number}")
    raise DesktopError(f"A conta mudou. Confira {command_ref('accounts')}.")


def rename(gate, owner, scope, expected, text):
    values = preferences(gate, owner, scope)
    if expected not in list_accounts(gate, owner, scope):
        raise DesktopError(f"A conta mudou. Confira {command_ref('accounts')}.")
    labels = values["names"]
    if text is None:
        labels.pop(expected.tag, None)
    else:
        name = nickname(text)
        if any(k != expected.tag and v.casefold() == name.casefold() for k, v in labels.items()):
            raise DesktopError("Esse apelido já está em uso. Escolha outro.")
        labels[expected.tag] = name
    # A fila guarda somente os vínculos. Na execução sempre prevalece o último apelido.
    pending = {ref for ref, tid in values.get("exclusive_chats", {}).items()
               if tid and ref[64:] == expected.tag}
    if pending:
        values["exclusive_renames"] = sorted(pending.union(values.get("exclusive_renames", [])))
    _save(gate, owner, scope, values)
    return labels.get(expected.tag)


def finish_exclusive_rename(gate, owner, route, tid):
    values = preferences(gate, owner, route.scope)
    ref = exclusive_key(route)
    if (values.get("exclusive_chats", {}).get(ref) != tid or
            values["names"].get(route.tag) != route.nickname):
        raise DesktopError("Apelido alterado durante a sincronização.")
    values["exclusive_renames"] = [r for r in values.get("exclusive_renames", []) if r != ref]
    _save(gate, owner, route.scope, values)


def save_pin(gate, owner, scope, message_id, *, copyable=False):
    values = preferences(gate, owner, scope)
    values["pin"] = message_id
    values["pin_copy"] = copyable
    _save(gate, owner, scope, values)


def copy_allowed(gate, owner):
    if security.policy.level:
        return False
    try:
        return preferences(gate, owner, scope_for(gate, owner)).get("allow_copy", False)
    except (DesktopError, OSError, ValueError, TypeError):
        return False


def live_notice(gate, owner, scope):
    settings = preferences(gate, owner, scope)
    if not settings.get("monitor", True):
        return ""
    if security.policy.level or not settings.get("live_summaries", True):
        return "⏱ Atividade e tokens ao vivo.\n\n"
    return "🧠 Atividade, tokens e resumos disponíveis neste chat.\n\n"


def usage_detailed(gate, owner, scope, enabled=None):
    values = preferences(gate, owner, scope)
    if enabled is not None and enabled != values.get("usage_detailed", False):
        if type(enabled) is not bool:
            raise DesktopError(_INVALID)
        values["usage_detailed"] = enabled
        _save(gate, owner, scope, values)
    return values.get("usage_detailed", False)


def set_monitor(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if type(enabled) is not bool or values.get("monitor", True) == enabled:
        raise DesktopError("Preferência alterada. Abra o menu novamente.")
    values["monitor"] = enabled
    _save(gate, owner, scope, values)


def set_live_summaries(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if (security.policy.level or type(enabled) is not bool or not values.get("monitor", True)
            or values.get("live_summaries", True) == enabled):
        raise DesktopError("Preferência alterada. Abra o menu novamente.")
    values["live_summaries"] = enabled
    _save(gate, owner, scope, values)


def set_private_reviews(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if security.policy.level or type(enabled) is not bool or values.get("private_reviews", False) == enabled:
        raise DesktopError(_INVALID)
    values["private_reviews"] = enabled
    _save(gate, owner, scope, values)


def set_copy(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if type(enabled) is not bool or values.get("allow_copy", False) == enabled:
        raise DesktopError("Permissão alterada. Abra o menu novamente.")
    values["allow_copy"] = enabled
    _save(gate, owner, scope, values)


def save_selection(gate, owner, scope, selection, *, enabled=None):
    values = preferences(gate, owner, scope)
    if enabled is not None:
        if type(enabled) is not bool or values.get("auto_restore", True) == enabled:
            raise DesktopError("Permissão alterada. Abra o menu novamente.")
        values["auto_restore"] = enabled
        if not enabled:
            values.pop("priority_threads", None)
            values.pop("global_threads", None)
            values.pop("release_watches", None)
            for group in forums(values).values():
                group["topics"] = {}
                for k in ("sync", "sync_account", "seen", "suggestions", "since", "reverse", "job", "origins", "uncertain"):
                    group.pop(k, None)
    elif not values.get("auto_restore", True) or values.get("selection") == selection:
        return
    if selection and values.get("auto_restore", True):
        values["selection"] = selection
    else:
        values.pop("selection", None)
    _save(gate, owner, scope, values)


EXCLUSIVE = "🔒 Conversa exclusiva. Use a conta original em Conversas exclusivas. A troca está bloqueada."


def exclusive_chats(gate, owner, scope):
    return preferences(gate, owner, scope).get("exclusive_chats", {})


def exclusive_key(route):
    return route.project_key + route.tag


def reserve_exclusive(gate, owner, route, tid):
    """Reservar antes do efeito externo. Uma falha ambígua não permite criar outra sessão."""
    values = preferences(gate, owner, route.scope)
    bindings = values.setdefault("exclusive_chats", {})
    key = exclusive_key(route)
    if not values.get("auto_restore", True):
        raise DesktopError("Ative a retomada automática em Permissões para criar conversas exclusivas.")
    if tid is None:
        if key in bindings:
            raise DesktopError("Criação já iniciada. Abra Conversas exclusivas novamente.")
    elif (key not in bindings or bindings[key] is not None or tid in bindings.values()
          or not re.fullmatch("[a-zA-Z0-9_-]{1,128}", tid)):
        raise DesktopError(_INVALID)
    bindings[key] = tid
    _save(gate, owner, route.scope, values)


def global_ref(gate, owner, route):
    # O projeto deve autorizar o perfil separadamente a cada uso.
    return gate.usage_catalog_proof(owner, "global-account:v1:" + route.scope,
                                    [route.tag, route.profile_id, route.kind])


def global_account(gate, owner, scope):
    return preferences(gate, owner, scope).get("global_account")


def set_global_account(gate, owner, route, previous):
    values = preferences(gate, owner, route.scope)
    if previous != values.get("global_account"):
        raise DesktopError("A conta global mudou. Reabra as opções.")
    values["global_account"] = global_ref(gate, owner, route)
    _save(gate, owner, route.scope, values)


def priority_thread(gate, owner, scope, project, saved, enabled=None, *, follow=False):
    """Chave independente da conta, vinculada ao projeto, ID e árvore do privado."""
    if not saved or not saved.get("thread_id") or not saved.get("tree"):
        raise DesktopError(f"Reabra a conversa em {command_ref('chats')}.")
    key = gate.usage_catalog_proof(owner, "priority:v1:" + scope, [project, saved["thread_id"], saved["tree"]])
    values = preferences(gate, owner, scope)
    if saved["thread_id"] in values.get("exclusive_chats", {}).values():
        if enabled is not None:
            raise DesktopError(EXCLUSIVE)
        return False
    keys = set(values.get("priority_threads", []))
    followers = set(values.get("global_threads", []))
    if enabled is None:
        return key in (followers if follow else keys)
    if not values.get("auto_restore", True):
        raise DesktopError("Ative a retomada automática em Permissões para salvar a prioridade por conversa.")
    if type(enabled) is not bool or ((key in keys) == enabled and (not enabled or (key in followers) == follow)):
        raise DesktopError("Preferência alterada. Reabra a conversa.")
    if enabled:
        keys.add(key)
    else:
        keys.remove(key)
    if enabled and follow:
        followers.add(key)
    else:
        followers.discard(key)
    values["global_threads"] = sorted(followers)
    values["priority_threads"] = sorted(keys)
    _save(gate, owner, scope, values)


def switch_enabled(gate, owner, scope, project):
    return project in preferences(gate, owner, scope).get("auto_switch", ())


def set_switch(gate, owner, scope, project, enabled):
    values = preferences(gate, owner, scope)
    projects = set(values.get("auto_switch", ()))
    if type(enabled) is not bool or (project in projects) == enabled or not re.fullmatch("[a-f0-9]{64}", project):
        raise DesktopError(f"Permissão alterada. Abra {command_ref('accounts')} novamente.")
    if enabled:
        projects.add(project)
    else:
        projects.remove(project)
    values["auto_switch"] = sorted(projects)
    _save(gate, owner, scope, values)


THRESHOLDS = (0, 10, 20, 30, 40, 50)


def capacity_threshold(gate, owner, scope, value=None):
    values = preferences(gate, owner, scope)
    if value is not None:
        if type(value) is not int or value not in THRESHOLDS:
            raise DesktopError("Percentual inválido.")
        values["capacity_threshold"] = value
        _save(gate, owner, scope, values)
    return values.get("capacity_threshold", 0)


def alerts_enabled(gate, owner, scope):
    return preferences(gate, owner, scope).get("alerts", True)


def set_alert_previews(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if type(enabled) is not bool or values.get("alert_previews", False) == enabled:
        raise DesktopError("Permissão alterada. Abra o menu novamente.")
    values["alert_previews"] = enabled
    _save(gate, owner, scope, values)


def set_alerts(gate, owner, scope, enabled):
    values = preferences(gate, owner, scope)
    if type(enabled) is not bool or values.get("alerts", True) == enabled:
        raise DesktopError("Permissão alterada. Abra o menu novamente.")
    values["alerts"] = enabled
    _save(gate, owner, scope, values)


def save_watch(gate, owner, scope, key, previous, watch):
    values = preferences(gate, owner, scope)
    watches = values.setdefault("release_watches", {})
    if not values.get("auto_restore", True):
        raise DesktopError("Ative a retomada em Permissões no privado antes de acompanhar.")
    if watches.get(key) != previous:
        raise DesktopError(f"O acompanhamento mudou. Use {command_ref('refresh')}.")
    if watch is None:
        watches.pop(key, None)
    else:
        watches[key] = watch
    _save(gate, owner, scope, values)


def forums(values):
    """Conserve o primeiro vínculo de versões anteriores e rejeite IDs ambíguos."""
    groups = {}
    records = ([values["forum"]] if values.get("forum") else []) + values.get("more_forums", [])
    for item in records:
        chat = item["chat"]
        if type(chat) is not int or chat >= 0 or chat in groups:
            raise DesktopError(_INVALID)
        groups[chat] = item
    return groups


def save_forum(gate, owner, scope, forum, *, chat=None, expected=None, source=None):
    values = preferences(gate, owner, scope)
    groups = forums(values)
    if chat is None:
        chat = forum["chat"] if forum else values["forum"]["chat"]
    if source is not None:
        original = groups.get(source)
        if (not original or not forum or original["key"] != expected or original["project"] != forum["project"]
                or original.get("migration", {}).get("chat") != chat or (source != chat and chat in groups)):
            raise DesktopError(_INVALID)
        if source != chat:
            groups[chat] = groups.pop(source)
    if any(cid != chat and g.get("migration", {}).get("chat") == chat for cid, g in groups.items()):
        raise DesktopError(_INVALID)
    old = groups.get(chat)
    if old and (old["key"] != expected or (forum and old["project"] != forum["project"])):
        raise DesktopError("Grupo já vinculado. Confira o projeto de origem.")
    if expected and not old:
        raise DesktopError(_INVALID)
    if forum is None:
        groups.pop(chat, None)
    else:
        if forum["chat"] != chat:
            raise DesktopError(_INVALID)
        stored = dict(forum)
        # Mudar apenas o executor invalida painéis, mas preserva o aviso
        # já solicitado para a mesma conversa, sessão, conta e grupo.
        if old and old["key"] == forum["key"]:
            for item in values.get("release_watches", {}).values():
                if item.get("chat") != chat or item.get("group") != forum["key"]:
                    continue
                number = str(item["topic"])
                previous = old["topics"].get(number)
                new = forum["topics"].get(number)
                if (previous and new and previous.get("desktop_mode") != new.get("desktop_mode")
                        and previous["version"] == item["version"]
                        and item["saved"] == previous["saved"] == new["saved"]):
                    item["version"] = new["version"]
        if not values.get("auto_restore", True):
            stored["topics"] = {}
            for k in ("sync", "sync_account", "seen", "suggestions", "since", "reverse", "job", "origins", "uncertain"):
                stored.pop(k, None)
        groups[chat] = stored
    records = list(groups.values())
    values.pop("forum", None)
    values.pop("more_forums", None)
    if records:
        values["forum"] = records[0]
        if len(records) > 1:
            values["more_forums"] = records[1:]
    _save(gate, owner, scope, values)
