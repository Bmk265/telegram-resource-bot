import os
import re
import sqlite3
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ================= CONFIGURATION =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
# Use negative supergroup ID, e.g. -1001234567890
RESOURCE_GROUP_ID = int(os.getenv("RESOURCE_GROUP_ID", "-1001234567890"))
DB_PATH = os.getenv("DB_PATH", "resources.db")

# Conversation states
(
    TYPE_SEL,
    BOARD,
    COURSE,
    REGULATION,
    BRANCH,
    YEAR_SEM,
    SUBJECT,
    UNIT,
    FILE_UPLOAD,
) = range(9)

TYPE_MAP = {
    "M": "Materials",
    "P": "Question Paper",
    "N": "Notes / Notebooks",
    "O": "Others",
}


# ================= DATABASE =================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS resources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_name TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            board TEXT NOT NULL,
            course TEXT NOT NULL,
            regulation TEXT NOT NULL,
            branch TEXT NOT NULL,
            year_sem TEXT NOT NULL,
            subject TEXT NOT NULL,
            unit TEXT DEFAULT '',
            file_id TEXT NOT NULL,
            is_photo INTEGER DEFAULT 0,
            group_msg_id INTEGER NOT NULL,
            group_link TEXT NOT NULL,
            contributor_id INTEGER NOT NULL,
            contributor_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def save_resource(data: dict):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO resources (
            file_name, doc_type, board, course, regulation, branch,
            year_sem, subject, unit, file_id, is_photo, group_msg_id,
            group_link, contributor_id, contributor_name, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["file_name"],
            data["doc_type"],
            data["board"],
            data["course"],
            data["regulation"],
            data["branch"],
            data["year_sem"],
            data["subject"],
            data["unit"],
            data["file_id"],
            data["is_photo"],
            data["group_msg_id"],
            data["group_link"],
            data["contributor_id"],
            data["contributor_name"],
            datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        ),
    )
    conn.commit()
    conn.close()


def search_resources(query: str, limit: int = 15):
    tokens = [t.strip() for t in re.split(r"[\s,_-]+", query.upper()) if t.strip()]
    if not tokens:
        return []

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    clauses = []
    params = []
    for tok in tokens:
        like = f"%{tok}%"
        clauses.append(
            "("
            "UPPER(file_name) LIKE ? OR UPPER(board) LIKE ? OR "
            "UPPER(course) LIKE ? OR UPPER(regulation) LIKE ? OR "
            "UPPER(branch) LIKE ? OR UPPER(year_sem) LIKE ? OR "
            "UPPER(subject) LIKE ? OR UPPER(unit) LIKE ? OR UPPER(doc_type) LIKE ?"
            ")"
        )
        params.extend([like] * 9)

    sql = (
        "SELECT file_name, doc_type, board, course, regulation, branch, "
        "year_sem, subject, unit, group_link, contributor_name, created_at "
        "FROM resources WHERE " + " AND ".join(clauses) + " ORDER BY id DESC LIMIT ?"
    )
    params.append(limit)
    cur.execute(sql, params)
    rows = cur.fetchall()
    conn.close()
    return rows


