"""Handlers de conversas, tarefas, transmissão, imagens, fila e orientações."""

import os
import json
import html
import re
import uuid
import time
import asyncio
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Set
from telegram import Update, Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.error import BadRequest
from core.command_names import command_ref
from config import Config, BASE_DIR
from core.project_manager import ProjectManager
from core.account_manager import AccountManager
from bot.keyboards import (
    main_menu_keyboard,
    running_task_keyboard,
    threads_keyboard,
    settings_keyboard,
    active_chats_keyboard,
    models_keyboard,
    queue_action_keyboard, conversation_keyboard, reasoning_keyboard, reasoning_label
)
from bot.handlers.auth_handlers import handle_oauth_callback_input
from bot.handlers.approval_handlers import pending_user_inputs

logger = logging.getLogger(__name__)

project_manager = ProjectManager()
account_manager = AccountManager()

# Estado da transmissão por conversa: thread_id -> dict
active_streams: Dict[str, Dict[str, Any]] = {}

# Fila por conversa: thread_id -> lista de dicionários
chat_queues: Dict[str, List[Dict[str, Any]]] = {}

# Mensagens de transmissão são imutáveis: os menus abrem em outra mensagem.
stream_messages = set()

# Ações pendentes durante uma tarefa: action_id -> dict
pending_actions: Dict[str, Dict[str, Any]] = {}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp"}

def _check_auth(user) -> bool:
    """Verifica a autorização do usuário do Telegram."""
    return Config.is_user_allowed(user.id, username=user.username)

async def safe_edit_text(query, text: str, reply_markup=None, parse_mode: str = "Markdown") -> None:
    """Edita o texto e ignora o erro de mensagem inalterada."""
    try:
        if (query.message.chat_id, query.message.message_id) in stream_messages:
            await query.message.reply_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
            return
        await query.edit_message_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except BadRequest as be:
        if "not modified" not in str(be).lower():
            logger.warning(f"Erro em safe_edit_text: {be}")
    except Exception as e:
        logger.warning(f"Erro geral em safe_edit_text: {e}")

async def safe_edit_markup(query, reply_markup) -> None:
    """Edita o teclado e ignora o erro de mensagem inalterada."""
    try:
        if (query.message.chat_id, query.message.message_id) in stream_messages:
            await query.message.reply_text(query.message.text or "Conversa", reply_markup=reply_markup)
            return
        await query.edit_message_reply_markup(reply_markup=reply_markup)
    except BadRequest as be:
        if "not modified" not in str(be).lower():
            logger.warning(f"Erro em safe_edit_markup: {be}")
    except Exception as e:
        logger.warning(f"Erro geral em safe_edit_markup: {e}")

def register_stream_callbacks(app_server_client) -> None:
    """Registra os eventos de transmissão, conclusão e início no cliente Codex."""
    def on_delta(thread_id: str, delta: str) -> None:
        if thread_id in active_streams:
            active_streams[thread_id]["text"] += delta
            active_streams[thread_id]["revision"] = active_streams[thread_id].get("revision", 0) + 1

    def on_cmd_delta(thread_id: str, delta: str) -> None:
        # A saída dos comandos fica oculta na conversa do Telegram.
        pass

    def on_item_started(thread_id, item):
        stream = active_streams.get(thread_id)
        if not stream:
            return
        kind = item.get("type")
        if kind == "collabAgentToolCall":
            stream["activity"] = "Coordenando agentes"
            agents = stream.setdefault("agents", {})
            for tid in item.get("receiverThreadIds", []):
                agents[tid] = item.get("status", "inProgress")
            for tid, value in item.get("agentsStates", {}).items():
                agents[tid] = value.get("status", "unknown")
        if kind == "agentMessage":
            stream["text"] = ""
            stream["activity"] = "Escrevendo resposta"
        elif kind == "reasoning":
            stream["reasoning"] = ""
            stream["activity"] = "Analisando"
        elif kind == "commandExecution":
            stream["activity"] = "Executando comando"
        elif kind == "fileChange":
            stream["activity"] = "Alterando arquivos"
        elif kind in ("mcpToolCall", "webSearch", "imageView", "imageGeneration"):
            stream["activity"] = "Usando ferramenta"

    def on_item_completed(thread_id, item):
        stream = active_streams.get(thread_id)
        if not stream:
            return
        if item.get("type") == "collabAgentToolCall":
            on_item_started(thread_id, item)
        if item.get("type") == "agentMessage":
            content = item.get("text") or stream.get("text", "")
            if content:
                stream["last_message"] = content
                if item.get("phase") == "final_answer":
                    stream["final_message"] = content
        elif item.get("type") == "reasoning":
            summary = item.get("summary") or []
            if summary:
                stream["reasoning"] = " ".join(str(part) for part in summary)

    def on_reasoning_delta(thread_id, delta):
        stream = active_streams.get(thread_id)
        if stream:
            stream["reasoning"] = (stream.get("reasoning", "") + delta)[-1000:]

    def on_turn_started(thread_id: str, params: Dict[str, Any]) -> None:
        turn = params.get("turn", {})
        turn_id = turn.get("id")
        if thread_id in active_streams and turn_id:
            active_streams[thread_id]["turn_id"] = turn_id

    def on_done(thread_id: str, data: Dict[str, Any]) -> None:
        if thread_id in active_streams:
            active_streams[thread_id]["result"] = data.get("turn", {})
            active_streams[thread_id]["is_complete"] = True

    app_server_client.on_item_started = on_item_started
    app_server_client.on_item_completed = on_item_completed
    app_server_client.on_reasoning_summary_delta = on_reasoning_delta
    app_server_client.on_agent_message_delta = on_delta
    app_server_client.on_command_output_delta = on_cmd_delta
    app_server_client.on_turn_started = on_turn_started
    app_server_client.on_turn_completed = on_done

