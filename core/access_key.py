"""Chave local e autorização persistida do bot privado."""
import hmac
import hashlib
import json
import re
import secrets
import time
import os
import subprocess
from pathlib import Path
from core.command_names import command_ref
from config import Config, DATA_DIR

KEY_FILE = DATA_DIR / "access_key.json"
MAX_FAILURES = 5
LOCKOUT_SECONDS = 15 * 60


# Os rótulos são apenas para exibição. A autorização continua usando as provas HMAC.
WORKSPACE_TYPES = {
    "personal": "Pessoal",
    "business": "Business",
    "enterprise": "Enterprise",
    "education": "Edu",
    "organization": "Organizacional",
}
_MASKED_EMAIL = re.compile(
    r"(?:[\w.+-]{3}\*{3}[\w.+-]{2}|[\w.+-]?\*{3})@[a-z0-9-]+(?:\.[a-z0-9-]+)+"
)


def _valid_label(value):
    return isinstance(value, str) and len(value) <= 262 and bool(_MASKED_EMAIL.fullmatch(value))


def mask_email(email):
    """Oculte também o único caractere de nomes curtos. Nunca use o endereço bruto como alternativa."""
    if not isinstance(email, str):
        return None
    local, _, domain = email.strip().casefold().partition("@")
    if not local or "*" in local or not email.isprintable() or len(local) > 64 or len(domain) > 253:
        return None
    if len(local) >= 7:
        masked = local[:3] + "***" + local[-2:]
    else:
        masked = local[:1] + "***" if len(local) > 1 else "***"
    label = f"{masked}@{domain}"
    return label if _valid_label(label) else None


def create_key(path: Path = KEY_FILE) -> str:
    """Cria a chave uma única vez, sem sobrescrever."""
    key = secrets.token_urlsafe(48)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump({"key": key}, f)
    try:
        if os.name == "nt":
            user = subprocess.check_output(["whoami"], text=True, encoding="utf-8").strip()
            subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            path.chmod(0o600)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return key


