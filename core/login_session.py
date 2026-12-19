"""Login temporário do Codex, isolado da conta ativa."""

import hmac
import json
import math
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from core.command_names import command_ref
from core.codex_app_server import CodexAppServerClient

LOGIN_TTL = 600
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class _LocalRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, redirect_uri):
        self.listener_port = urllib.parse.urlsplit(redirect_uri).port

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # O Codex pode exigir a leitura da página local /success para concluir.
        # Só segue redirecionamentos dentro deste servidor local.
        target = urllib.parse.urlsplit(newurl)
        if target.scheme == "http" and target.hostname in LOOPBACK_HOSTS and target.port == self.listener_port:
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def oauth_parameters(auth_url):
    """Extrai a URL de autorização de um link do portal ChatGPT."""
    for _ in range(3):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_url).query)
        if "authorize_url" not in query:
            return query
        auth_url = query["authorize_url"][0]
    raise ValueError("O Codex retornou um link de login inválido.")


def extract_oauth_callback(text):
    """Extrai a URL de retorno mesmo quando acompanhada de texto."""
    text = text.strip()
    for candidate in re.findall(r'https?://[^\s<>"`]+', text):
        candidate = candidate.strip("'()[]")
        try:
            parsed = urllib.parse.urlsplit(candidate)
            if parsed.path == "/auth/callback" or (parsed.hostname in LOOPBACK_HOSTS and parsed.path == "/success"):
                return candidate
        except ValueError:
            continue
    if text.startswith("ac_") and not any(char.isspace() for char in text):
        return text
    return None


def is_oauth_callback(text):
    return extract_oauth_callback(text) is not None


class CodexLoginSession:
    def __init__(self):
        self.client = None
        self.login_id = None
        self.state = None
        self.redirect_uri = None
        self.auth_url = None
        self.deadline = 0
        self._directory = None
        self._timer = None
        self._completed = threading.Event()
        self._result = None
        self._close_lock = threading.RLock()

    def start(self):
        try:
            self._directory = tempfile.TemporaryDirectory(prefix="tg-codex-login-")
            self.client = CodexAppServerClient(
                codex_home=Path(self._directory.name),
                config_overrides=['cli_auth_credentials_store="file"'],
            )
            self.client.on_login_completed = self._on_completed
            result = self.client.send_request("account/login/start", {"type": "chatgpt"}, timeout=20)
            self.login_id = result["loginId"]
            self.auth_url = result["authUrl"]
            params = oauth_parameters(self.auth_url)
            self.state = params["state"][0]
            self.redirect_uri = params["redirect_uri"][0]
            redirect = urllib.parse.urlsplit(self.redirect_uri)
            if redirect.scheme != "http" or redirect.hostname not in LOOPBACK_HOSTS or redirect.path != "/auth/callback":
                raise ValueError("O Codex não retornou um endereço local de autorização válido.")
            self.deadline = time.monotonic() + LOGIN_TTL
            self._timer = threading.Timer(LOGIN_TTL, self.close)
            self._timer.daemon = True
            self._timer.start()
            return self.login_info()
        except Exception:
            self.close()
            raise

    def _on_completed(self, result):
        if self.login_id and result.get("loginId") != self.login_id:
            return
        self._result = result
        self._completed.set()

    @property
    def is_pending(self):
        client = self.client
        if not client or time.monotonic() >= self.deadline:
            return False
        return bool(client.process and client.process.poll() is None)

    def login_info(self):
        """Preserva a autorização pendente ao reabrir o menu de contas."""
        if not self.is_pending:
            return None
        url = self.auth_url
        if urllib.parse.urlsplit(url).hostname == "auth.openai.com":
            url = "https://chatgpt.com/codex/desktop-auth?" + urllib.parse.urlencode({
                "authorize_url": url, "codex_streamlined_login": "true",
            })
        return {"auth_url": url, "login_id": self.login_id,
                "expires_in": max(0, math.ceil(self.deadline - time.monotonic()))}

    def finish(self, callback_text=None):
        # A expiração não pode remover credenciais durante a troca.
        with self._close_lock:
            return self._finish(callback_text)

    def _finish(self, callback_text=None):
        if not self.is_pending:
            self.close()
            raise ValueError(f"Este login expirou ou foi encerrado. Gere um link novo com {command_ref('login')}.")
        if callback_text and not self._completed.is_set():
            text = callback_text.strip()
            if text.startswith("ac_"):
                query = {"code": [text], "state": [self.state]}
            else:
                parsed = urllib.parse.urlsplit(text)
                expected = urllib.parse.urlsplit(self.redirect_uri)
                if (parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS
                        or parsed.port != expected.port or parsed.path != expected.path):
                    raise ValueError("Cole a URL completa de retorno deste login, começando com http://localhost ou http://127.0.0.1.")
                query = urllib.parse.parse_qs(parsed.query)
            state = query.get("state", [""])[0]
            if not state or not hmac.compare_digest(state, self.state):
                raise ValueError(f"Essa autorização pertence a outro login. Abra o link mais recente de {command_ref('login')}.")
            if query.get("error"):
                self.close()
                raise ValueError(f"A autorização foi recusada. Use {command_ref('login')} para tentar novamente.")
            code = query.get("code", [None])[0]
            if not code:
                raise ValueError("A URL não contém o código de autorização. Copie a URL completa após autorizar.")
            # Usa apenas o endereço local fornecido pelo Codex.
            callback_url = self.redirect_uri + "?" + urllib.parse.urlencode({"code": code, "state": state})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LocalRedirect(self.redirect_uri))
            try:
                try:
                    with opener.open(callback_url, timeout=30):
                        pass
                except urllib.error.HTTPError as exc:
                    if exc.code not in (301, 302, 303, 307, 308):
                        raise RuntimeError(f"O Codex recusou o retorno de autorização. Gere um link novo com {command_ref('login')}.") from None
                if not self._completed.wait(timeout=30):
                    raise RuntimeError(f"O Codex não confirmou a autorização a tempo. Gere um link novo com {command_ref('login')}.")
            except Exception:
                self.close()
                raise
        elif not self._completed.is_set():
            raise ValueError("Ainda não recebi a autorização. Conclua no navegador e cole aqui a URL de retorno.")
        try:
            if not self._result or self._result.get("success") is not True:
                raise RuntimeError(f"O Codex não concluiu o login. Gere um link novo com {command_ref('login')}.")
            auth_path = Path(self._directory.name) / "auth.json"
            if not auth_path.is_file():
                raise RuntimeError(f"O Codex confirmou o login, mas não salvou as credenciais. Tente {command_ref('login')} novamente.")
            return json.loads(auth_path.read_text(encoding="utf-8"))
        finally:
            self.close()

    def close(self):
        """Encerra o servidor isolado e cancela o login."""
        with self._close_lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if self.client:
                self.client.stop()
                self.client = None
            if self._directory:
                self._directory.cleanup()
                self._directory = None