def get_recent_sessions(limit: int = 50) -> List[Dict[str, Any]]:
    """Lê sessões recentes apenas do session_index.jsonl do perfil do bot."""
    idx_file = Config.CODEX_HOME / "session_index.jsonl"
    sessions = []
    if idx_file.is_file():
        try:
            with open(idx_file, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            sessions.append(json.loads(line))
                        except Exception:
                            pass
        except Exception as e:
            logger.warning(f"Erro ao ler session_index: {e}")
    sessions.reverse()
    return sessions[:limit]

def fetch_live_models(app_server_client) -> List[Dict[str, Any]]:
    """Consulta a conta ativa sem manter uma lista antiga no bot."""
    try:
        raw_models = app_server_client.list_models()
        if raw_models:
            return raw_models
    except Exception as e:
        logger.warning(f"Falha ao consultar modelos: {e}")

    return []

def _model_catalog_note(client):
    if getattr(client, "model_catalog_source", None) == "codex":
        return "\nℹ️ Catálogo do Codex: a consulta direta à conta está indisponível e pode haver modelos ausentes."
    return ""

def _current_options(state):
    chat = state.get("active_chats", {}).get(state.get("active_thread_id"), {})
    return (chat.get("model") or state.get("model", Config.DEFAULT_MODEL),
            chat.get("effort") or state.get("effort"))

def _reasoning_levels(models, model):
    info = next((m for m in models if isinstance(m, dict) and (m.get("id") == model or m.get("model") == model)), {})
    values = info.get("supportedReasoningEfforts") or []
    return [v.get("reasoningEffort") if isinstance(v, dict) else v for v in values if (v.get("reasoningEffort") if isinstance(v, dict) else v)]

async def _context_text(client, thread_id, page=0):
    state = Config.load_state()
    options = dict(state, active_thread_id=thread_id)
    model, effort = _current_options(options)
    try:
        result = await asyncio.to_thread(client.read_thread, thread_id, True)
        thread = result.get("thread", result)
        messages = []
        for turn in thread.get("turns", []):
            for item in turn.get("items", []):
                kind = item.get("type")
                if kind == "userMessage":
                    parts = [part.get("text", "") for part in item.get("content", []) if isinstance(part, dict) and part.get("type") == "text"]
                    text = " ".join(parts) or "[anexo]"
                    messages.append(("Você", text))
                elif kind == "agentMessage" and item.get("text"):
                    messages.append(("Codex", item["text"]))
        title = thread.get("name") or thread.get("preview") or thread_id[:8]
        pages = [""]
        for role, message in messages:
            for offset in range(0, len(message), 2400):
                entry = f"{role}: {message[offset:offset + 2400]}"
                if len(pages[-1]) + len(entry) > 3000:
                    pages.append("")
                pages[-1] += ("\n\n" if pages[-1] else "") + entry
        page = max(0, min(page, len(pages) - 1))
        lines = [f"💬 {str(title)[:150]}", f"📁 {thread.get('cwd') or state.get('active_project_dir', '')}", f"🤖 {model} · Raciocínio: {reasoning_label(effort)}", f"Histórico · página {page + 1} de {len(pages)} (recentes primeiro)", pages[-1 - page]]
        if not messages:
            lines.append("Nenhuma mensagem de texto disponível no histórico.")
        return "\n\n".join(lines)[:3900]
    except Exception as exc:
        logger.warning("Não foi possível ler o histórico: %s", exc)
        return f"💬 Conversa {thread_id[:8]}\n🤖 {model} · Raciocínio: {reasoning_label(effort)}\nNão foi possível carregar o histórico agora."

# ─── Funções de múltiplas conversas ───

def _get_active_chats(state: Dict) -> Dict[str, Dict]:
    return state.get("active_chats", {})

def _save_chat_info(state: Dict, thread_id: str, **info):
    chats = state.setdefault("active_chats", {})
    if thread_id not in chats:
        chats[thread_id] = {}
    chats[thread_id].update(info)
    Config.save_state(state)

def _conversation_status(thread_id, info):
    stream = active_streams.get(thread_id)
    if stream and not stream.get("is_complete"):
        unread = info.get("unread") or stream.get("revision", 0) > stream.get("read_revision", 0)
        return ("⏳🔴", "Em andamento · mensagens novas") if unread else ("⏳", "Em andamento")
    status = info.get("last_status")
    if status == "running":
        return "⚠️", "Estado desconhecido após reinício"
    if info.get("unread"):
        return "🔴", "Resultado não marcado como lido"
    if status == "failed":
        return "❌", "Falhou · lida"
    if status == "interrupted":
        return "🛑", "Interrompida · lida"
    if status == "completed":
        return "✅", "Concluída · lida"
    return "💬", "Sem resultado recente"


def _mark_chat_read(thread_id):
    stream = active_streams.get(thread_id)
    if stream:
        stream["read_revision"] = stream.get("revision", 0)
    state = Config.load_state()
    info = _get_active_chats(state).get(thread_id)
    if info and info.get("unread"):
        info["unread"] = False
        Config.save_state(state)


# ─── Detecção de imagens geradas ───

def _find_generated_images(project_dir: str, start_time: float, text_output: str) -> List[Path]:
    """Busca imagens criadas no turno ou citadas no texto."""
    found: List[Path] = []
    seen: Set[str] = set()

    # 1. Busca imagens Markdown e caminhos explícitos no texto
    md_img_pat = r'!\[.*?\]\((.*?)\)'
    for m in re.findall(md_img_pat, text_output):
        clean_path = m.strip().strip('"').strip("'")
        p = Path(clean_path)
        if not p.is_absolute():
            p = (Path(project_dir) / clean_path).resolve()
        if p.is_file() and str(p) not in seen:
            seen.add(str(p))
            found.append(p)

    # 2. Busca referências a caminhos de arquivos no texto
    path_pat = r'([A-Za-z0-9_.\-\\/]+\.(?:png|jpg|jpeg|webp|gif|svg))'
    for m in re.findall(path_pat, text_output, re.IGNORECASE):
        clean_path = m.strip().strip('`').strip('"').strip("'")
        p = Path(clean_path)
        if not p.is_absolute():
            p = (Path(project_dir) / clean_path).resolve()
        if p.is_file() and str(p) not in seen:
            seen.add(str(p))
            found.append(p)

    # 3. Verifica imagens criadas ou alteradas recentemente na pasta do projeto
    try:
        p_dir = Path(project_dir)
        if p_dir.is_dir():
            for f in p_dir.glob("*"):
                if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS:
                    try:
                        mtime = f.stat().st_mtime
                        if mtime >= (start_time - 2.0) and str(f) not in seen:
                            seen.add(str(f))
                            found.append(f)
                    except Exception:
                        pass
    except Exception as e:
        logger.debug(f"Erro ao buscar imagens no projeto: {e}")

    return found

async def _send_images_to_user(bot: Bot, chat_id: int, images: List[Path]) -> None:
    """Envia imagens à conversa no Telegram."""
    for img in images[:5]:  # limita a 5 imagens por turno
        try:
            if img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                with open(img, "rb") as photo_f:
                    await bot.send_photo(
                        chat_id=chat_id,
                        photo=photo_f,
                        caption=f"🖼️ Gerada: `{img.name}`",
                        parse_mode="Markdown"
                    )
            else:
                with open(img, "rb") as doc_f:
                    await bot.send_document(
                        chat_id=chat_id,
                        document=doc_f,
                        caption=f"📄 Arquivo: `{img.name}`",
                        parse_mode="Markdown"
                    )
        except Exception as e:
            logger.warning(f"Falha ao enviar imagem {img}: {e}")

# ─── Comandos ───

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Processa /start e exibe o menu."""
    user = update.effective_user
    if not _check_auth(user):
        text = "⛔ Acesso negado. Este bot é privado."
        if update.callback_query:
            await safe_edit_text(update.callback_query, text)
        else:
            await update.message.reply_text(text)
        return

    active_acc = account_manager.get_active_account()
    email = active_acc.get("email", "Sem login") if active_acc else "Sem login"
    active_proj = project_manager.get_active_project()

    state = Config.load_state()
    model = state.get("model", Config.DEFAULT_MODEL)
    active_thread = state.get("active_thread_id")
    active_chats = _get_active_chats(state)

    text = (
        f"🤖 **Codex no Telegram**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👋 Olá, **{user.first_name}**!\n\n"
        f"👤 **Conta**: `{email}`\n"
        f"📁 **Projeto**: `{active_proj.name}`\n"
        f"📂 **Pasta**: `{active_proj}`\n"
        f"🤖 **Modelo**: `{model}`\n"
    )
    if active_thread:
        chat_info = active_chats.get(active_thread, {})
        chat_name = chat_info.get("name", active_thread[:8])
        text += f"💬 **Conversa ativa**: `{chat_name}`\n"

    n_chats = len(active_chats)
    if n_chats > 0:
        text += f"📋 **Conversas abertas**: {n_chats}\n"

    # Exibe os itens da fila
    if active_thread and active_thread in chat_queues and chat_queues[active_thread]:
        text += f"📥 **Mensagens na fila**: {len(chat_queues[active_thread])}\n"

    text += (
        f"\n━━━━━━━━━━━━━━━━━━━━━━\n"
        "Envie textos, fotos e áudios para montar um rascunho.\n"
        "Toque em Enviar tudo para mandar o conjunto ao Codex.\n"
        "Conversas reúne histórico, atividade e novas respostas."
    )

    from bot.handlers.usage_handlers import brief_usage
    client = context.bot_data.get("app_server_client")
    text += "\n\n" + await brief_usage(client)

    if update.callback_query:
        await safe_edit_text(
            update.callback_query,
            text,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            text,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )

async def new_chat_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Cria uma conversa na pasta informada ou no projeto ativo."""
    user = update.effective_user
    if not _check_auth(user):
        return

    state = Config.load_state()
    model = state.get("model", Config.DEFAULT_MODEL)
    sandbox = state.get("sandbox", Config.DEFAULT_SANDBOX)
    approval = state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY)

    # Verifica se o primeiro argumento é um projeto conhecido
    active_proj = project_manager.get_active_project()
    initial_prompt = None

    if context and context.args:
        first_arg = context.args[0].lower()
        known = project_manager.list_known_projects()
        matched = None
        for kp in known:
            if kp["name"].lower() == first_arg or kp["name"].lower().replace("-", "") == first_arg.replace("-", ""):
                matched = kp
                break

        if matched:
            project_manager.set_active_project(matched["path"])
            active_proj = Path(matched["path"])
            initial_prompt = " ".join(context.args[1:]) if len(context.args) > 1 else None
        else:
            initial_prompt = " ".join(context.args)

    status_msg = None
    if update.callback_query:
        await update.callback_query.answer()
        status_msg = await update.callback_query.message.reply_text("⏳ Criando conversa no Codex…")
    else:
        status_msg = await update.message.reply_text("⏳ Criando conversa no Codex…")

    try:
        thread_id = app_server_client.start_thread(
            cwd=str(active_proj),
            model=model,
            sandbox=sandbox,
            approval_policy=approval
        )
        state["active_thread_id"] = thread_id
        chat_num = len(_get_active_chats(state)) + 1
        _save_chat_info(state, thread_id,
            project_dir=str(active_proj),
            project_name=active_proj.name,
            model=model,
            name=f"Conversa {chat_num} ({active_proj.name})",
            created_at=int(time.time())
        )

        if initial_prompt:
            await status_msg.edit_text(f"🚀 Nova conversa `{thread_id[:8]}` criada!\n📁 Projeto: `{active_proj.name}`\n\nPedido: _{initial_prompt}_", parse_mode="Markdown")
            await execute_turn(update, context, app_server_client, thread_id, prompt=initial_prompt)
        else:
            await status_msg.edit_text(
                f"💬 **Conversa criada!**\n\n"
                f"ID da conversa: `{thread_id}`\n"
                f"📁 Projeto: `{active_proj.name}`\n"
                f"🤖 Modelo: `{model}`\n\n"
                f"Envie seu pedido, fotos ou áudios.",
                parse_mode="Markdown"
            )
    except Exception as e:
        logger.error(f"Falha ao criar conversa: {e}")
        await status_msg.edit_text(f"❌ Falha ao criar conversa: {e}")