def clean_token(text: str) -> str:
    text = text.strip().upper()
    text = re.sub(r"[^A-Z0-9\-]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "NA"


def make_group_link(chat_id: int, message_id: int) -> str:
    chat_str = str(chat_id)
    if chat_str.startswith("-100"):
        return f"https://t.me/c/{chat_str[4:]}/{message_id}"
    return ""


# ================= BOT FLOW =================
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        await update.message.reply_text(
            "Use /share in my DM to upload resources, or use /search <keywords> here."
        )
        return ConversationHandler.END

    text = (
        "👋 *Welcome to the Academic Resource Hub Bot!*\n\n"
        "• Share exam papers, notes, notebooks, or materials using /share\n"
        "• Search existing files anytime using `/search JNTUK EEE 2-1`\n"
        "• Cancel an active upload with /cancel"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
    return ConversationHandler.END


async def share_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        bot_username = context.bot.username
        await update.message.reply_text(
            f"Please start sharing in DM: https://t.me/{bot_username}?start=share"
        )
        return ConversationHandler.END

    context.user_data.clear()
    keyboard = [
        [
            InlineKeyboardButton("📘 Materials (M)", callback_data="TYPE_M"),
            InlineKeyboardButton("📝 Question Paper (P)", callback_data="TYPE_P"),
        ],
        [
            InlineKeyboardButton("📓 Notes/Book (N)", callback_data="TYPE_N"),
            InlineKeyboardButton("📂 Others (O)", callback_data="TYPE_O"),
        ],
    ]
    await update.message.reply_text(
        "Step 1/8 — Select the *resource type*:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return TYPE_SEL


async def type_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    code = query.data.replace("TYPE_", "")
    context.user_data["type_code"] = code
    context.user_data["doc_type"] = TYPE_MAP.get(code, "Others")

    await query.edit_message_text(
        f"Selected: *{TYPE_MAP[code]} ({code})*\n\n"
        "Step 2/8 — Enter *Board / University* (e.g., `JNTUK`, `CBSE`, `SBTET`, `AU`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return BOARD


async def board_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["board"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 3/8 — Enter *Course* (e.g., `B.TECH`, `DIPLOMA`, `MCA`, `INTER`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return COURSE


async def course_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["course"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 4/8 — Enter *Regulation / Scheme* (e.g., `R20`, `R23`, `C24`, `NA`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return REGULATION


async def regulation_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["regulation"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 5/8 — Enter *Branch / Stream* (e.g., `EEE`, `CSE`, `ECE`, `MECH`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return BRANCH


async def branch_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["branch"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 6/8 — Enter *Year and Semester* (e.g., `2-1`, `3-2`, `1-1`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return YEAR_SEM


async def year_sem_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["year_sem"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 7/8 — Enter *Subject Name* (e.g., `MATHEMATICS-4`, `POWER SYSTEMS`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return SUBJECT


async def subject_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["subject"] = clean_token(update.message.text)
    await update.message.reply_text(
        "Step 8/8 — Enter *Unit / Chapter* (e.g., `UNIT-2` or `CH-3`), or send `skip` if full subject:",
        parse_mode=ParseMode.MARKDOWN,
    )
    return UNIT


async def unit_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    unit_val = "" if raw.lower() in {"skip", "none", "no", "-"} else clean_token(raw)
    context.user_data["unit"] = unit_val

    d = context.user_data
    preview_name = f"{d['type_code']}-{d['board']}_{d['course']}_{d['regulation']}_{d['branch']}_{d['year_sem']}_{d['subject']}"
    if unit_val:
        preview_name += f"_{unit_val}"

    await update.message.reply_text(
        f"Now upload your *PDF, Document, or Photo*.\n"
        f"Target name: `{preview_name}.<ext>`",
        parse_mode=ParseMode.MARKDOWN,
    )
    return FILE_UPLOAD


async def file_upload_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data
    user = update.effective_user
    contributor_name = user.full_name or user.username or f"User_{user.id}"

    base_name = (
        f"{d['type_code']}-{d['board']}_{d['course']}_{d['regulation']}_"
        f"{d['branch']}_{d['year_sem']}_{d['subject']}"
    )
    if d.get("unit"):
        base_name += f"_{d['unit']}"

    is_photo = 0
    ext = ".pdf"
    file_id = None
    tmp_path = None

    if update.message.document:
        doc = update.message.document
        file_id = doc.file_id
        _, orig_ext = os.path.splitext(doc.file_name or "")
        ext = orig_ext.lower() if orig_ext else ".pdf"
        final_name = f"{base_name}{ext}"
        tg_file = await context.bot.get_file(file_id)
        tmp_path = f"/tmp/{doc.file_unique_id}{ext}"
        await tg_file.download_to_drive(tmp_path)
    elif update.message.photo:
        photo = update.message.photo[-1]
        file_id = photo.file_id
        is_photo = 1
        ext = ".jpg"
        final_name = f"{base_name}{ext}"
    else:
        await update.message.reply_text("Please send a valid Document/PDF or Photo.")
        return FILE_UPLOAD

    caption = (
        f"📚 *{d['doc_type']} Shared*\n"
        f"🏷 File: `{final_name}`\n"
        f"🏛 Board: *{d['board']}* | Course: *{d['course']}* | Reg: *{d['regulation']}*\n"
        f"🎓 Branch: *{d['branch']}* | Sem: *{d['year_sem']}*\n"
        f"📖 Subject: *{d['subject']}*"
        + (f" | Unit: *{d['unit']}*" if d.get("unit") else "")
        + f"\n🙌 Shared by: {contributor_name}"
    )

    try:
        if tmp_path:
            with open(tmp_path, "rb") as fh:
                sent_msg = await context.bot.send_document(
                    chat_id=RESOURCE_GROUP_ID,
                    document=fh,
                    filename=final_name,
                    caption=caption,
                    parse_mode=ParseMode.MARKDOWN,
                )
        else:
            sent_msg = await context.bot.send_photo(
                chat_id=RESOURCE_GROUP_ID,
                photo=file_id,
                caption=caption,
                parse_mode=ParseMode.MARKDOWN,
            )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

    group_link = make_group_link(RESOURCE_GROUP_ID, sent_msg.message_id)

    save_resource(
        {
            "file_name": final_name,
            "doc_type": d["doc_type"],
            "board": d["board"],
            "course": d["course"],
            "regulation": d["regulation"],
            "branch": d["branch"],
            "year_sem": d["year_sem"],
            "subject": d["subject"],
            "unit": d.get("unit", ""),
            "file_id": file_id,
            "is_photo": is_photo,
            "group_msg_id": sent_msg.message_id,
            "group_link": group_link,
            "contributor_id": user.id,
            "contributor_name": contributor_name,
        }
    )

    thank_you = (
        f"🌟 *Thank You, {contributor_name}!*\n\n"
        "Your contribution directly helps fellow students prepare better, save time, "
        "and succeed together. We truly appreciate your generosity and support for the community.\n\n"
        f"• *Saved As:* `{final_name}`\n"
        f"• *Category:* {d['doc_type']}\n"
        + (f"• *Group Post:* [Open in Resource Group]({group_link})\n" if group_link else "")
        + "\nWant to share another resource? Send /share."
    )
    await update.message.reply_text(
        thank_you,
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True,
    )
    context.user_data.clear()
    return ConversationHandler.END


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Upload cancelled. Use /share anytime to start again.")
    return ConversationHandler.END


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = " ".join(context.args).strip() if context.args else ""
    if not query:
        await update.message.reply_text(
            "Usage: `/search JNTUK EEE 2-1 MATHEMATICS-4`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    rows = search_resources(query)
    if not rows:
        await update.message.reply_text(
            f"🔍 No resources found matching *{query}*.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    lines = [f"🔎 *Search Results for:* `{query}` ({len(rows)} found)\n"]
    for idx, (
        file_name,
        doc_type,
        board,
        course,
        regulation,
        branch,
        year_sem,
        subject,
        unit,
        group_link,
        contributor_name,
        _,
    ) in enumerate(rows, start=1):
        unit_part = f" • {unit}" if unit else ""
        link_part = f" — [View File]({group_link})" if group_link else ""
        lines.append(
            f"{idx}. `{file_name}`{link_part}\n"
            f"   _{doc_type} | {board} {course} {regulation} | {branch} {year_sem} | {subject}{unit_part}_ (by {contributor_name})"
        )

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True,
    )


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("share", share_start),
            MessageHandler(filters.Regex(r"^/start share$"), share_start),
        ],
        states={
            TYPE_SEL: [CallbackQueryHandler(type_callback, pattern=r"^TYPE_")],
            BOARD: [MessageHandler(filters.TEXT & ~filters.COMMAND, board_step)],
            COURSE: [MessageHandler(filters.TEXT & ~filters.COMMAND, course_step)],
            REGULATION: [MessageHandler(filters.TEXT & ~filters.COMMAND, regulation_step)],
            BRANCH: [MessageHandler(filters.TEXT & ~filters.COMMAND, branch_step)],
            YEAR_SEM: [MessageHandler(filters.TEXT & ~filters.COMMAND, year_sem_step)],
            SUBJECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, subject_step)],
            UNIT: [MessageHandler(filters.TEXT & ~filters.COMMAND, unit_step)],
            FILE_UPLOAD: [
                MessageHandler(filters.Document.ALL | filters.PHOTO, file_upload_step)
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_cmd)],
    )

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("find", search_cmd))

    logger.info("Resource bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
