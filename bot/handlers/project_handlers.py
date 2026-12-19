"""Handlers de seleção de projetos e navegação em pastas."""

import logging
from pathlib import Path
from typing import Optional
from telegram import Update
from telegram.ext import ContextTypes
from core.command_names import command_ref
from config import Config
from core.project_manager import ProjectManager
from bot.keyboards import projects_keyboard, browse_keyboard, main_menu_keyboard, path_hash

logger = logging.getLogger(__name__)

project_manager = ProjectManager()
project_path_map = {}

def get_path_by_hash(h: str) -> Optional[str]:
    for p in project_manager.list_known_projects():
        if path_hash(p["path"]) == h:
            return p["path"]
    return project_path_map.get(h)

async def projects_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Exibe os projetos conhecidos e a pasta ativa."""
    user = update.effective_user
    if not Config.is_user_allowed(user.id, username=user.username):
        await update.message.reply_text("⛔ Acesso negado. Este bot é privado.")
        return

    active = project_manager.get_active_project()
    projects = project_manager.list_known_projects()

    for p in projects:
        project_path_map[path_hash(p["path"])] = p["path"]

    text = (
        "📁 **Projetos do Codex**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Projeto ativo: `{active}`\n\n"
        "Selecione o projeto do Codex "
        f"ou use {command_ref('cd')} `<caminho>`:"
    )
    kb = projects_keyboard(projects)

    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")

async def cd_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Define a pasta do projeto com /cd <caminho>."""
    user = update.effective_user
    if not Config.is_user_allowed(user.id, username=user.username):
        await update.message.reply_text("⛔ Acesso negado. Este bot é privado.")
        return

    if not context.args:
        curr = project_manager.get_active_project()
        await update.message.reply_text(f"📁 Pasta atual:\n`{curr}`\n\nUso: {command_ref('cd')} `<caminho>`", parse_mode="Markdown")
        return

    target_path = " ".join(context.args).strip().strip('"').strip("'")
    try:
        p = project_manager.set_active_project(target_path)
        await update.message.reply_text(
            f"✅ **Projeto atualizado!**\n\n📁 Pasta: `{p}`\n\nNovas conversas usarão esta pasta. As existentes mantêm seus projetos.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Erro ao definir pasta: {e}")

async def project_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Processa a seleção de projetos e a navegação em pastas."""
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not Config.is_user_allowed(user.id, username=user.username):
        await query.edit_message_text("⛔ Acesso negado.")
        return
    data = query.data

    if data.startswith("proj:page:"):
        page = int(data.rsplit(":", 1)[1])
        projects = project_manager.list_known_projects()
        for project in projects:
            project_path_map[path_hash(project["path"])] = project["path"]
        await query.edit_message_text(
            f"📁 Projetos — página {page + 1}\nSelecione o projeto para novos chats.",
            reply_markup=projects_keyboard(projects, page=page))
        return

    if data.startswith("proj:set:"):
        h = data.split(":")[-1]
        p_str = get_path_by_hash(h)
        if not p_str:
            await query.edit_message_text("❌ Caminho não encontrado.")
            return

        try:
            active = project_manager.set_active_project(p_str)
            await query.edit_message_text(
                f"✅ **Projeto ativado!**\n\n📁 Pasta:\n`{active}`\n\nNovas conversas usarão esta pasta. As existentes mantêm seus projetos.",
                reply_markup=main_menu_keyboard(),
                parse_mode="Markdown"
            )
        except Exception as e:
            await query.edit_message_text(f"❌ Falha ao ativar projeto: {e}")
        return

    if data.startswith("proj:browse:"):
        # Inicia a navegação no projeto atual ou em C:\DEV
        info = project_manager.browse_directory(None)
        kb = browse_keyboard(info, project_path_map)
        await query.edit_message_text(
            f"📂 **Pastas**\n\nAtual: `{info['current_path']}`",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data.startswith("proj:nav:"):
        h = data.split(":")[-1]
        target = project_path_map.get(h)
        if not target:
            await query.edit_message_text("❌ Pasta não encontrada.")
            return

        info = project_manager.browse_directory(target)
        kb = browse_keyboard(info, project_path_map)
        await query.edit_message_text(
            f"📂 **Pastas**\n\nAtual: `{info['current_path']}`",
            reply_markup=kb,
            parse_mode="Markdown"
        )