async def _activate_resumed_thread(client, thread_id):
    """Seleciona a sessão somente após o servidor carregá-la."""
    if thread_id in getattr(client, "loaded_threads", set()) or thread_id in active_streams:
        result = await asyncio.to_thread(client.read_thread, thread_id, False)
    else:
        result = await asyncio.to_thread(client.resume_thread, thread_id)
    thread = result.get("thread", {})
    state = Config.load_state()
    cwd = result.get("cwd") or thread.get("cwd") or state.get("active_project_dir", "")
    state["active_thread_id"] = thread_id
    if cwd:
        state["active_project_dir"] = cwd
    _save_chat_info(state, thread_id, project_dir=cwd, project_name=Path(cwd).name,
                    model=_get_active_chats(state).get(thread_id, {}).get("model") or result.get("model") or thread.get("model") or state.get("model"),
                    name=thread.get("name") or _get_active_chats(state).get(thread_id, {}).get("name") or thread.get("preview") or f"Conversa {thread_id[:8]}")
    return result


def _resume_error(error, thread_id):
    if "active writer" in str(error).lower():
        return ("⚠️ Esta conversa está aberta em outro cliente do Codex. "
                "O histórico pode ser continuado em uma cópia independente.",
                InlineKeyboardMarkup([[InlineKeyboardButton("🔀 Continuar em cópia", callback_data=f"thread:fork:{thread_id}")],
                                      [InlineKeyboardButton("📋 Conversas", callback_data="menu:resume_chat")]]))
    return (f"❌ Não foi possível abrir a conversa: {error}", main_menu_keyboard())


