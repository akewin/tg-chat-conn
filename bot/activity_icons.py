"""Emoji animado pelo cliente do Telegram. Nenhum pacote ou mídia no PC."""

# IDs públicos verificados com getCustomEmojiStickers. Somente HTML gerado pelo bot.
GEAR = "⚙️"
ICONS = {
    GEAR: "5904258298764334001",  # tgiosicons
    "🧠": "5237889595894414384",  # Topics
    "✍️": "5238156910363950406",
    "🔎": "5309965701241379366",
    "✋": "5175022643459392300",  # AnimatedEmoji
}


def animated(icon):
    return f'<tg-emoji emoji-id="{ICONS[icon]}">{icon}</tg-emoji>'


def result_heading(state, answer):
    if state in ("failed", "interrupted", "uncertain"):
        return "⚠️ Situação do envio"
    if state == "completed" and answer:
        return "✅ Resposta recebida"
    return "📨 Situação do envio"


def activity(progress):
    if progress.waiting:
        return "✋", progress.waiting
    if not progress.active:
        return GEAR, "Processando o pedido"
    kind, label = next(reversed(progress.active.values()))
    if kind in ("reasoning", "plan", "imageView"):
        return "🧠", label
    if kind in ("agentMessage", "fileChange"):
        return "✍️", label
    if kind == "webSearch" or label == "Pesquisando no projeto":
        return "🔎", label
    return GEAR, label
