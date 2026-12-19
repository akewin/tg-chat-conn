"""Gerencia contas do Codex CLI, login isolado e renovação de credenciais.
"""

import os
import json
import time
import base64
import logging
import urllib.request
import urllib.parse
import urllib.error
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from core.command_names import command_ref
from config import Config, ACCOUNTS_FILE

logger = logging.getLogger(__name__)


class AccountActivationError(RuntimeError):
    def __init__(self, message, *, previous_restored):
        super().__init__(message)
        self.previous_restored = previous_restored


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _protect(data: bytes, decrypt: bool = False) -> bytes:
    """Protege credenciais com DPAPI para o usuário atual do Windows."""
    if os.name != "nt":
        raise RuntimeError("O cofre de contas requer DPAPI do Windows")
    buffer = ctypes.create_string_buffer(data)
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = _DataBlob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    operation = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    if not operation(ctypes.byref(blob), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))


class AccountManager:
    def __init__(self):
        self.accounts_file = ACCOUNTS_FILE
        self.auth_file = Config.CODEX_AUTH_FILE
        self._login_session = None
        self._init_vault()

    def _init_vault(self) -> None:
        """Importa credenciais apenas do perfil exclusivo do bot."""
        if not self.accounts_file.is_file():
            self._save_vault({"active_account": None, "accounts": {}})
        
        # Verifica credenciais em auth.json ainda ausentes do cofre
        vault = self._load_vault()
        if self.auth_file.is_file():
            try:
                with open(self.auth_file, "r", encoding="utf-8") as f:
                    auth_data = json.load(f)
                acc_info = self._extract_account_info(auth_data)
                if acc_info and acc_info.get("email"):
                    email = acc_info["email"]
                    if email not in vault.get("accounts", {}):
                        vault["accounts"][email] = {
                            "email": email,
                            "name": acc_info.get("name", "Usuário Codex"),
                            "account_id": acc_info.get("account_id"),
                            "auth_data": auth_data,
                            "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "last_used": time.strftime("%Y-%m-%d %H:%M:%S")
                        }
                    vault["active_account"] = email
                    self._save_vault(vault)
            except Exception as e:
                logger.warning(f"Não foi possível importar auth.json: {e}")

    def _load_vault(self) -> Dict[str, Any]:
        if not self.accounts_file.is_file():
            return {"active_account": None, "accounts": {}}
        data = json.loads(self.accounts_file.read_text(encoding="utf-8"))
        if data.get("format") == "windows-dpapi-v1":
            return json.loads(_protect(base64.b64decode(data["ciphertext"]), decrypt=True))
        # Migra imediatamente o cofre existente em texto simples.
        self._save_vault(data)
        return data

    def _save_vault(self, data: Dict[str, Any]) -> None:
        self.accounts_file.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        envelope = {"format": "windows-dpapi-v1", "ciphertext": base64.b64encode(_protect(encoded)).decode("ascii")}
        tmp = self.accounts_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(envelope), encoding="utf-8")
        os.replace(tmp, self.accounts_file)

    @staticmethod
    def _decode_jwt(token: str) -> Dict[str, Any]:
        """Lê o conteúdo de um JWT sem validar a assinatura."""
        try:
            parts = token.split(".")
            if len(parts) >= 2:
                payload = parts[1] + "=" * (-len(parts[1]) % 4)
                return json.loads(base64.urlsafe_b64decode(payload.encode("utf-8")).decode("utf-8"))
        except Exception:
            pass
        return {}

    def _extract_account_info(self, auth_data: Dict[str, Any]) -> Dict[str, Any]:
        """Extrai dados da conta de auth.json."""
        tokens = auth_data.get("tokens", {}) or {}
        id_token = tokens.get("id_token")
        access_token = tokens.get("access_token")
        
        info = {}
        if id_token:
            payload = self._decode_jwt(id_token)
            info["email"] = payload.get("email")
            info["name"] = payload.get("name")
            info["sub"] = payload.get("sub")
            info["exp"] = payload.get("exp")
        
        if not info.get("email") and access_token:
            payload = self._decode_jwt(access_token)
            info["email"] = payload.get("email") or payload.get("sub")
            info["exp"] = payload.get("exp")
            
        info["account_id"] = tokens.get("account_id") or tokens.get("login_owner_id")
        info["auth_mode"] = auth_data.get("auth_mode", "chatgpt")
        info["last_refresh"] = auth_data.get("last_refresh")
        return info

    def get_active_account(self) -> Optional[Dict[str, Any]]:
        """Retorna os dados da conta ativa."""
        vault = self._load_vault()
        
        # Consulta primeiro auth.json no disco
        if self.auth_file.is_file():
            try:
                with open(self.auth_file, "r", encoding="utf-8") as f:
                    auth_data = json.load(f)
                info = self._extract_account_info(auth_data)
                email = info.get("email")
                if email and email in vault.get("accounts", {}):
                    acc = vault["accounts"][email]
                    acc["is_active"] = True
                    acc["info"] = info
                    return acc
                elif email:
                    return {
                        "email": email,
                        "name": info.get("name", "Usuário Codex"),
                        "account_id": info.get("account_id"),
                        "is_active": True,
                        "info": info
                    }
            except Exception as e:
                logger.error(f"Erro ao ler auth.json: {e}")
        
        active_key = vault.get("active_account")
        if active_key and active_key in vault.get("accounts", {}):
            acc = vault["accounts"][active_key]
            acc["is_active"] = True
            return acc
        return None

    def list_accounts(self) -> List[Dict[str, Any]]:
        """Lista as contas salvas no cofre."""
        vault = self._load_vault()
        active = self.get_active_account()
        active_email = active.get("email") if active else None
        
        results = []
        for email, acc in vault.get("accounts", {}).items():
            if not self._has_credentials(acc.get("auth_data", {})):
                continue
            acc_copy = dict(acc)
            acc_copy["is_active"] = (email == active_email)
            results.append(acc_copy)
        return results

    @staticmethod
    def _has_credentials(auth_data):
        tokens = auth_data.get("tokens") or {}
        return bool(isinstance(tokens, dict) and tokens.get("access_token") and tokens.get("refresh_token"))

    @property
    def has_pending_login(self) -> bool:
        return bool(self._login_session and self._login_session.is_pending)

    @property
    def pending_login_id(self):
        return self._login_session.login_id if self.has_pending_login else None

    def get_pending_login_info(self):
        return self._login_session.login_info() if self.has_pending_login else None

    def start_login_flow(self) -> Dict[str, Any]:
        """Inicia login no navegador sem alterar a conta ativa."""
        from core.login_session import CodexLoginSession
        self.cancel_pending_login()
        session = CodexLoginSession()
        self._login_session = session
        try:
            return session.start()
        except Exception:
            self.cancel_pending_login()
            raise

    def cancel_pending_login(self, login_id=None) -> bool:
        session = self._login_session
        if not session or (login_id is not None and session.login_id != login_id):
            return False
        self._login_session = None
        session.close()
        return True

    def process_callback(self, input_text=None) -> Dict[str, Any]:
        """Conclui o login isolado e salva a conta autorizada."""
        session = self._login_session
        if not session:
            raise ValueError(f"Nenhum login pendente. Gere um link novo com {command_ref('login')}.")
        try:
            auth_data = session.finish(input_text)
        finally:
            if not session.is_pending:
                self._login_session = None
        info = self._extract_account_info(auth_data)
        email = info.get("email")
        if not email or not self._has_credentials(auth_data):
            raise RuntimeError(f"O Codex não retornou uma conta ChatGPT com credenciais válidas. Tente {command_ref('login')} novamente.")
        vault = self._load_vault()
        previous = vault.setdefault("accounts", {}).get(email, {})
        vault["accounts"][email] = {
            "email": email,
            "name": info.get("name") or "Usuário Codex",
            "account_id": info.get("account_id"),
            "auth_data": auth_data,
            "added_at": previous.get("added_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_used": previous.get("last_used"),
        }
        self._save_vault(vault)
        return {"success": True, "email": email, "name": info.get("name"),
                "account_id": info.get("account_id")}

    def activate_account(self, email: str, client, *, fresh_login=False) -> Dict[str, Any]:
        """Troca e verifica a conta, restaurando o login anterior em caso de falha."""
        if client is None:
            raise RuntimeError("O Codex do bot está indisponível. Tente novamente em instantes.")
        previous_active = self._load_vault().get("active_account")
        previous_auth = self.auth_file.read_bytes() if self.auth_file.is_file() else None
        client.stop()
        try:
            result = self.switch_account(email, sync_target=not fresh_login)
            client.start()
            account = client.read_account().get("account") or {}
            if (account.get("email") or "").casefold() != email.casefold():
                raise RuntimeError("O Codex não confirmou a conta selecionada.")
            return result
        except Exception as error:
            client.stop()
            try:
                if previous_auth is None:
                    self.auth_file.unlink(missing_ok=True)
                else:
                    temporary = self.auth_file.with_suffix(".bridge.tmp")
                    try:
                        temporary.write_bytes(previous_auth)
                        os.replace(temporary, self.auth_file)
                    finally:
                        temporary.unlink(missing_ok=True)
                vault = self._load_vault()
                vault["active_account"] = previous_active
                self._save_vault(vault)
            except Exception:
                raise AccountActivationError(
                    f"A ativação falhou e não foi possível restaurar o login anterior. Use {command_ref('login')} para recuperar o acesso.",
                    previous_restored=False,
                ) from error
            try:
                client.start()
            except Exception:
                logger.warning("Não foi possível reiniciar o Codex após restaurar a conta anterior")
            raise AccountActivationError(str(error), previous_restored=True) from error

    def switch_account(self, email: str, *, sync_target=True) -> Dict[str, Any]:
        """Ativa uma conta salva."""
        vault = self._load_vault()
        accounts = vault.get("accounts", {})
        
        if email not in accounts:
            raise KeyError(f"A conta '{email}' não está salva.")

        # Preserva os tokens mais recentes de auth.json antes da troca,
        # pois o Codex pode renová-los durante a execução.
        if self.auth_file.is_file():
            try:
                current_auth = json.loads(self.auth_file.read_text(encoding="utf-8"))
                current_email = self._extract_account_info(current_auth).get("email")
                current_account = accounts.get(current_email)
                if current_account and self._has_credentials(current_auth) and (sync_target or current_email != email):
                    current_account["auth_data"] = current_auth
            except Exception as e:
                logger.warning(f"Não foi possível preservar as credenciais antes da troca: {e}")
            
        acc = accounts[email]
        auth_data = acc.get("auth_data", {})
        if not self._has_credentials(auth_data):
            raise ValueError("Conta sem credenciais válidas salvas. Faça login novamente.")
        
        # Renova o token se necessário
        refreshed_auth = self.refresh_token_if_needed(auth_data)
        if refreshed_auth:
            auth_data = refreshed_auth
            acc["auth_data"] = auth_data
            
        acc["last_used"] = time.strftime("%Y-%m-%d %H:%M:%S")
        # Salva credenciais antes de marcar a conta ativa no cofre.
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        temp_file = self.auth_file.with_suffix(".bridge.tmp")
        try:
            temp_file.write_text(json.dumps(auth_data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(temp_file, self.auth_file)
        finally:
            temp_file.unlink(missing_ok=True)
        vault["active_account"] = email
        self._save_vault(vault)
            
        info = self._extract_account_info(auth_data)
        return {
            "success": True,
            "email": email,
            "name": acc.get("name"),
            "account_id": acc.get("account_id"),
            "info": info
        }

    def remove_account(self, email: str) -> bool:
        """Remove uma conta do cofre."""
        vault = self._load_vault()
        if email in vault.get("accounts", {}):
            del vault["accounts"][email]
            if vault.get("active_account") == email:
                remaining = list(vault["accounts"].keys())
                vault["active_account"] = remaining[0] if remaining else None
            self._save_vault(vault)
            return True
        return False

    def refresh_token_if_needed(self, auth_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Renova o token de acesso próximo do vencimento."""
        tokens = auth_data.get("tokens", {}) or {}
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            return None
            
        access_token = tokens.get("access_token")
        should_refresh = False
        
        if access_token:
            payload = self._decode_jwt(access_token)
            exp = payload.get("exp")
            if exp and (exp - time.time()) < 300:  # Menos de 5 minutos restantes
                should_refresh = True
        else:
            should_refresh = True
            
        if not should_refresh:
            return None

        logger.info("Renovando token de acesso na OpenAI...")
        post_data = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "client_id": Config.OPENAI_OAUTH_CLIENT_ID,
            "refresh_token": refresh_token
        }).encode("utf-8")
        
        req = urllib.request.Request(
            "https://auth.openai.com/oauth/token",
            data=post_data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Telegram-Codex-Bridge/1.0"
            }
        )
        
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                tokens["access_token"] = result.get("access_token", tokens.get("access_token"))
                if "refresh_token" in result:
                    tokens["refresh_token"] = result["refresh_token"]
                if "id_token" in result:
                    tokens["id_token"] = result["id_token"]
                auth_data["tokens"] = tokens
                auth_data["last_refresh"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
                logger.info("Tokens OAuth renovados.")
                return auth_data
        except Exception as e:
            logger.error(f"Falha ao renovar token OAuth: {e}")
            return None