async def resume_chat_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Exibe as sessões ou retoma a sessão informada."""
    user = update.effective_user
    if not _check_auth(user):
        return

    if context and context.args:
        t_id = context.args[0].strip()
        try:
            await _activate_resumed_thread(app_server_client, t_id)
            await update.message.reply_text(await _context_text(app_server_client, t_id), reply_markup=conversation_keyboard())
        except Exception as e:
            text, keyboard = _resume_error(e, t_id)
            await update.message.reply_text(text, reply_markup=keyboard)
        return

    await list_active_chats_command(update, context, app_server_client)

async def _chat_titles(chats, client):
    """Lê os títulos atuais do Codex sem substituí-los por números gerados."""
    sessions = await asyncio.to_thread(get_recent_sessions, 100000)
    titles = {}
    for session in sessions:
        thread_id = session.get("id") or session.get("sessionId")
        name = session.get("thread_name") or session.get("name")
        if thread_id in chats and isinstance(name, str) and name.strip() and thread_id not in titles:
            titles[thread_id] = name.strip()
    semaphore = asyncio.Semaphore(5)
    async def read_missing(thread_id):
        try:
            async with semaphore:
                result = await asyncio.to_thread(client.read_thread, thread_id, False)
            thread = result.get("thread", result)
            title = thread.get("name") or thread.get("preview")
            if isinstance(title, str) and title.strip():
                titles[thread_id] = title.strip().replace("\n", " ")
        except Exception:
            logger.debug("Não foi possível carregar o título da conversa %s", thread_id, exc_info=True)
    if client:
        await asyncio.gather(*(read_missing(tid) for tid in chats if tid not in titles))
    return titles


async def model_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Escolhe o modelo da conversa sem interromper a tarefa."""
    if not _check_auth(update.effective_user):
        return
    state = Config.load_state()
    thread_id = state.get("active_thread_id")
    if not thread_id:
        await update.message.reply_text("Abra ou crie uma conversa antes de escolher o modelo.")
        return
    models = await asyncio.to_thread(fetch_live_models, app_server_client)
    if not models:
        await update.message.reply_text("Não foi possível consultar os modelos agora. Tente novamente.")
        return
    model, effort = _current_options(state)
    await update.message.reply_text(
        f"🤖 Modelo desta conversa: {model}\n🧠 Raciocínio: {reasoning_label(effort)}{_model_catalog_note(app_server_client)}\n\nEscolha o modelo. A mudança vale para a próxima resposta, sem interromper a tarefa atual.",
        reply_markup=models_keyboard(models, model, thread_id))


async def list_active_chats_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client=None) -> None:
    """Exibe as conversas acompanhadas e seus projetos."""
    user = update.effective_user
    if not _check_auth(user):
        return

    await show_chats(update, context, app_server_client)


def _activity_time(info):
    from datetime import datetime
    values = []
    for key in ("updatedAt", "updated_at", "last_activity", "completed_at", "created_at"):
        value = info.get(key)
        try:
            number = float(value)
            values.append(number / 1000 if number > 10**12 else number)
        except (TypeError, ValueError):
            try:
                values.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
            except ValueError:
                pass
    return max(values, default=0)


async def show_chats(update, context, client, page=0):
    # Une histórico do servidor, índice de sessões e atividade local pelo ID da conversa.
    sessions = await asyncio.to_thread(get_recent_sessions, 100000)
    merged = {}
    for item in sessions:
        tid = item.get("id") or item.get("sessionId")
        if tid and tid not in merged:
            merged[tid] = dict(item)
    try:
        for item in await asyncio.to_thread(client.list_threads, 1000):
            tid = item.get("id")
            if tid:
                merged[tid] = dict(merged.get(tid, {}), **item)
    except Exception:
        logger.warning("Servidor de histórico indisponível; usando histórico salvo", exc_info=True)
    state = Config.load_state()
    for tid, local in _get_active_chats(state).items():
        remote = merged.get(tid, {})
        merged[tid] = dict(remote, **local)
        merged[tid]["name"] = remote.get("name") or remote.get("thread_name") or local.get("name")
    ordered = []
    for tid, info in merged.items():
        title = info.get("name") or info.get("thread_name") or info.get("preview") or f"Conversa {tid[:8]}"
        icon, label = _conversation_status(tid, info)
        server_status = info.get("status") or {}
        if isinstance(server_status, dict) and server_status.get("type") == "active" and tid not in active_streams:
            icon = "⏳"
        count = len(chat_queues.get(tid, []))
        ordered.append(dict(info, id=tid, name=title, display_status=icon,
                            queue_count=count, recent=_activity_time(info)))
    ordered.sort(key=lambda item: item["recent"], reverse=True)
    context.user_data["chat_list"] = ordered
    from bot.keyboards import unified_chats_keyboard
    selected = _get_active_chats(state).get(state.get("active_thread_id"), {}).get("name", "Nenhuma")
    text = (f"💬 Conversas · recentes primeiro\n\nSelecionada: {selected}\n"
            "● Selecionada · ⏳ Trabalhando · 🔴 Nova resposta · ✅ Concluída\n"
            "Toque para abrir o histórico. Outras conversas continuam trabalhando.")
    kb = unified_chats_keyboard(ordered, state.get("active_thread_id"), page)
    if update.callback_query:
        await safe_edit_text(update.callback_query, text, reply_markup=kb, parse_mode=None)
    else:
        await update.message.reply_text(text, reply_markup=kb)

