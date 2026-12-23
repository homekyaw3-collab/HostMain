import os
import json
import time
import subprocess
import threading
import signal
from http.server import HTTPServer, BaseHTTPRequestHandler
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes


class SimpleHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running!")

    def log_message(self, format, *args):
        return  # HTTP server console log မရှုပ်စေရန်


def run_web_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), SimpleHandler)
    server.serve_forever()


threading.Thread(target=run_web_server, daemon=True).start()

# --- Configuration ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "5077408099"))
DB_FILE = "users_db.json"

# {user_id: {file_path: {"process": Popen, "log_file": file_obj, "start_time": float, "pid": int, "display_name": str}}}
running_processes = {}


def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_db(db):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=4, ensure_ascii=False)


def _cleanup_entry(user_id: int, file_path: str, kill: bool = True):
    user_procs = running_processes.get(user_id)
    if not user_procs or file_path not in user_procs:
        return
    p_info = user_procs.pop(file_path)
    proc = p_info.get("process")
    log_file = p_info.get("log_file")

    if kill and proc and proc.poll() is None:
        try:
            if hasattr(os, "killpg"):
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            else:
                proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass
    elif proc:
        try:
            proc.wait(timeout=1)
        except Exception:
            pass

    if log_file:
        try:
            log_file.close()
        except Exception:
            pass


