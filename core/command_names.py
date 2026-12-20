"""Nomes públicos dos comandos, sem dependência do cliente Telegram."""
import re
from contextvars import ContextVar

DEFAULT = "pt"
LANGUAGES = ("pt", "en")

# A ordem dos nomes e das descrições segue LANGUAGES.
# Um comando só entra nas sugestões quando incluído no menu daquele modo.
_NAMES = {
    "start": "iniciar", "menu": "menu", "id": "id", "lock": "desparear", "unlock": "desbloquear",
    "language": "idioma", "help": "ajuda", "chats": "conversas", "model": "modelo", "effort": "esforco",
    "account": "conta", "accounts": "contas", "performance": "desempenho", "usage": "limites", "top3": "top3", "consumption": "consumo",
    "security": "seguranca", "resets": "renovacoes", "cycles": "ciclos", "topics": "topicos", "link": "vincular",
    "refresh": "atualizar", "status": "status", "history": "historico", "mode": "modo",
    "watch": "acompanhar", "unwatch": "cancelar_aviso", "release": "liberar",
    "login": "entrar", "cancel_login": "cancelar_login", "projects": "projetos", "cd": "pasta",
    "new": "nova", "resume": "retomar", "sessions": "sessoes", "queue": "fila",
    "send": "enviar", "draft": "rascunho", "voice": "voz", "steer": "orientar",
    "active": "ativas", "stop": "parar", "cancel": "cancelar", "bankedreset": "renovacao",
}
NAMES = {"pt": _NAMES, "en": {key: key for key in _NAMES}}
ALIASES = {"quota": "usage"}
for language in NAMES.values():
    for key, name in language.items():
        if ALIASES.setdefault(name, key) != key:
            raise ValueError(f"Comando ambíguo: {name}")


def aliases(*keys):
    return tuple(name for name, key in ALIASES.items() if key in keys)


def canonical(text, username=None):
    """Preservar texto comum. O chamador decide se aceita argumentos."""
    if not text.startswith("/"):
        return text
    name, sep, target = text[1:].lower().partition("@")
    if sep and (not isinstance(username, str) or not target or target != username.lower()):
        return "/"
    return "/" + ALIASES.get(name, name)


def locale(preference, user=None):
    if preference in LANGUAGES:
        return preference
    raw = getattr(user, "language_code", None)
    code = raw.lower().replace("_", "-").split("-")[0] if isinstance(raw, str) else ""
    return code if code in LANGUAGES else DEFAULT


_language = ContextVar("command_language", default=DEFAULT)
COMMAND = re.compile(r"(?<![\w/@.\\])/(?P<name>" + "|".join(map(re.escape, ALIASES)) + r")(?![\w/@\\-])")


def use_language(lang):
    # Cada tarefa assíncrona herda seu próprio contexto.
    _language.set(lang if lang in LANGUAGES else DEFAULT)


def command_ref(key):
    return "/" + NAMES[_language.get()][key]


def instructions(template):
    """Apenas para instruções constantes do aplicativo, nunca para textos interpolados."""
    return COMMAND.sub(lambda m: command_ref(ALIASES[m["name"]]), template)