async def stop_task_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Interrompe o turno ativo."""
    user = update.effective_user
    if not _check_auth(user):
        return

    state = Config.load_state()
    active_thread = state.get("active_thread_id")
    if update.callback_query and update.callback_query.data.startswith("task:stop:"):
        prefix = update.callback_query.data.split(":", 2)[2]
        active_thread = next((tid for tid in active_streams if tid.startswith(prefix)), None)
    if not active_thread or active_thread not in active_streams or active_streams[active_thread].get("is_complete"):
        msg = "Nenhuma tarefa em andamento nesta conversa."
        if update.callback_query:
            await update.callback_query.answer(msg)
        else:
            await update.message.reply_text(msg)
        return

    try:
        app_server_client.interrupt_turn(active_thread, active_streams[active_thread].get("turn_id"))
        text = f"🛑 Interrupção solicitada na conversa `{active_thread[:8]}`."
        if update.callback_query:
            await update.callback_query.answer("Interrupção solicitada.")
            await update.callback_query.message.reply_text(text, parse_mode="Markdown")
        else:
            await update.message.reply_text(text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Falha ao interromper turno: {e}")
        if update.callback_query:
            await update.callback_query.answer(f"Erro: {e}")
        else:
            await update.message.reply_text(f"❌ Falha ao parar tarefa: {e}")

async def queue_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Adiciona mensagem à fila da conversa: /queue <mensagem>."""
    user = update.effective_user
    if not _check_auth(user):
        return

    if not context.args:
        await update.message.reply_text(f"Uso: {command_ref('queue')} `<pedido>`\nSerá executado após a tarefa atual.", parse_mode="Markdown")
        return

    prompt = " ".join(context.args)
    state = Config.load_state()
    thread_id = state.get("active_thread_id")
    if not thread_id:
        await update.message.reply_text(f"Nenhuma conversa ativa. Use {command_ref('new')}.")
        return

    if thread_id not in active_streams:
        await update.message.reply_text("Nenhuma tarefa em andamento. Envie sua mensagem normalmente.")
        return

    chat_queues.setdefault(thread_id, []).append({
        "prompt": prompt,
        "image_path": None,
        "chat_id": update.effective_chat.id,
        "user_id": user.id
    })
    q_len = len(chat_queues[thread_id])
    await update.message.reply_text(f"📥 **Na fila!** (posição {q_len})\n\n_{prompt}_", parse_mode="Markdown")