class AccessGate:
    def __init__(self, path: Path = KEY_FILE, clock=time.monotonic):
        self.path, self.clock = path, clock
        self.failures = {}

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            key = data["key"]
            if data.get("active", True) is not True or not isinstance(key, str) or len(key) < 40 or not key.isascii():
                return None
            return data
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    @staticmethod
    def _proof(key, user_id):
        return hmac.new(key.encode("ascii"), f"tg-access:{user_id}".encode("ascii"), hashlib.sha256).hexdigest()

    def _save(self, data):
        # Grava no mesmo arquivo para preservar as permissões restritas do Windows.
        with self.path.open("r+", encoding="utf-8") as file:
            json.dump(data, file)
            file.truncate()

    @staticmethod
    def _pair_proof(key, user_id):
        bot = hashlib.sha256(Config.TELEGRAM_BOT_TOKEN.encode()).hexdigest()
        return hmac.new(key.encode("ascii"), f"local-pair:v1:{bot}:{user_id}".encode(), hashlib.sha256).hexdigest()

    def pair(self, user_id, *, desktop_identity=None):
        """Somente pelo console local. A autorização não depende do nome no Telegram."""
        if type(user_id) is not int or not 0 < user_id < 2**52 or not Config.TELEGRAM_BOT_TOKEN:
            raise ValueError("Confira o ID numérico e a configuração do bot.")
        if not self.path.exists():
            create_key(self.path)
        data = self._read()
        if not data:
            raise ValueError("O arquivo de acesso está inválido ou desativado.")
        if data.get("paired_user_id") not in (None, user_id):
            raise ValueError("Já existe outro proprietário. Revogue o pareamento no PC antes de trocar.")
        data.pop("desktop_accounts", None)
        data.pop("desktop_labels", None)
        data.pop("desktop_workspace_types", None)
        data["usage_epoch"] = secrets.token_hex(16)
        data["paired_user_id"] = user_id
        data["pair_proof"] = self._pair_proof(data["key"], user_id)
        if desktop_identity:
            data["desktop_proof"] = self._desktop_proof(data, desktop_identity)
        else:
            data.pop("desktop_proof", None)
        self._save(data)

    def paired_user_id(self):
        data = self._read()
        if not data or not Config.TELEGRAM_BOT_TOKEN:
            return None
        user_id = data.get("paired_user_id")
        proof = data.get("pair_proof")
        if (type(user_id) is int and 0 < user_id < 2**52 and isinstance(proof, str)
                and proof.isascii() and hmac.compare_digest(proof, self._pair_proof(data["key"], user_id))):
            return user_id
        return None

    @staticmethod
    def _desktop_proof(data, identity):
        binding = f"desktop:v1:{data['pair_proof']}:{identity}"
        return hmac.new(data["key"].encode("ascii"), binding.encode(), hashlib.sha256).hexdigest()

    def allows_desktop(self, user_id, identity):
        data = self._read()
        if not data or not identity or not user_id or data.get("paired_user_id") != user_id:
            return False
        proof = data.get("desktop_proof")
        return (isinstance(proof, str) and proof.isascii()
                and data.get("pair_proof") == self._pair_proof(data["key"], user_id)
                and hmac.compare_digest(proof, self._desktop_proof(data, identity)))

    def _bound_data(self, user_id):
        data = self._read() or {}
        if (not user_id or data.get("paired_user_id") != user_id or not data.get("desktop_proof")
                or not Config.TELEGRAM_BOT_TOKEN
                or data.get("pair_proof") != self._pair_proof(data["key"], user_id)):
            raise ValueError("Pareie o Desktop no PC antes de autorizar contas.")
        return data

    @staticmethod
    def _account_proof(data, fingerprint):
        value = f"desktop-account:v1:{data['pair_proof']}:{data['desktop_proof']}:{fingerprint}"
        return hmac.new(data["key"].encode("ascii"), value.encode(), hashlib.sha256).hexdigest()

    def isolated_menu_proof(self, user_id, purpose):
        """Assina somente a preferência do menu. Não concede acesso ao Desktop."""
        data = self._read()
        if (not data or not Config.TELEGRAM_BOT_TOKEN or data.get("paired_user_id") != user_id
                or data.get("pair_proof") != self._pair_proof(data["key"], user_id)):
            raise ValueError("Pareamento inválido.")
        binding = f"isolated-menu:v1:{data['pair_proof']}:{data.get('usage_epoch', 'legacy')}:{purpose}"
        return hmac.new(data["key"].encode("ascii"), binding.encode(), hashlib.sha256).hexdigest()

    def usage_scope(self, user_id):
        """Um novo pareamento invalida os perfis de limites, mesmo com o mesmo ID."""
        data = self._bound_data(user_id)
        epoch = data.get("usage_epoch", "legacy")
        return self._account_proof(data, f"usage-scope:v1:{epoch}")

    def usage_catalog_proof(self, user_id, scope, records):
        data = self._bound_data(user_id)
        payload = json.dumps(records, sort_keys=True, separators=(",", ":"))
        return self._account_proof(data, f"usage-catalog:v1:{scope}:{payload}")

    def desktop_tags(self, user_id):
        return tuple(self._bound_data(user_id).get("desktop_accounts", []))

    def desktop_accounts(self, user_id, fingerprint):
        data = self._bound_data(user_id)
        proofs = data.get("desktop_accounts", [])
        tag = self._account_proof(data, fingerprint)
        return tuple(proofs), tag

    def desktop_labels(self, user_id):
        data = self._bound_data(user_id)
        labels = data.get("desktop_labels")
        if not isinstance(labels, dict):
            return {}
        return {tag: labels[tag] for tag in data.get("desktop_accounts", [])
                if _valid_label(labels.get(tag))}

    def desktop_workspace_types(self, user_id):
        data = self._bound_data(user_id)
        kinds = data.get("desktop_workspace_types")
        if not isinstance(kinds, dict):
            return {}
        return {tag: kinds[tag] for tag in data.get("desktop_accounts", [])
                if isinstance(kinds.get(tag), str) and kinds[tag] in WORKSPACE_TYPES}

    def register_account(self, user_id, fingerprint, legacy_identity, *, original_only=False,
                         label=None, workspace_type=None):
        """Exclusivo do PC. Autorizações atreladas ao bot, proprietário, usuário ChatGPT e workspace."""
        data = self._bound_data(user_id)
        proofs = data.setdefault("desktop_accounts", [])
        tag = self._account_proof(data, fingerprint)
        if not proofs and not hmac.compare_digest(
                data["desktop_proof"], self._desktop_proof(data, legacy_identity)):
            raise ValueError("Selecione a conta original no Codex para validar o primeiro vínculo.")
        if original_only and proofs and proofs[0] != tag:
            raise ValueError("A conta selecionada não corresponde ao vínculo original.")
        added = tag not in proofs
        if added:
            proofs.append(tag)
        labels = data.get("desktop_labels")
        if not isinstance(labels, dict):
            labels = {}
        changed = _valid_label(label) and labels.get(tag) != label
        if changed:
            labels[tag] = label
            data["desktop_labels"] = labels
        kinds = data.get("desktop_workspace_types")
        if not isinstance(kinds, dict):
            kinds = {}
        if isinstance(workspace_type, str) and workspace_type in WORKSPACE_TYPES and kinds.get(tag) != workspace_type:
            kinds[tag] = workspace_type
            data["desktop_workspace_types"] = kinds
            changed = True
        if added or changed:
            self._save(data)
        return proofs.index(tag) + 1

    def unpair(self):
        data = self._read()
        if data:
            for key in ("paired_user_id", "pair_proof", "desktop_proof", "desktop_accounts", "usage_epoch",
                        "desktop_labels", "desktop_workspace_types", "authorized_user_id", "authorization_proof"):
                data.pop(key, None)
            self._save(data)

    def is_unlocked(self, user_id):
        data = self._read()
        if not data or data.get("authorized_user_id") != user_id:
            return False
        proof = data.get("authorization_proof")
        return isinstance(proof, str) and proof.isascii() and hmac.compare_digest(proof, self._proof(data["key"], user_id))

    def unlock(self, user_id, candidate):
        now = self.clock()
        failures, until = self.failures.get(user_id, (0, 0))
        if now < until:
            return False, "Muitas tentativas. Aguarde 15 minutos e tente novamente."
        if until:
            failures = 0
        data = self._read()
        key = data["key"] if data else None
        if key and candidate.isascii() and hmac.compare_digest(candidate, key):
            data["authorized_user_id"] = user_id
            data["authorization_proof"] = self._proof(key, user_id)
            try:
                self._save(data)
            except OSError:
                return False, "❌ Não foi possível salvar a autorização local."
            self.failures.pop(user_id, None)
            return True, f"✅ Acesso liberado enquanto a chave estiver ativa. Use {command_ref('start')} para abrir o menu."
        failures += 1
        self.failures[user_id] = (failures, now + LOCKOUT_SECONDS if failures >= MAX_FAILURES else 0)
        return False, "❌ Chave inválida ou indisponível."

    def lock(self, user_id):
        data = self._read()
        if data and data.get("authorized_user_id") == user_id:
            data.pop("authorized_user_id", None)
            data.pop("authorization_proof", None)
            self._save(data)