def start_background_cleaner():
    def loop_checker():
        while True:
            time.sleep(30)
            for uid in list(running_processes.keys()):
                for fpath, p_info in list(running_processes.get(uid, {}).items()):
                    proc = p_info.get("process")
                    if proc is not None and proc.poll() is not None:
                        _cleanup_entry(uid, fpath, kill=False)

    threading.Thread(target=loop_checker, daemon=True).start()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text(
            "⛔ <b>KRAW Bot Hosting [Private Mode]</b>\n\n"
            "ဤ Bot သည် စနစ်ထိန်းသိမ်းသူ (Admin) သီးသန့်အသုံးပြုရန် ဖြစ်သောကြောင့် သင့်တွင် အသုံးပြုခွင့် မရှိပါဗျာ။",
            parse_mode="HTML",
        )
        return

    await update.message.reply_text(
        "👋 <b>KRAW Private Hosting မှ ကြိုဆိုပါတယ် Admin စော။</b>\n\n"
        "👑 Role: <code>OWNER / ADMIN</code>\n"
        "🚀 Server Limit: <code>အကန့်အသတ်မရှိ</code>\n\n"
        "အသုံးပြုရန် Python (.py) ဖိုင်ကို တင်ပေးနိုင်ပါပြီခင်ဗျာ။",
        parse_mode="HTML",
    )


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("❌ ခွင့်ပြုချက်မရှိဘဲ ဖိုင်တင်ခွင့် မရှိပါ။")
        return

    document = update.message.document
    if not document or not document.file_name:
        return
    if not document.file_name.endswith(".py"):
        await update.message.reply_text("❌ ကျေးဇူးပြု၍ Python (.py) ဖိုင်ကိုသာ ပို့ပေးပါ။")
        return

    safe_name = os.path.basename(document.file_name)
    file_name = f"admin_{int(time.time())}_{safe_name}"
    file = await context.bot.get_file(document.file_id)
    await file.download_to_drive(file_name)
    full_path = os.path.abspath(file_name)

    msg_file_key = f"file_{update.message.message_id}"
    context.user_data[msg_file_key] = full_path

    keyboard = [
        [InlineKeyboardButton("▶️ စတင် Run မည်", callback_data=f"run__{update.message.message_id}")],
        [InlineKeyboardButton("🗑️ စနစ်ထဲမှ ဖျက်မည်", callback_data=f"del__{update.message.message_id}")],
    ]
    await update.message.reply_text(
        text=f"📄 ဖိုင်အမည်: <code>{safe_name}</code>\n🔴 အခြေအနေ: ရပ်နားထားသည်",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if not is_admin(user_id):
        return

    data_parts = query.data.split("__")
    if len(data_parts) != 2:
        return
    action, target_msg_id = data_parts[0], data_parts[1]

    msg_file_key = f"file_{target_msg_id}"
    file_path = context.user_data.get(msg_file_key)

    if not file_path or not os.path.exists(file_path):
        await query.edit_message_text("❌ ဤဖိုင်ခလုတ်သည် သက်တမ်းကုန်သွားပါပြီ။ ဖိုင်ပြန်ပို့ပေးပါ။")
        return

    display_name = os.path.basename(file_path).split("_", 2)[-1]
    running_processes.setdefault(user_id, {})

    if action == "run":
        _cleanup_entry(user_id, file_path, kill=True)
        log_path = f"{file_path}.log"
        log_file = open(log_path, "w", encoding="utf-8")
        try:
            popen_kwargs = {
                "stdout": log_file,
                "stderr": subprocess.STDOUT,
            }
            if hasattr(os, "setsid"):
                popen_kwargs["preexec_fn"] = os.setsid

            process = subprocess.Popen(["python3", file_path], **popen_kwargs)
            running_processes[user_id][file_path] = {
                "process": process,
                "log_file": log_file,
                "start_time": time.time(),
                "pid": process.pid,
                "display_name": display_name,
            }

            keyboard = [
                [InlineKeyboardButton("⏸️ အပြီးသတ် ရပ်မည် (Kill)", callback_data=f"stop__{target_msg_id}")],
                [InlineKeyboardButton("📋 Log ကြည့်မည်", callback_data=f"log__{target_msg_id}")],
            ]
            await query.edit_message_text(
                text=f"📄 ဖိုင်အမည်: <code>{display_name}</code>\n🟢 အခြေအနေ: အလုပ်လုပ်နေသည် (PID: <code>{process.pid}</code>)",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Exception as e:
            log_file.close()
            await query.edit_message_text(f"❌ Error: {e}")

    elif action == "stop":
        _cleanup_entry(user_id, file_path, kill=True)
        keyboard = [
            [InlineKeyboardButton("▶️ စတင် Run မည်", callback_data=f"run__{target_msg_id}")],
            [InlineKeyboardButton("🗑️ စနစ်ထဲမှ ဖျက်မည်", callback_data=f"del__{target_msg_id}")],
        ]
        await query.edit_message_text(
            text=f"📄 ဖိုင်အမည်: <code>{display_name}</code>\n🔴 အခြေအနေ: အပြီးသတ် သတ် (Kill) ပြီးပါပြီ",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    elif action == "log":
        log_path = f"{file_path}.log"
        if os.path.exists(log_path):
            try:
                with open(log_path, "rb") as f:
                    await context.bot.send_document(chat_id=query.message.chat_id, document=f)
            except Exception:
                pass

    elif action == "del":
        _cleanup_entry(user_id, file_path, kill=True)
        for p in (file_path, f"{file_path}.log"):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        context.user_data.pop(msg_file_key, None)
        await query.edit_message_text("🗑️ ဖိုင်နှင့် Log Data များကို Server ပေါ်မှ ဖျက်ပြီးပါပြီ။")


async def admin_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        return

    active_lines = []
    count = 0
    for files in running_processes.values():
        for p_info in files.values():
            proc = p_info.get("process")
            if proc and proc.poll() is None:
                count += 1
                active_lines.append(
                    f"🔹 <b>{p_info['display_name']}</b> (PID: <code>{p_info['pid']}</code>)"
                )

    text = (
        "📊 <b>Server Monitor (Admin Only)</b>\n"
        "----------------------------------\n"
        f"🔥 လည်ပတ်နေသော Script စုစုပေါင်း: {count} ခု\n\n"
        "📝 <b>Active Scripts List:</b>\n"
        + ("\n".join(active_lines) if active_lines else "❌ လက်ရှိ မည်သည့် Script မျှ Run မထားပါ။")
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def kill_process(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        return

    if not context.args:
        await update.message.reply_text("❌ ပုံစံ: <code>/kill [PID]</code>", parse_mode="HTML")
        return

    try:
        target_pid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ PID သည် ဂဏန်းဖြစ်ရပါမည်။")
        return

    for uid, files in list(running_processes.items()):
        for fpath, p_info in list(files.items()):
            if p_info["pid"] == target_pid:
                _cleanup_entry(uid, fpath, kill=True)
                await update.message.reply_text(
                    f"💥 PID: <code>{target_pid}</code> ကို Force Kill လုပ်ပြီးပါပြီ။",
                    parse_mode="HTML",
                )
                return

    try:
        if hasattr(os, "killpg"):
            os.killpg(os.getpgid(target_pid), signal.SIGKILL)
        else:
            os.kill(target_pid, signal.SIGKILL)
        await update.message.reply_text(f"⚡ PID: {target_pid} ကို Kill လိုက်ပါပြီ။")
    except Exception:
        await update.message.reply_text(f"❌ PID: {target_pid} ကို ရှာမတွေ့ပါ။")


def main():
    if not BOT_TOKEN:
        print("❌ CRITICAL ERROR: BOT_TOKEN environment variable is missing!")
        return

    app = Application.builder().token(BOT_TOKEN).build()
    start_background_cleaner()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", admin_status))
    app.add_handler(CommandHandler("stats", admin_status))
    app.add_handler(CommandHandler("kill", kill_process))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(CallbackQueryHandler(button_click))

    print("🤖 KRAW Admin-Only Private Hosting Engine Active Perfectly...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