async def steer_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Orienta a tarefa do Codex: /steer <mensagem>."""
    user = update.effective_user
    if not _check_auth(user):
        return

    if not context.args:
        await update.message.reply_text(f"Uso: {command_ref('steer')} `<instrução>`\nOrienta a tarefa em andamento.", parse_mode="Markdown")
        return

    instruction = " ".join(context.args)
    state = Config.load_state()
    thread_id = state.get("active_thread_id")
    if not thread_id or thread_id not in active_streams or active_streams[thread_id].get("is_complete"):
        await update.message.reply_text("Nenhuma tarefa em andamento. Envie uma mensagem normalmente.")
        return

    turn_id = active_streams[thread_id].get("turn_id")
    try:
        app_server_client.steer_turn(thread_id, instruction, turn_id=turn_id)
        await update.message.reply_text(f"⚡ **Instrução enviada!**\n\n_{instruction}_", parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Falha ao orientar tarefa: {e}")
        await update.message.reply_text(f"❌ Falha ao orientar tarefa: {e}")

def _progress_text(stream):
    activity = stream.get("activity") or "Analisando"
    reasoning = " ".join(stream.get("reasoning", "").split())
    last = " ".join((stream.get("text") or stream.get("last_message") or "").split())
    title = stream.get("chat_title")
    lines = [f"⏳ {title} — {activity}…" if title else f"⏳ {activity}…"]
    if reasoning:
        lines.append(f"🧠 {reasoning[-350:]}")
    if last:
        lines.append(f"💬 {last[-650:]}")
    return "\n\n".join(lines)


def _format_telegram_html(text):
    """Converte Markdown para o Telegram com alternativa em texto simples."""
    escaped = html.escape(text)
    blocks = []
    def code_block(match):
        blocks.append("<pre>" + match.group(1) + "</pre>")
        return f"\x00{len(blocks) - 1}\x00"
    escaped = re.sub(r"```[^\n`]*\n?([\s\S]*?)```", code_block, escaped)
    escaped = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?m)^#{1,3} (.+)$", r"<b>\1</b>", escaped)
    for index, block in enumerate(blocks):
        escaped = escaped.replace(f"\x00{index}\x00", block)
    return escaped


# ─── Execução de turnos e processamento da fila ───

async def execute_turn(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    app_server_client,
    thread_id: str,
    prompt: Optional[str] = None,
    image_path: Optional[str] = None,
    inputs=None
) -> None:
    """Executa um turno com transmissão, detecção de imagens e fila."""
    if thread_id in active_streams:
        chat_queues.setdefault(thread_id, []).append({"prompt": prompt, "image_path": image_path, "inputs": inputs})
        return
    chat_id = update.effective_chat.id
    bot: Bot = context.bot
    from bot.handlers.auth_handlers import account_change_in_progress
    if account_change_in_progress:
        from bot.handlers.composer import restore_inputs
        restore_inputs(thread_id, update.effective_user.id, inputs, prompt, image_path)
        await bot.send_message(chat_id=chat_id, text=f"⏳ Ativando uma conta. Seu envio continua em {command_ref('draft')}; tente novamente em instantes.")
        return
    start_time = time.time()

    state = Config.load_state()
    chat_info = _get_active_chats(state).get(thread_id, {})
    proj_dir = chat_info.get("project_dir") or str(project_manager.get_active_project())
    model = chat_info.get("model") or state.get("model", Config.DEFAULT_MODEL)
    effort = chat_info.get("effort") or state.get("effort")

    stream_state = {
        "text": "",
        "last_message": "",
        "final_message": "",
        "reasoning": "",
        "activity": "Analisando",
        "chat_title": chat_info.get("name") or thread_id[:8],
        "turn_id": None,
        "last_edit": time.time(),
        "is_complete": False,
        "message_id": None,
        "chat_id": chat_id,
        "project_dir": proj_dir,
        "start_time": start_time
    }
    active_streams[thread_id] = stream_state
    state_for_status = Config.load_state()
    _save_chat_info(state_for_status, thread_id, last_status="running", last_activity=time.time())

    # Retoma conversas após reiniciar o bot, incluindo anexos.
    if thread_id not in app_server_client.loaded_threads:
        try:
            await asyncio.to_thread(app_server_client.resume_thread, thread_id)
        except Exception as e:
            active_streams.pop(thread_id, None)
            from bot.handlers.composer import restore_inputs
            restore_inputs(thread_id, update.effective_user.id, inputs, prompt, image_path)
            state_for_status = Config.load_state()
            _save_chat_info(state_for_status, thread_id, last_status="failed", unread=True)
            error_text, keyboard = _resume_error(e, thread_id)
            await bot.send_message(chat_id=chat_id, text=error_text + "\nReenvie a mensagem após selecionar a conversa.", reply_markup=keyboard)
            return

    # Envia o status inicial
    try:
        status_msg = await bot.send_message(
            chat_id=chat_id,
            text=f"⏳ {chat_info.get('name') or thread_id[:8]} — iniciando…",
            reply_markup=running_task_keyboard(thread_id),
            parse_mode=None
        )
    except Exception:
        active_streams.pop(thread_id, None)
        from bot.handlers.composer import restore_inputs
        restore_inputs(thread_id, update.effective_user.id, inputs, prompt, image_path)
        raise
    stream_state["message_id"] = status_msg.message_id
    stream_messages.add((chat_id, status_msg.message_id))

    # Tarefa de atualização periódica
    async def periodic_updater():
        while not stream_state["is_complete"]:
            await asyncio.sleep(1.5)
            now = time.time()
            if now - stream_state["last_edit"] >= 2.5:
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=stream_state["message_id"],
                        text=_progress_text(stream_state),
                        reply_markup=running_task_keyboard(thread_id)
                    )
                    stream_state["last_edit"] = now
                except BadRequest:
                    stream_state["last_edit"] = now
                except Exception as e:
                    logger.debug(f"Erro de atualização: {e}")

    updater_task = asyncio.create_task(periodic_updater())

    try:
        await asyncio.to_thread(app_server_client.start_turn,
            thread_id=thread_id,
            text_input=prompt,
            image_path=image_path,
            cwd=proj_dir,
            model=model,
            sandbox=state.get("sandbox", Config.DEFAULT_SANDBOX),
            approval_policy=state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY),
            effort=effort, inputs=inputs, multi_agent=chat_info.get("multi_agent", True)
        )

        while not stream_state["is_complete"]:
            await asyncio.sleep(0.5)

    except Exception as e:
        logger.error(f"Erro ao iniciar turno: {e}")
        stream_state["result"] = {"status": "failed", "error": str(e)}
        stream_state["text"] += f"\n\n❌ Erro: {e}\nO envio foi preservado em {command_ref('draft')} para tentar novamente."
    finally:
        stream_state["is_complete"] = True
        updater_task.cancel()
        try:
            await updater_task
        except asyncio.CancelledError:
            pass
        result = stream_state.get("result", {})
        status = result.get("status")
        if status == "failed":
            from bot.handlers.composer import restore_inputs
            restore_inputs(thread_id, update.effective_user.id, inputs, prompt, image_path)
        final_text = (stream_state.get("final_message") or stream_state.get("last_message") or stream_state["text"]).strip()
        if status in ("failed", "interrupted"):
            status_label = "falhou" if status == "failed" else "interrompida"
            final_text += f"\n\n⚠️ Tarefa {status_label}: {result.get('error') or ''}"
        final_text = final_text.strip() or "✅ Tarefa concluída."
        state_for_status = Config.load_state()
        _save_chat_info(state_for_status, thread_id, last_status=status or "completed", unread=True, completed_at=int(time.time()), last_activity=time.time(), last_agents=stream_state.get("agents", {}))
        title_map = await _chat_titles({thread_id: chat_info}, None)
        title = title_map.get(thread_id) or chat_info.get("name") or f"Conversa {thread_id[:8]}"
        final_text = f"💬 {title}\n\n{final_text}"

        # Exibe a resposta completa separadamente do progresso temporário.
        from bot.handlers.usage_handlers import brief_usage
        usage_footer = await brief_usage(app_server_client)
        chunks = [final_text[i:i+3300] + "\n\n" + usage_footer for i in range(0, len(final_text), 3300)]
        for index, chunk in enumerate(chunks):
            try:
                if index == 0:
                    await bot.edit_message_text(chat_id=chat_id, message_id=stream_state["message_id"],
                        text=_format_telegram_html(chunk), parse_mode="HTML", reply_markup=conversation_keyboard(thread_id, unread=True))
                else:
                    await bot.send_message(chat_id=chat_id, text=_format_telegram_html(chunk), parse_mode="HTML")
            except Exception:
                if index == 0:
                    try:
                        await bot.edit_message_text(chat_id=chat_id, message_id=stream_state["message_id"], text=chunk, reply_markup=conversation_keyboard(thread_id, unread=True))
                        continue
                    except Exception:
                        pass
                await bot.send_message(chat_id=chat_id, text=chunk)

        # ─── Detecção e envio automático de imagens ───
        try:
            generated_images = _find_generated_images(proj_dir, start_time, final_text)
            if generated_images:
                await _send_images_to_user(bot, chat_id, generated_images)
        except Exception as e:
            logger.warning(f"Erro ao enviar imagens geradas: {e}")

        active_streams.pop(thread_id, None)

        # ─── Verifica mensagens na fila ───
        if thread_id in chat_queues and chat_queues[thread_id]:
            next_item = chat_queues[thread_id].pop(0)
            next_prompt = next_item.get("prompt")
            next_img = next_item.get("image_path")
            remaining = len(chat_queues[thread_id])

            await bot.send_message(
                chat_id=chat_id,
                text=f"▶️ **Próxima mensagem da fila** ({remaining} restantes):\n_{next_prompt or 'Imagem'}_",
                parse_mode="Markdown"
            )
            # Executa o próximo turno da fila
            await execute_turn(
                update,
                context,
                app_server_client,
                thread_id,
                prompt=next_prompt,
                image_path=next_img, inputs=next_item.get("inputs")
            )

# ─── Handlers de mensagens recebidas (texto e imagem) ───

async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Encaminha mensagens para envio imediato ou fila."""
    user = update.effective_user
    if not _check_auth(user):
        return

    text = update.message.text.strip()

    # 1. Verifica o retorno de autorização OAuth
    if await handle_oauth_callback_input(update, context, text):
        return

    # 2. Verifica respostas às perguntas de ToolRequestUserInput
    if user.id in pending_user_inputs:
        req_id = pending_user_inputs.pop(user.id)
        try:
            app_server_client.respond_user_input(req_id, [text])
            await update.message.reply_text(f"✅ Resposta enviada: _{text}_", parse_mode="Markdown")
            return
        except Exception as e:
            logger.error(f"Falha ao enviar resposta: {e}")

    from bot.handlers.composer import stage_message
    await stage_message(update, context, app_server_client, text=text)


async def handle_photo_message(update, context, app_server_client):
    if not _check_auth(update.effective_user):
        return
    from bot.handlers.composer import stage_message
    await stage_message(update, context, app_server_client, media=update.message.photo[-1], kind="localImage", suffix=".jpg")


async def handle_audio_message(update, context, app_server_client):
    if not _check_auth(update.effective_user):
        return
    from bot.handlers.composer import stage_message
    audio = update.message.voice or update.message.audio
    filename = getattr(audio, "file_name", None) or "voice.ogg"
    await stage_message(update, context, app_server_client, media=audio, kind="localAudio", suffix=Path(filename).suffix or ".ogg")


async def handle_document_message(update, context, app_server_client):
    if not _check_auth(update.effective_user):
        return
    from bot.handlers.composer import stage_message
    doc = update.message.document
    suffix = Path(doc.file_name or "document").suffix.lower()
    kind = "localImage" if suffix in IMAGE_EXTENSIONS else "localAudio" if (doc.mime_type or "").startswith("audio/") or suffix in {".ogg", ".mp3", ".wav", ".m4a", ".flac", ".opus"} else "document"
    await stage_message(update, context, app_server_client, media=doc, kind=kind, suffix=suffix)

# ─── Handlers de callbacks ───

async def chat_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Processa callbacks de menu, conversas, fila, orientações e configurações."""
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not _check_auth(user):
        await safe_edit_text(query, "⛔ Acesso negado.")
        return

    data = query.data

    if data.startswith("compose:"):
        from bot.handlers.composer import draft_text, draft_keyboard
        tid = data.split(":", 1)[1]
        state = Config.load_state()
        draft = next(((key, value) for key, value in state.get("drafts", {}).items()
                      if value["thread_id"] == tid and value["user_id"] == user.id), None)
        if draft:
            await safe_edit_text(query, draft_text(draft[1], state), reply_markup=draft_keyboard(draft[0]), parse_mode=None)
        else:
            await safe_edit_text(query, "📝 Abra esta conversa e envie textos, fotos ou áudios para montar um rascunho.", reply_markup=conversation_keyboard(tid), parse_mode=None)
        return

    if data == "menu:main":
        await start_command(update, context)
        return

    if data == "menu:new_chat":
        await new_chat_command(update, context, app_server_client)
        return

    if data == "menu:resume_chat":
        await resume_chat_command(update, context, app_server_client)
        return

    if data == "menu:active_chats":
        await list_active_chats_command(update, context, app_server_client)
        return

    if data == "menu:projects":
        from bot.handlers.project_handlers import projects_command
        await projects_command(update, context)
        return

    if data == "menu:accounts":
        from bot.handlers.auth_handlers import accounts_command
        await accounts_command(update, context)
        return

    if data == "menu:usage":
        from bot.handlers.usage_handlers import usage_command
        await usage_command(update, context, app_server_client)
        return

    if data.startswith("task:stop:"):
        await stop_task_command(update, context, app_server_client)
        return

    # ─── Ações da fila ───
    if data.startswith("qact:"):
        parts = data.split(":")
        action = parts[1]
        aid = parts[2]
        pending = pending_actions.pop(aid, None)

        if not pending:
            await safe_edit_text(query, "⚠️ Ação expirada ou já processada.")
            return

        t_id = pending["thread_id"]
        prompt = pending.get("prompt")
        img_p = pending.get("image_path")

        if action == "steer":
            # Envia agora (orienta o turno ativo)
            turn_id = active_streams.get(t_id, {}).get("turn_id")
            try:
                if not turn_id:
                    raise ValueError("A tarefa ainda não pode receber instruções")
                await asyncio.to_thread(app_server_client.steer_turn, t_id, prompt or "", turn_id=turn_id, inputs=pending.get("inputs") or ([{"type": "localImage", "path": img_p}] if img_p else []))
                await safe_edit_text(
                    query,
                    f"⚡ **Instrução enviada ao Codex:**\n_{prompt}_",
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Erro ao orientar tarefa: {e}")
                # Alternativa: adiciona à fila
                chat_queues.setdefault(t_id, []).append(pending)
                await safe_edit_text(query, f"⚠️ Não foi possível orientar agora. Mensagem adicionada à **fila**.\n_{prompt}_", parse_mode="Markdown")

        elif action == "queue":
            if t_id not in active_streams:
                await safe_edit_text(query, "▶️ Iniciando seu pedido.")
                await execute_turn(update, context, app_server_client, t_id, prompt=prompt, image_path=img_p, inputs=pending.get("inputs"))
                return
            chat_queues.setdefault(t_id, []).append(pending)
            q_num = len(chat_queues[t_id])
            await safe_edit_text(
                query,
                f"📥 **Na fila!** (posição {q_num})\nSerá executada após a tarefa atual.\n\n_{prompt}_",
                parse_mode="Markdown"
            )

        elif action == "interrupt":
            if t_id not in active_streams:
                await execute_turn(update, context, app_server_client, t_id, prompt=prompt, image_path=img_p, inputs=pending.get("inputs"))
                return
            try:
                chat_queues.setdefault(t_id, []).insert(0, pending)
                app_server_client.interrupt_turn(t_id, active_streams.get(t_id, {}).get("turn_id"))
                await safe_edit_text(query, "🛑 Interrupção solicitada. Sua mensagem será a próxima.")
            except Exception as e:
                chat_queues.get(t_id, []).remove(pending)
                await safe_edit_text(query, f"❌ Falha ao interromper: {e}")

        elif action == "discard":
            await safe_edit_text(query, "❌ Mensagem descartada.")
        return

    if data == "thread:context":
        state = Config.load_state()
        tid = state.get("active_thread_id")
        text = await _context_text(app_server_client, tid) if tid else f"Nenhuma conversa ativa. Use {command_ref('new')} para começar."
        await safe_edit_text(query, text, reply_markup=conversation_keyboard(), parse_mode=None)
        return

    # ─── Retoma conversa ───
    if data.startswith("thread:resume:"):
        await open_conversation(update, context, app_server_client, data.split(":")[-1])
        return

    if data.startswith("thread:fork:"):
        original_id = data.split(":")[-1]
        try:
            result = await asyncio.to_thread(app_server_client.fork_thread, original_id)
            thread = result["thread"]
            t_id = thread["id"]
            state = Config.load_state()
            cwd = result.get("cwd") or thread.get("cwd") or state.get("active_project_dir", "")
            state["active_thread_id"] = t_id
            state["active_project_dir"] = cwd
            _save_chat_info(state, t_id, project_dir=cwd, project_name=Path(cwd).name,
                            model=result.get("model") or state.get("model"),
                            name=thread.get("name") or f"Cópia {original_id[:8]}")
            await safe_edit_text(query, f"✅ Cópia criada com o histórico.\nConversa: {t_id}\nProjeto: {cwd}", reply_markup=main_menu_keyboard(), parse_mode=None)
        except Exception as e:
            await safe_edit_text(query, f"❌ Não foi possível criar a cópia: {e}", reply_markup=main_menu_keyboard(), parse_mode=None)
        return

    if data.startswith(("mchat:switch:", "mchat:read:")):
        prefix = data.split(":", 2)[-1]
        state = Config.load_state()
        tid = next((tid for tid in _get_active_chats(state) if tid.startswith(prefix)), prefix)
        await open_conversation(update, context, app_server_client, tid)
        return

    if data.startswith("threads:page:"):
        await show_chats(update, context, app_server_client, int(data.split(":")[-1]))
        return

    if data.startswith("history:"):
        _, tid, page = data.split(":")
        text = await _context_text(app_server_client, tid, max(0, int(page)))
        await safe_edit_text(query, text, reply_markup=_history_keyboard(tid, text), parse_mode=None)
        return

    if data.startswith("agents:"):
        tid = data.split(":", 1)[1]
        state = Config.load_state()
        info = _get_active_chats(state).get(tid, {})
        agents = active_streams.get(tid, {}).get("agents", info.get("last_agents", {}))
        status_labels = {"completed": "concluído", "inProgress": "em andamento", "running": "em andamento", "failed": "falhou", "errored": "falhou", "pendingInit": "iniciando", "shutdown": "encerrado", "notFound": "não encontrado", "unknown": "desconhecido"}
        rows = [f"{agent_id[:8]} · {status_labels.get(status, status)}" for agent_id, status in agents.items()]
        text = "🤝 Agentes desta conversa\n\n" + ("\n".join(rows) or "Nenhum subagente acionado neste turno.")
        enabled = info.get("multi_agent", True)
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Multiagente ligado" if enabled else "⚪ Multiagente desligado", callback_data=f"agentmode:{tid}")],
                                  [InlineKeyboardButton("🔄 Atualizar", callback_data=data), InlineKeyboardButton("💬 Conversa", callback_data=f"thread:resume:{tid}")]])
        await safe_edit_text(query, text[:3900], reply_markup=kb, parse_mode=None)
        return

    if data.startswith("agentmode:"):
        tid = data.split(":", 1)[1]
        state = Config.load_state()
        info = _get_active_chats(state).get(tid, {})
        enabled = not info.get("multi_agent", True)
        _save_chat_info(state, tid, multi_agent=enabled)
        await safe_edit_text(query, "🤝 Multiagente " + ("ativado" if enabled else "desativado") + " para os próximos turnos.", reply_markup=conversation_keyboard(tid), parse_mode=None)
        return

    # ─── Configurações ───
    # Botões antigos de política podem permanecer nas mensagens. Agora abrem as configurações
    # sem ampliar as permissões.
    if data in ("menu:settings", "set:toggle_sandbox", "set:toggle_approval"):
        state = Config.load_state()
        Config.save_state(state)
        kb = settings_keyboard(state.get("model", Config.DEFAULT_MODEL))
        await safe_edit_text(
            query,
            "⚙️ **Configurações do bot**\n━━━━━━━━━━━━━━━━━━━━━━\n🔒 Escrita limitada ao projeto, com aprovação sob demanda.\nEscolha o modelo abaixo:",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data == "set:pick_model":
        models = await asyncio.to_thread(fetch_live_models, app_server_client)
        if not models:
            await safe_edit_text(query, "Não foi possível consultar os modelos agora. Tente novamente.", parse_mode=None)
            return
        state = Config.load_state()
        current_model, effort = _current_options(state)
        kb = models_keyboard(models, current_model)
        await safe_edit_text(
            query,
            f"🤖 Modelo atual: {current_model}\n🧠 Raciocínio: {reasoning_label(effort)}{_model_catalog_note(app_server_client)}\nEscolha um modelo. Ele será usado no próximo turno, sem interromper o atual:",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data.startswith("mset:model:"):
        parts = data.split(":", 3)
        state = Config.load_state()
        if len(parts) == 4:
            selected_thread, new_model = parts[2], parts[3]
            if not (state.get("active_thread_id") or "").startswith(selected_thread):
                await safe_edit_text(query, f"A conversa ativa mudou. Use {command_ref('model')} novamente para escolher o modelo da conversa correta.", parse_mode=None)
                return
        else:
            new_model = parts[2]
        state["model"] = new_model
        # Atualiza também o modelo da conversa ativa
        active_thread = state.get("active_thread_id")
        if active_thread and active_thread in _get_active_chats(state):
            _save_chat_info(state, active_thread, model=new_model)
        Config.save_state(state)

        models = await asyncio.to_thread(fetch_live_models, app_server_client)
        levels = _reasoning_levels(models, new_model)
        effort = _current_options(state)[1]
        if effort not in levels:
            state.pop("effort", None)
            if active_thread and active_thread in _get_active_chats(state):
                state["active_chats"][active_thread].pop("effort", None)
            Config.save_state(state)
            effort = None
        await safe_edit_text(query, f"✅ Modelo desta conversa: {new_model}\nVale para o próximo turno, inclusive mensagens na fila. Escolha o nível de raciocínio:" if levels else f"✅ Modelo desta conversa: {new_model}\nVale para o próximo turno. O servidor não informou níveis de raciocínio.",
                             reply_markup=reasoning_keyboard(levels, effort), parse_mode=None)
        return

    if data.startswith("mset:effort:"):
        effort = data.split(":", 2)[-1]
        state = Config.load_state()
        model, _ = _current_options(state)
        levels = _reasoning_levels(await asyncio.to_thread(fetch_live_models, app_server_client), model)
        if effort not in levels:
            await safe_edit_text(query, "Nível indisponível para este modelo. Escolha novamente.", reply_markup=reasoning_keyboard(levels, None), parse_mode=None)
            return
        state["effort"] = effort
        tid = state.get("active_thread_id")
        if tid and tid in _get_active_chats(state):
            state["active_chats"][tid]["effort"] = effort
        Config.save_state(state)
        await safe_edit_text(query, f"✅ {model} · Raciocínio: {reasoning_label(effort)}\nVale para a próxima mensagem, inclusive as que estão na fila.", reply_markup=conversation_keyboard(), parse_mode=None)
        return


async def open_conversation(update, context, client, tid):
    try:
        await _activate_resumed_thread(client, tid)
        text = await _context_text(client, tid)
        await safe_edit_text(update.callback_query, text, reply_markup=_history_keyboard(tid, text), parse_mode=None)
        _mark_chat_read(tid)
    except Exception as exc:
        text, keyboard = _resume_error(exc, tid)
        await safe_edit_text(update.callback_query, text, reply_markup=keyboard, parse_mode=None)


def _history_keyboard(tid, text):
    match = re.search(r"Histórico · página (\d+) de (\d+)", text)
    return conversation_keyboard(tid, page=int(match[1]) - 1, total_pages=int(match[2])) if match else conversation_keyboard(tid)
