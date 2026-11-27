import importlib.util
import subprocess
import sys
import os
import time
import json
import random
import string
import threading
import re
import logging
import tempfile
from datetime import datetime, timedelta

# --- AUTOMATIC DEPENDENCY CHECK ---
for pkg in ["flask", "pyTelegramBotAPI", "pillow", "requests"]:
    mod = "telebot" if pkg == "pyTelegramBotAPI" else ("PIL" if pkg == "pillow" else pkg)
    if importlib.util.find_spec(mod) is None:
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
        except Exception as e:
            print(f"Failed to install {pkg}: {e}")

from flask import Flask
import telebot
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from PIL import Image, ImageDraw, ImageFont
import io

# Setup Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# ============================================
# --- WEB SERVER FOR RENDER (KEEP ALIVE) ---
# ============================================
app = Flask('')

@app.route('/')
def home():
    return "📧 NR Gmail Shop BDT Bot Engine is Running 24/7!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = threading.Thread(target=run_web_server)
    t.daemon = True
    t.start()

# ============================================
# --- CONFIGURATION & SECURITY ---
# ============================================

# 👇 এখানে আপনার আসল বট টোকেনটি বসিয়ে দিন (যদি Render Environment এ না দেন)
MY_DIRECT_BOT_TOKEN = "8593556780:AAGzIOH8pEcVWSLtWSvG5zYFuiGbmtINdlo" 

# Render Environment চেক করবে, না পেলে উপরের টোকেন ব্যবহার করবে
BOT_TOKEN = os.getenv("BOT_TOKEN") or MY_DIRECT_BOT_TOKEN
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "7833766898")

if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
    logging.critical("CRITICAL: BOT_TOKEN environment variable is missing! Server cannot start.")
    sys.exit("Error: BOT_TOKEN Environment Variable is required.")

try:
    ADMIN_ID = int(ADMIN_ID_RAW)
except ValueError:
    ADMIN_ID = 7833766898

BOT_NAME = "📧  Bkash Reffar X 📩"
DATA_FILE = "nr_gmail_shop_data.json"

bot = telebot.TeleBot(BOT_TOKEN, num_threads=50)
db_lock = threading.RLock()

# ============================================
# --- BUTTON COLOR & FACTORY HELPER ---
# ============================================
def make_inline_button(text, callback_data=None, url=None, style=None):
    """
    Centralized InlineKeyboardButton Builder.
    Telegram standard API does not natively support direct 'style' parameters 
    for InlineKeyboardButton in standard clients without native bot extensions, 
    so visual semantic unicode styling is enforced smoothly without crashing the Bot API.
    """
    prefix = ""
    if style == "success" and not any(icon in text for icon in ["✅", "🟢", "➕"]):
        prefix = "🟢 "
    elif style == "danger" and not any(icon in text for icon in ["❌", "🔴", "🗑️"]):
        prefix = "🔴 "
    elif style == "primary" and not any(icon in text for icon in ["⚙️", "📊", "🔄", "📢", "💳"]):
        prefix = "🔵 "
    
    final_text = f"{prefix}{text}".strip()
    
    if url:
        return InlineKeyboardButton(text=final_text, url=url)
    return InlineKeyboardButton(text=final_text, callback_data=callback_data)

# ============================================
# --- DATABASE MANAGEMENT (ATOMIC LOCKING) ---
# ============================================
def get_dhaka_today_str():
    # UTC+6 for Asia/Dhaka
    dhaka_time = datetime.utcnow() + timedelta(hours=6)
    return dhaka_time.strftime("%Y-%m-%d")

def get_dhaka_formatted_time():
    dhaka_time = datetime.utcnow() + timedelta(hours=6)
    return dhaka_time.strftime("%d %b %Y, %I:%M %p")

def load_db():
    with db_lock:
        default_db = {
            "users": {},
            "banned_users": [],
            "force_channels": [],
            "ref_bonus_verify": 0.40,
            "min_withdraw": 5.0,
            "withdraw_min_ref": 2,
            "withdraw_fee_percent": 1.0,
            "daily_bonus_amount": 0.10,
            "leaderboard_prizes": [10.0, 4.0, 1.0],
            "leaderboard_history": [],
            "maintenance_mode": False,
            "anti_fraud_enabled": True,
            "multi_acc_detection": True,
            "auto_payment_api": "",
            "payment_proof_channel": "",
            "cooldown_time": 10,
            "custom_buttons": {},
            "sys_texts": {
                "welcome": "Welcome back to our bot! Choose an option below:",
                "refer_rules": "Refer your friends and earn instant rewards once they verify!",
                "help_text": "If you face any issues, send your query here for support."
            },
            "tasks": {
                "shortlink": {"desc": "Complete Shortlink Task", "link": "https://example.com/short", "rate": 0.05, "limit": 10, "enabled": True},
                "captcha": {"desc": "Solve Images or Text Captchas", "rate": 0.02, "limit": 20, "enabled": True},
                "micro_task": {"desc": "Join Channel & Submit Screenshot Proof", "link": "https://t.me/example", "req": "Send Screenshot", "rate": 0.10, "limit": 5, "enabled": True},
                "survey": {"desc": "Complete App Install or Survey", "link": "https://example.com/survey", "rate": 0.50, "limit": 2, "enabled": True},
                "watch_ads": {"desc": "Watch Video Ads", "link": "https://example.com/ads", "rate": 0.01, "limit": 15, "enabled": True}
            },
            "unlock_conditions": {
                "task_earn": {"ref": 2, "tasks": 0},
                "watch_ads": {"ref": 3, "tasks": 0},
                "captcha_earn": {"ref": 5, "tasks": 0},
                "survey_apps": {"ref": 2, "tasks": 0}
            },
            "pending_proofs": {},
            "pending_withdraws": {},
            "ip_tracker": {},
            "transactions": [],
            "promo_codes": {},
            "withdraw_mode": "manual",        # "manual", "auto", "paused"
            "auto_withdraw_limit": 20.0,
            "receipt_style": "vip",           # "vip", "gold", "slip"
            "receipt_masking": True,
            "campaign_bonus_total": {}
        }

        if not os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "w", encoding='utf-8') as f:
                    json.dump(default_db, f, indent=4, ensure_ascii=False)
            except Exception as e:
                logging.error(f"Error initializing DB: {e}")
            return default_db

        try:
            with open(DATA_FILE, "r", encoding='utf-8') as f:
                data = json.load(f)
                for key, val in default_db.items():
                    if key not in data:
                        data[key] = val
                for t_key, t_val in default_db["tasks"].items():
                    if t_key in data["tasks"] and "enabled" not in data["tasks"][t_key]:
                        data["tasks"][t_key]["enabled"] = True
                return data
        except Exception as e:
            logging.error(f"Error loading DB: {e}")
            return default_db

def save_db(data):
    with db_lock:
        try:
            dir_name = os.path.dirname(os.path.abspath(DATA_FILE))
            with tempfile.NamedTemporaryFile('w', dir=dir_name, delete=False, encoding='utf-8') as tf:
                json.dump(data, tf, indent=4, ensure_ascii=False)
                temp_name = tf.name
            os.replace(temp_name, DATA_FILE)
        except Exception as e:
            logging.error(f"Database Save Error (Atomic Failure): {e}")

def get_user(user_id, name="User", username=""):
    with db_lock:
        data = load_db()
        uid = str(user_id)
        today_str = get_dhaka_today_str()

        if uid not in data["users"]:
            data["users"][uid] = {
                "name": name,
                "username": username,
                "balance": 0.0,
                "total_ref_bonus": 0.0,
                "total_withdraw": 0.0,
                "pending_withdraw": 0.0,
                "completed_tasks": 0,
                "rejected_tasks": 0,
                "pending_tasks": 0,
                "lang": "bn",
                "referred_by": None,
                "ref_rewarded": False,
                "referrals": 0,
                "referral_list": [],
                "flagged_referrals": [],
                "daily_bonus_claimed": False,
                "last_bonus_date": "",
                "last_active": time.time(),
                "device_id": None,
                "state": None,
                "temp_data": {},
                "daily_task_counts": {today_str: {}},
                "redeemed_promos": []
            }
            save_db(data)
        else:
            data["users"][uid]["last_active"] = time.time()
            data["users"][uid]["name"] = name
            data["users"][uid]["username"] = username
            if "daily_task_counts" not in data["users"][uid]:
                data["users"][uid]["daily_task_counts"] = {}
            if today_str not in data["users"][uid]["daily_task_counts"]:
                data["users"][uid]["daily_task_counts"][today_str] = {}
            if "redeemed_promos" not in data["users"][uid]:
                data["users"][uid]["redeemed_promos"] = []
            if "flagged_referrals" not in data["users"][uid]:
                data["users"][uid]["flagged_referrals"] = []
            save_db(data)
        return data["users"][uid]

def update_user(user_id, key, val):
    with db_lock:
        data = load_db()
        uid = str(user_id)
        if uid in data["users"]:
            data["users"][uid][key] = val
            save_db(data)

def add_transaction(user_id, tx_type, amount, desc):
    with db_lock:
        data = load_db()
        uid = str(user_id)
        bal_before = data["users"].get(uid, {}).get("balance", 0.0)
        tx = {
            "tx_id": f"tx_{int(time.time()*1000)}_{random.randint(100,999)}",
            "user_id": user_id,
            "type": tx_type,
            "amount": amount,
            "balance_after": bal_before,
            "desc": desc,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        data["transactions"].append(tx)
        save_db(data)

# ============================================
# --- RECEIPT & MASKING HELPERS ---
# ============================================
def mask_phone_number(phone: str, enabled: bool = True) -> str:
    s = str(phone)
    if not enabled:
        return s
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 8:
        return f"{digits[:5]}***{digits[-3:]}"
    if len(digits) >= 4:
        return f"{digits[:2]}***{digits[-2:]}"
    return "***"

def mask_user_id(uid, enabled: bool = True) -> str:
    s = str(uid)
    if not enabled:
        return s
    if len(s) >= 6:
        return f"{s[:4]}***{s[-3:]}"
    return s

def send_channel_payment_receipt(channel_username: str, user_id, user_name: str, method: str, wallet: str, amount: float, receipt_id: str = None, style: str = None, masking: bool = None):
    if not channel_username:
        return
    data = load_db()
    use_style = style or data.get("receipt_style", "vip")
    use_mask = data.get("receipt_masking", True) if masking is None else masking

    if not receipt_id:
        receipt_id = f"#ORD-{random.randint(100000, 999999)}"
    elif not str(receipt_id).startswith("#"):
        receipt_id = f"#{receipt_id}"

    masked_wallet = mask_phone_number(wallet, use_mask)
    masked_uid = mask_user_id(user_id, use_mask)
    now_str = get_dhaka_formatted_time()
    clean_name = (user_name or "User").replace("<", "&lt;").replace(">", "&gt;")
    clean_method = (method or "Wallet").replace("<", "&lt;").replace(">", "&gt;")
    amt_str = f"{float(amount):.2f}"

    if use_style == "gold":
        msg_text = (
            "✦━━━━━━━━━━━━━━━━━━━━━━✦\n"
            "   👑 𝐈𝐍𝐒𝐓𝐀𝐍𝐓 𝐏𝐀𝐘𝐎𝐔𝐓𝐄 𝐋𝐎𝐆 👑\n"
            "✦━━━━━━━━━━━━━━━━━━━━━━✦\n\n"
            f"🆔 <b>Order:</b> <code>{receipt_id}</code>\n"
            f"🙋 <b>User:</b> {clean_name} (<code>{masked_uid}</code>)\n"
            f"💳 <b>Method:</b> <b>{clean_method}</b> ➔ <code>{masked_wallet}</code>\n"
            f"💵 <b>Amount:</b> <b>{amt_str} টাকা</b>\n"
            "🛡️ <b>Security:</b> Passed ✅\n"
            f"🕒 <b>Time:</b> {now_str}\n\n"
            "✦━━━━━━━━━━━━━━━━━━━━━━✦\n"
            "<i>🚀 আপনিও রেফার ও টাস্কে আয় করুন!</i>"
        )
    elif use_style == "slip":
        msg_text = (
            "┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓\n"
            "┃   🏦 𝐎𝐅𝐅𝐈𝐂𝐈𝐀𝐋 𝐏𝐀𝐘𝐌𝐄𝐍𝐓 𝐒𝐋𝐈𝐏   ┃\n"
            "┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛\n\n"
            f"🆔 <b>Order:</b> <code>{receipt_id}</code>\n"
            f"🙋 <b>User:</b> {clean_name} (<code>{masked_uid}</code>)\n"
            f"💳 <b>Method:</b> <b>{clean_method}</b> ➔ <code>{masked_wallet}</code>\n"
            f"💵 <b>Amount:</b> <b>{amt_str} টাকা</b>\n"
            "🛡️ <b>Security:</b> Passed ✅\n"
            f"🕒 <b>Time:</b> {now_str}\n\n"
            "┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓\n"
            "<i>🚀 আপনিও রেফার ও টাস্কে আয় করুন!</i>"
        )
    else:
        msg_text = (
            "⚡════════════════════════════⚡\n"
            "   🔥 𝐕𝐈𝐏 𝐖𝐈𝐓𝐇𝐃𝐑𝐀𝐖𝐀𝐋 𝐏𝐀𝐈𝐃 🔥\n"
            "⚡════════════════════════════⚡\n\n"
            f"🆔 <b>Order:</b> <code>{receipt_id}</code>\n"
            f"🙋 <b>User:</b> {clean_name} (<code>{masked_uid}</code>)\n"
            f"💳 <b>Method:</b> <b>{clean_method}</b> ➔ <code>{masked_wallet}</code>\n"
            f"💵 <b>Amount:</b> <b>{amt_str} টাকা</b>\n"
            "🛡️ <b>Security:</b> Passed ✅\n"
            f"🕒 <b>Time:</b> {now_str}\n\n"
            "⚡════════════════════════════⚡\n"
            "<i>🚀 আপনিও রেফার ও টাস্কে আয় করুন!</i>"
        )

    markup = InlineKeyboardMarkup(row_width=1)
    try:
        bot_uname = bot.get_me().username
        markup.add(make_inline_button("🚀 Open Bot Now", url=f"https://t.me/{bot_uname}?start=paid", style="success"))
    except Exception as e:
        logging.warning(f"Could not fetch bot username for receipt button: {e}")
        markup = None

    try:
        bot.send_message(channel_username, msg_text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
    except Exception as e:
        logging.error(f"Failed to send receipt to channel {channel_username}: {e}")

def build_broadcast_markup(btn_raw: str):
    if not btn_raw or btn_raw.strip().lower() == "skip":
        return None
    markup = InlineKeyboardMarkup(row_width=1)
    has_btn = False
    for line in btn_raw.strip().splitlines():
        if "|" not in line:
            continue
        parts = line.split("|", 1)
        b_text = parts[0].strip()
        b_url = parts[1].strip()
        if b_text and (b_url.startswith("http://") or b_url.startswith("https://") or b_url.startswith("tg://")):
            markup.add(make_inline_button(b_text, url=b_url, style="success"))
            has_btn = True
    return markup if has_btn else None

def execute_leaderboard_payout(data, manual_trigger=False):
    users = data.get("users", {})
    sorted_users = sorted(users.items(), key=lambda x: x[1].get("referrals", 0), reverse=True)[:3]
    prizes = data.get("leaderboard_prizes", [10.0, 4.0, 1.0])
    awarded_summary = []

    for idx, (uid, u_data) in enumerate(sorted_users):
        if idx < len(prizes) and u_data.get("referrals", 0) > 0:
            pz = float(prizes[idx])
            data["users"][uid]["balance"] += pz
            add_transaction(uid, "leaderboard", pz, f"Leaderboard Rank #{idx+1} Reward")
            awarded_summary.append(f"#{idx+1} <code>{uid}</code>: {pz:.2f} টাকা")
            try:
                bot.send_message(int(uid), f"🎉 <b>অভিনন্দন!</b> আপনি লিডারবোর্ডে <b>#{idx+1}</b> স্থান অর্জন করায় <b>{pz:.2f} টাকা</b> বোনাস পেয়েছেন!", parse_mode="HTML")
            except Exception as e:
                logging.error(f"Failed to notify leaderboard winner {uid}: {e}")

    for uid in data["users"]:
        data["users"][uid]["referrals"] = 0

    cycle_id = (datetime.utcnow() + timedelta(hours=6)).strftime("%Y-W%U") + (f"-MAN-{int(time.time())}" if manual_trigger else "")
    data.setdefault("leaderboard_history", []).append(cycle_id)
    return awarded_summary

# ============================================
# --- IMAGE CAPTCHA GENERATOR ---
# ============================================
def generate_image_captcha():
    code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    img = Image.new('RGB', (160, 60), color=(28, 40, 51))
    draw = ImageDraw.Draw(img)

    for _ in range(8):
        x1, y1 = random.randint(0, 160), random.randint(0, 60)
        x2, y2 = random.randint(0, 160), random.randint(0, 60)
        draw.line([(x1, y1), (x2, y2)], fill=(100, 100, 100), width=1)

    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except:
        font = ImageFont.load_default()

    draw.text((25, 12), code, fill=(241, 196, 15), font=font)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return buf, code

# ============================================
# --- FORCE JOIN & LIVE GUARD CHECKER ---
# ============================================
def check_force_join(user_id):
    if int(user_id) == ADMIN_ID:
        return []
    data = load_db()
    left_channels = []
    for ch in data.get("force_channels", []):
        try:
            member = bot.get_chat_member(ch, user_id)
            if member.status in ['left', 'kicked']:
                left_channels.append(ch)
        except Exception as e:
            logging.warning(f"Could not check force join status for {ch}: {e}")
            continue
    return left_channels

def get_force_join_markup(left_channels):
    markup = InlineKeyboardMarkup(row_width=1)
    for ch in left_channels:
        clean_ch = ch.replace("@", "")
        markup.add(make_inline_button(text="📢 𝑱𝒐𝒊𝒏 𝑵𝒐𝒘", url=f"https://t.me/{clean_ch}", style="primary"))
    markup.add(make_inline_button(text="✅ Verify Now", callback_data="verify_join", style="success"))
    return markup

# ============================================
# --- KEYBOARDS & MENUS ---
# ============================================
TXT_WALLET = "💰 𝑴𝒚 𝑾𝒂𝒍𝒍𝒆𝒕"
TXT_REFER = "⚡ 𝑰𝒏𝒔𝒕𝒂𝒏𝒕 𝑹𝒆𝒇𝒆𝒓"
TXT_DAILY_BONUS = "🎁 𝑫𝒂𝒊𝒍𝒚 𝑩𝒐𝒏𝒖𝒔"
TXT_MY_WORKS = "🛠️ 𝑴𝒚 𝑾𝒐𝒓𝒌𝒔"
TXT_WITHDRAW = "📥 𝑾𝒊𝒕𝒉𝒅𝒓𝒂𝒘"
TXT_LEADERBOARD = "📊 𝑳𝒆𝒂𝒅𝒆𝒓𝒃𝒐𝒂𝒓𝒅"
TXT_SETTINGS = "⚙️ 𝑺𝒆𝒕𝒕𝒊𝒏𝒈𝒔 / 𝑯𝒆𝒍𝒑"
TXT_ADMIN = "⚙️ Admin Panel"

def get_main_menu(user_id):
    data = load_db()
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)

    markup.add(KeyboardButton(TXT_WALLET), KeyboardButton(TXT_REFER))
    markup.add(KeyboardButton(TXT_DAILY_BONUS), KeyboardButton(TXT_MY_WORKS))
    markup.add(KeyboardButton(TXT_WITHDRAW), KeyboardButton(TXT_LEADERBOARD))
    markup.add(KeyboardButton(TXT_SETTINGS))

    for btn_name in data.get("custom_buttons", {}).keys():
        markup.add(KeyboardButton(btn_name))

    if int(user_id) == ADMIN_ID:
        markup.add(KeyboardButton(TXT_ADMIN))

    return markup

def get_my_works_menu():
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(KeyboardButton("🎯 𝑻𝒂𝒔𝒌 & 𝑬𝒂𝒓𝒏"), KeyboardButton("📺 𝑾𝒂𝒕𝒄𝒉 𝑨𝒅𝒔"))
    markup.add(KeyboardButton("🌐 𝑺𝒉𝒐𝒓𝒕𝒍𝒊𝒏𝒌 𝑩𝒐𝒏𝒖𝒔"), KeyboardButton("📋 𝑺𝒖𝒓𝒗𝒆𝒚 & 𝑮𝒂𝒎𝒆𝒔"))
    markup.add(KeyboardButton("⌨️ 𝑪𝒂𝒑𝒕𝒄𝒉𝒂 𝑬𝒂𝒓𝒏"), KeyboardButton("🎟️ 𝑷𝒓𝒐𝒎𝒐 𝑪𝒐𝒅𝒆"))
    markup.add(KeyboardButton("🔙 Back"))
    return markup

def get_admin_inline_menu():
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        make_inline_button("📢 Set Force Join", callback_data="adm_force_join", style="primary"),
        make_inline_button("🎁 Set Ref Bonus", callback_data="adm_set_ref_bonus", style="success")
    )
    markup.add(
        make_inline_button("💳 Set Min Withdraw", callback_data="adm_set_min_withdraw", style="primary"),
        make_inline_button("💸 Set Withdraw Fee", callback_data="adm_set_fee", style="primary")
    )
    markup.add(
        make_inline_button("🌐 Set Shortlink", callback_data="adm_set_shortlink", style="primary"),
        make_inline_button("⌨️ Set Captcha Earn", callback_data="adm_set_captcha_earn", style="success")
    )
    markup.add(
        make_inline_button("📲 Set Micro-Tasks", callback_data="adm_set_micro_tasks", style="primary"),
        make_inline_button("📋 Set Survey & Apps", callback_data="adm_set_survey", style="primary")
    )
    markup.add(
        make_inline_button("📥 Pending Task Proofs", callback_data="adm_pending_proofs", style="primary"),
        make_inline_button("💸 Pending Withdrawals", callback_data="adm_pending_withdraws", style="primary")
    )
    markup.add(
        make_inline_button("🚫 Ban/Unban User", callback_data="adm_ban_unban", style="danger"),
        make_inline_button("🛡️ Anti-Fraud Toggle", callback_data="adm_toggle_fraud", style="primary")
    )
    markup.add(
        make_inline_button("📢 Smart Broadcast", callback_data="adm_broadcast_menu", style="primary"),
        make_inline_button("➕ Add Balance", callback_data="adm_add_bal", style="success")
    )
    markup.add(
        make_inline_button("➖ Cut Balance", callback_data="adm_cut_bal", style="danger"),
        make_inline_button("📊 Live Dashboard", callback_data="adm_stats", style="primary")
    )
    markup.add(
        make_inline_button("🔴 Maintenance Mode", callback_data="adm_maint", style="danger"),
        make_inline_button("📁 Database Export", callback_data="adm_export", style="primary")
    )
    markup.add(
        make_inline_button("➕ Add Custom Btn", callback_data="adm_add_cbtn", style="success"),
        make_inline_button("🗑️ Del Custom Btn", callback_data="adm_del_cbtn", style="danger")
    )
    markup.add(
        make_inline_button("🔒 Unlock Conditions", callback_data="adm_unlock_cond", style="primary"),
        make_inline_button("🏆 Set Leaderboard Prize", callback_data="adm_set_prizes", style="success")
    )
    markup.add(
        make_inline_button("📝 Edit Text Messages", callback_data="adm_edit_texts", style="primary"),
        make_inline_button("🎁 Set Daily Bonus Range", callback_data="adm_set_daily_range", style="success")
    )
    markup.add(
        make_inline_button("🤖 Auto Payment API", callback_data="adm_auto_pay", style="primary"),
        make_inline_button("📢 Payment Channel", callback_data="adm_pay_channel", style="primary")
    )
    markup.add(
        make_inline_button("🗑️ Delete Active Task", callback_data="adm_del_task", style="danger"),
        make_inline_button("🔄 Restart Server", callback_data="adm_restart", style="danger")
    )
    markup.add(
        make_inline_button("🔍 Inspect User", callback_data="adm_inspect_user", style="primary"),
        make_inline_button("🎁 Bulk Bonus / Reset", callback_data="adm_bulk_bonus_menu", style="success")
    )
    markup.add(
        make_inline_button("🌳 Refer Tree & Fraud", callback_data="adm_refer_tree", style="primary"),
        make_inline_button("⚙️ Auto-Withdraw Mode", callback_data="adm_wd_mode_menu", style="primary")
    )
    markup.add(
        make_inline_button("🧾 Receipt Style & Mask", callback_data="adm_receipt_cfg", style="primary"),
        make_inline_button("📄 Export WD Report", callback_data="adm_export_wd_report", style="primary")
    )
    markup.add(
        make_inline_button("🎟️ Set Promo Code", callback_data="adm_set_promo", style="success"),
        make_inline_button("🎛️ Task ON/OFF & Reset", callback_data="adm_task_toggle_menu", style="primary")
    )
    markup.add(
        make_inline_button("🏆 Force Leaderboard Now", callback_data="adm_force_lb_now", style="success"),
        make_inline_button("❌ Close Panel", callback_data="adm_close", style="danger")
    )
    return markup

# ============================================
# --- AUTOMATIC BACKGROUND THREADS ---
# ============================================
def leaderboard_reset_cron():
    while True:
        try:
            now = datetime.utcnow() + timedelta(hours=6)
            days_until_monday = (7 - now.weekday()) % 7
            if days_until_monday == 0 and now.hour >= 12:
                days_until_monday = 7
            target = (now + timedelta(days=days_until_monday)).replace(hour=12, minute=0, second=0, microsecond=0)
            sleep_sec = (target - now).total_seconds()
            time.sleep(max(sleep_sec, 60))

            cycle_id = target.strftime("%Y-W%U")
            with db_lock:
                data = load_db()
                if cycle_id in data.get("leaderboard_history", []):
                    continue

                execute_leaderboard_payout(data, manual_trigger=False)
                save_db(data)
        except Exception as e:
            logging.error(f"Leaderboard Cron Error: {e}")
            time.sleep(300)

def inactive_user_reminder_cron():
    while True:
        try:
            time.sleep(86400)
            data = load_db()
            three_days_ago = time.time() - (3 * 86400)
            for uid, u_data in data.get("users", {}).items():
                if u_data.get("last_active", 0) < three_days_ago:
                    try:
                        bot.send_message(int(uid), "🔔 <b>আপনার ২০ টাকা পর্যন্ত বোনাস অপেক্ষা করছে!</b>\nকাজ শুরু করতে এখনই বটে প্রবেশ করুন।", parse_mode="HTML")
                    except Exception as e:
                        pass
        except Exception as e:
            logging.error(f"Inactive Reminder Error: {e}")

threading.Thread(target=leaderboard_reset_cron, daemon=True).start()
threading.Thread(target=inactive_user_reminder_cron, daemon=True).start()

# ============================================
# --- START COMMAND HANDLER ---
# ============================================
@bot.message_handler(commands=['start'])
def start_cmd(message):
    user_id = message.from_user.id
    data = load_db()

    if data.get("maintenance_mode") and int(user_id) != ADMIN_ID:
        bot.send_message(message.chat.id, "🔴 <b>বট বর্তমানে মেইনটেন্যান্স মোডে আছে। কিছুক্ষণ পর আবার চেষ্টা করুন।</b>", parse_mode="HTML")
        return

    if str(user_id) in data.get("banned_users", []):
        bot.send_message(message.chat.id, "⛔ আপনি এই বটে ব্লকড আছেন।")
        return

    user = get_user(user_id, message.from_user.first_name, message.from_user.username or "")

    args = message.text.split()
    if len(args) > 1 and user.get("referred_by") is None:
        ref_id = args[1]
        if ref_id != str(user_id) and ref_id in data["users"]:
            update_user(user_id, "referred_by", ref_id)
            ref_user = data["users"][ref_id]
            if ref_user.get("referrals", 0) > 15:
                try:
                    bot.send_message(ADMIN_ID, f"⚠️ <b>Rapid Referral Alert!</b>\nUser <code>{ref_id}</code> (@{ref_user.get('username')}) has high rapid referrals!", parse_mode="HTML")
                except Exception as e:
                    pass

    img_buf, captcha_code = generate_image_captcha()
    update_user(user_id, "state", "verify_captcha_code")
    data = load_db()
    data["users"][str(user_id)]["temp_data"]["captcha_ans"] = captcha_code
    save_db(data)

    bot.send_photo(message.chat.id, img_buf, caption="🤖 <b>SECURITY CAPTCHA CHECK:</b>\n\nছবির ক্যাপচা কোডটি সঠিকভাবে নিচে লিখে দিন:", parse_mode="HTML")

# ============================================
# --- MAIN CALLBACK HANDLER ---
# ============================================
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    user_id = call.from_user.id
    data = load_db()
    user = get_user(user_id, call.from_user.first_name, call.from_user.username or "")

    if call.data == "verify_join":
        left = check_force_join(user_id)
        if left:
            bot.answer_callback_query(call.id, "❌ আপনি এখনো সব চ্যানেলে জয়েন করেননি!", show_alert=True)
            return

        with db_lock:
            data = load_db()
            user = get_user(user_id)
            if user.get("referred_by") and not user.get("ref_rewarded"):
                ref_id = str(user["referred_by"])
                if ref_id in data["users"]:
                    bonus = data.get("ref_bonus_verify", 0.40)
                    ref_u = data["users"][ref_id]
                    is_rapid_or_rejected = (ref_u.get("referrals", 0) >= 15) or (ref_u.get("rejected_tasks", 0) >= 3)
                    if data.get("anti_fraud_enabled", True) and is_rapid_or_rejected:
                        ref_u.setdefault("flagged_referrals", []).append({
                            "id": user_id,
                            "name": call.from_user.first_name,
                            "username": call.from_user.username or "",
                            "reason": "Suspicious rapid/rejected activity",
                            "time": time.strftime("%Y-%m-%d %H:%M:%S")
                        })
                        data["users"][str(user_id)]["ref_rewarded"] = True
                        save_db(data)
                        try:
                            bot.send_message(ADMIN_ID, f"🚩 <b>Flagged Referral!</b> Ref <code>{ref_id}</code> invited <code>{user_id}</code>.", parse_mode="HTML")
                        except Exception:
                            pass
                    else:
                        data["users"][ref_id]["balance"] += bonus
                        data["users"][ref_id]["total_ref_bonus"] += bonus
                        data["users"][ref_id]["referrals"] += 1
                        data["users"][ref_id]["referral_list"].append({
                            "id": user_id,
                            "name": call.from_user.first_name,
                            "username": call.from_user.username or ""
                        })
                        data["users"][str(user_id)]["ref_rewarded"] = True
                        add_transaction(ref_id, "referral_bonus", bonus, f"Referral reward for user {user_id}")
                        save_db(data)
                        try:
                            bot.send_message(ref_id, f"🎉 <b>New Referral Verification!</b>\nআপনি রেফার বোনাস <b>{bonus} টাকা</b> পেয়েছেন!", parse_mode="HTML")
                        except Exception as e:
                            pass

        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception as e:
            pass

        bot.send_message(call.message.chat.id, f"✅ <b>ভেরিফিকেশন সফল হয়েছে!</b>\n\n{data['sys_texts']['welcome']}", parse_mode="HTML", reply_markup=get_main_menu(user_id))

    elif call.data == "claim_daily_bonus":
        with db_lock:
            data = load_db()
            user = get_user(user_id)
            today_str = get_dhaka_today_str()

            if user.get("last_bonus_date") == today_str:
                bot.answer_callback_query(call.id, "❌ আপনি আজ ইতিমধ্যেই ডেইলি বোনাস ক্লেইম করেছেন!", show_alert=True)
                return

            b_amt = data.get("daily_bonus_amount", 0.10)
            data["users"][str(user_id)]["balance"] += b_amt
            data["users"][str(user_id)]["last_bonus_date"] = today_str
            add_transaction(user_id, "daily_bonus", b_amt, "Daily Bonus Reward")
            save_db(data)

        bot.answer_callback_query(call.id, f"🎉 আপনি {b_amt} টাকা ডেইলি বোনাস ক্লেইম করেছেন!", show_alert=True)
        bot.send_message(call.message.chat.id, f"🎉 <b>দৈনিক বোনাস সফলভাবে অ্যাকাউন্টে যোগ করা হয়েছে: {b_amt} টাকা</b>", parse_mode="HTML")

    elif call.data in ["select_wd_bkash", "select_wd_nagad"]:
        if data.get("withdraw_mode") == "paused":
            bot.answer_callback_query(call.id, "⏸️ উইথড্র সিস্টেম সাময়িকভাবে বন্ধ আছে!", show_alert=True)
            return
        user = get_user(user_id)
        min_w = data.get("min_withdraw", 5.0)
        min_ref = data.get("withdraw_min_ref", 2)
        method = "বিকাশ" if call.data == "select_wd_bkash" else "নগদ"

        if user["balance"] < min_w:
            bot.answer_callback_query(call.id, f"❌ আপনার পর্যাপ্ত ব্যালেন্স নেই! মিনিমাম উইথড্র {min_w} টাকা", show_alert=True)
            return

        if user.get("referrals", 0) < min_ref:
            bot.answer_callback_query(call.id, f"❌ উইথড্র করতে অন্তত {min_ref} টি রেফার লাগবে!", show_alert=True)
            return

        update_user(user_id, "state", "enter_bdt_wallet")
        with db_lock:
            data = load_db()
            data["users"][str(user_id)]["temp_data"]["method"] = method
            save_db(data)
        bot.send_message(call.message.chat.id, f"📱 <b>আপনার {method} নম্বরটি পাঠান:</b>", parse_mode="HTML")

    elif call.data == "view_tx_history":
        txs = [t for t in data.get("transactions", []) if str(t.get("user_id")) == str(user_id)][-10:]
        if not txs:
            bot.answer_callback_query(call.id, "📜 কোনো লেনদেনের হিস্ট্রি পাওয়া যায়নি!", show_alert=True)
            return
        lines = ["📜 <b>সাম্প্রতিক লেনদেনের হিস্ট্রি (সর্বশেষ ১০টি):</b>\n"]
        for t in reversed(txs):
            amt_v = float(t.get("amount", 0.0))
            sign = "+" if amt_v >= 0 else ""
            lines.append(f"• <b>{t.get('type')}</b>: <code>{sign}{amt_v:.2f} টাকা</code> — {t.get('desc')} <i>({t.get('timestamp', '')})</i>")
        bot.send_message(call.message.chat.id, "\n".join(lines), parse_mode="HTML")

    elif call.data == "refresh_wallet":
        user = get_user(user_id)
        msg = (f"👤 <b>Account Details Dashboard</b>\n\n"
               f"🏷️ নাম: <b>{user['name']}</b>\n"
               f"🆔 টেলিগ্রাম চ্যাট আইডি: <code>{user_id}</code>\n"
               f"💰 মোট ব্যালেন্স: <b>{user['balance']:.2f} টাকা</b>\n"
               f"👥 মোট রেফার: <b>{user['referrals']} জন</b>\n"
               f"📤 মোট উইথড্র: <b>{user['total_withdraw']:.2f} টাকা</b>\n"
               f"⏳ পেন্ডিং টাস্ক: <b>{user['pending_tasks']} টি</b>\n"
               f"❌ রিজেক্ট টাস্ক: <b>{user['rejected_tasks']} টি</b>")
        try:
            bot.edit_message_text(msg, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=call.message.reply_markup)
            bot.answer_callback_query(call.id, "✅ রিফ্রেশ করা হয়েছে!")
        except Exception as e:
            pass

    elif call.data == "set_lang_bn":
        update_user(user_id, "lang", "bn")
        bot.answer_callback_query(call.id, "ভাষা বাংলা সেট করা হয়েছে!")
        bot.send_message(call.message.chat.id, "✅ ভাষা পরিবর্তিত হয়েছে!", reply_markup=get_main_menu(user_id))

    elif call.data == "set_lang_en":
        update_user(user_id, "lang", "en")
        bot.answer_callback_query(call.id, "Language set to English!")
        bot.send_message(call.message.chat.id, "✅ Language Changed!", reply_markup=get_main_menu(user_id))

    # ==================== ADMIN INLINE CALLBACKS ====================
    elif call.data.startswith("adm_") and int(user_id) == ADMIN_ID:
        act = call.data.replace("adm_", "")

        if act == "close":
            try:
                bot.delete_message(call.message.chat.id, call.message.message_id)
            except Exception as e:
                pass

        elif act == "force_join":
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                make_inline_button("➕ Add Channel", callback_data="adm_add_ch", style="success"),
                make_inline_button("🗑️ Remove Channel", callback_data="adm_rem_ch", style="danger")
            )
            bot.send_message(call.message.chat.id, f"📢 <b>Force Join Channels:</b>\n<code>{data.get('force_channels', [])}</code>", parse_mode="HTML", reply_markup=markup)

        elif act == "add_ch":
            update_user(user_id, "state", "adm_input_add_ch")
            bot.send_message(call.message.chat.id, "চ্যানেল ইউজারনেম সেন্ড করুন (যেমন: `@mychannel`):")

        elif act == "rem_ch":
            update_user(user_id, "state", "adm_input_rem_ch")
            bot.send_message(call.message.chat.id, "যে চ্যানেল সরাতে চান তার ইউজারনেম সেন্ড করুন:")

        elif act == "set_ref_bonus":
            update_user(user_id, "state", "adm_set_ref_bonus_val")
            bot.send_message(call.message.chat.id, "নতুন রেফার বোনাস অ্যামাউন্ট (টাকা) লিখুন:")

        elif act == "set_min_withdraw":
            update_user(user_id, "state", "adm_set_min_w_val")
            bot.send_message(call.message.chat.id, "নতুন মিনিমাম উইথড্র অ্যামাউন্ট (টাকা) লিখুন:")

        elif act == "set_fee":
            update_user(user_id, "state", "adm_set_fee_val")
            bot.send_message(call.message.chat.id, "উইথড্র ফি শতাংশ (%) লিখুন (যেমন 1.5):")

        elif act == "set_shortlink":
            update_user(user_id, "state", "adm_set_shortlink_val")
            bot.send_message(call.message.chat.id, "Shortlink সেট করতে লিখুন:\n`LINK RATE LIMIT DESC`", parse_mode="Markdown")

        elif act == "set_captcha_earn":
            update_user(user_id, "state", "adm_set_captcha_earn_val")
            bot.send_message(call.message.chat.id, "Captcha Earn সেট করতে লিখুন:\n`RATE LIMIT DESC`", parse_mode="Markdown")

        elif act == "set_micro_tasks":
            update_user(user_id, "state", "adm_set_micro_val")
            bot.send_message(call.message.chat.id, "Micro Task সেট করতে লিখুন:\n`LINK RATE LIMIT REQ`", parse_mode="Markdown")

        elif act == "set_survey":
            update_user(user_id, "state", "adm_set_survey_val")
            bot.send_message(call.message.chat.id, "Survey & Apps সেট করতে লিখুন:\n`LINK RATE DESC`", parse_mode="Markdown")

        elif act == "pending_proofs":
            proofs = data.get("pending_proofs", {})
            if not proofs:
                bot.send_message(call.message.chat.id, "✅ কোনো পেন্ডিং টাস্ক প্রুফ নেই!")
                return
            for p_key, item in list(proofs.items()):
                markup = InlineKeyboardMarkup(row_width=2)
                markup.add(
                    make_inline_button("✅ Approve", callback_data=f"appr_proof_{p_key}", style="success"),
                    make_inline_button("❌ Reject", callback_data=f"rej_proof_{p_key}", style="danger")
                )
                bot.send_photo(call.message.chat.id, item["photo"], caption=f"📩 <b>Task Proof Submitted!</b>\nUser ID: <code>{item['user_id']}</code>\nTask: {item['task_name']}", parse_mode="HTML", reply_markup=markup)

        elif act == "pending_withdraws":
            withs = data.get("pending_withdraws", {})
            if not withs:
                bot.send_message(call.message.chat.id, "✅ কোনো পেন্ডিং উইথড্র নেই!")
                return
            for w_key, item in list(withs.items()):
                if item.get("status", "pending") != "pending":
                    continue
                markup = InlineKeyboardMarkup(row_width=2)
                markup.add(
                    make_inline_button("✅ Approve Pay", callback_data=f"appr_with_{w_key}", style="success"),
                    make_inline_button("❌ Reject & Refund", callback_data=f"rej_with_{w_key}", style="danger")
                )
                msg_txt = (f"💸 <b>Withdrawal Request!</b>\n"
                           f"ID: <code>{w_key}</code>\n"
                           f"User ID: <code>{item['user_id']}</code>\n"
                           f"Method: <b>{item.get('method', 'বিকাশ/নগদ')}</b>\n"
                           f"Number: <code>{item['wallet']}</code>\n"
                           f"Gross Amount: <b>{item.get('gross_amount', item['amount']):.2f} টাকা</b>\n"
                           f"Fee Amount: <b>{item.get('fee_amount', 0.0):.2f} টাকা</b>\n"
                           f"Net Amount: <b>{item.get('net_amount', item['amount']):.2f} টাকা</b>")
                bot.send_message(call.message.chat.id, msg_txt, parse_mode="HTML", reply_markup=markup)

        elif act == "ban_unban":
            update_user(user_id, "state", "adm_ban_unban_val")
            bot.send_message(call.message.chat.id, "Ban বা Unban করতে ইউজারের ID সেন্ড করুন:")

        elif act == "toggle_fraud":
            with db_lock:
                data = load_db()
                data["anti_fraud_enabled"] = not data.get("anti_fraud_enabled", True)
                save_db(data)
                st = "ON ✅" if data["anti_fraud_enabled"] else "OFF 🔴"
            bot.send_message(call.message.chat.id, f"🛡️ Anti-Fraud Guard: {st}")

        elif act == "broadcast_menu":
            markup = InlineKeyboardMarkup(row_width=1)
            markup.add(
                make_inline_button("🖼️ Photo + Text + Button", callback_data="adm_bcast_rich", style="success"),
                make_inline_button("📢 Text Broadcast", callback_data="adm_bcast_text", style="primary"),
                make_inline_button("📌 Pin Broadcast", callback_data="adm_bcast_pin", style="primary")
            )
            bot.send_message(call.message.chat.id, "📢 <b>Smart Broadcast Panel:</b>", parse_mode="HTML", reply_markup=markup)

        elif act == "bcast_rich":
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["state"] = "adm_bcast_step_caption"
                d["users"][str(user_id)]["temp_data"]["bcast_draft"] = {}
                save_db(d)
            bot.send_message(
                call.message.chat.id,
                "📝 <b>ধাপ ২ (ক্যাপশন/লেখা):</b> ব্রডকাস্টের লেখা/ক্যাপশন লিখুন:\n<i>(HTML বা সাধারণ টেক্সট ব্যবহার করতে পারবেন)</i>",
                parse_mode="HTML"
            )

        elif act == "bcast_confirm_send":
            draft = user.get("temp_data", {}).get("bcast_draft", {})
            if not draft or not draft.get("caption"):
                bot.answer_callback_query(call.id, "❌ কোনো ব্রডকাস্ট ড্রাফট পাওয়া যায়নি!", show_alert=True)
                return
            photo_id = draft.get("photo_id")
            caption = draft.get("caption", "")
            markup = build_broadcast_markup(draft.get("buttons", ""))
            bot.edit_message_text("⏳ <b>ব্রডকাস্ট পাঠানো হচ্ছে...</b>", call.message.chat.id, call.message.message_id, parse_mode="HTML")
            succ, fail = 0, 0
            for uid in list(data.get("users", {}).keys()):
                try:
                    if photo_id:
                        bot.send_photo(int(uid), photo_id, caption=caption, parse_mode="HTML", reply_markup=markup)
                    else:
                        bot.send_message(int(uid), caption, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
                    succ += 1
                except Exception:
                    fail += 1
                time.sleep(0.05)
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["state"] = None
                d["users"][str(user_id)]["temp_data"].pop("bcast_draft", None)
                save_db(d)
            bot.send_message(call.message.chat.id, f"✅ <b>ব্রডকাস্ট সম্পন্ন!</b>\nসফল: <b>{succ}</b> | ব্যর্থ: <b>{fail}</b>", parse_mode="HTML")

        elif act == "bcast_cancel_send":
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["state"] = None
                d["users"][str(user_id)]["temp_data"].pop("bcast_draft", None)
                save_db(d)
            bot.edit_message_text("❌ ব্রডকাস্ট বাতিল করা হয়েছে।", call.message.chat.id, call.message.message_id)

        elif act in ["bcast_text", "bcast_pin"]:
            update_user(user_id, "state", f"adm_input_{act}")
            bot.send_message(call.message.chat.id, "ব্রডকাস্ট মেসেজটি সেন্ড করুন:")

        elif act == "add_bal":
            update_user(user_id, "state", "adm_add_bal_val")
            bot.send_message(call.message.chat.id, "লিখুন: `USER_ID AMOUNT`", parse_mode="Markdown")

        elif act == "cut_bal":
            update_user(user_id, "state", "adm_cut_bal_val")
            bot.send_message(call.message.chat.id, "লিখুন: `USER_ID AMOUNT`", parse_mode="Markdown")

        elif act == "stats":
            msg = (f"📊 <b>Live Analytics Dashboard</b>\n\n"
                   f"👥 Total Registered Users: {len(data['users'])}\n"
                   f"💸 Pending Withdrawals: {len(data['pending_withdraws'])}\n"
                   f"📥 Pending Task Proofs: {len(data['pending_proofs'])}\n"
                   f"🚫 Banned Users: {len(data['banned_users'])}")
            bot.send_message(call.message.chat.id, msg, parse_mode="HTML")

        elif act == "maint":
            with db_lock:
                data = load_db()
                data["maintenance_mode"] = not data["maintenance_mode"]
                save_db(data)
                st = "চালু (ON) 🔴" if data["maintenance_mode"] else "বন্ধ (OFF) 🟢"
            bot.send_message(call.message.chat.id, f"🔴 Maintenance Mode: {st}")

        elif act == "export":
            if os.path.exists(DATA_FILE):
                with open(DATA_FILE, "rb") as f:
                    bot.send_document(call.message.chat.id, f, caption="📁 Database JSON File")
            else:
                bot.send_message(call.message.chat.id, "❌ ডাটাবেস ফাইল পাওয়া যায়নি!")

        elif act == "add_cbtn":
            update_user(user_id, "state", "adm_add_cbtn_val")
            bot.send_message(call.message.chat.id, "নতুন বাটন ক্রিয়েট করতে লিখুন:\n`BUTTON_NAME | BUTTON_RESPONSE`", parse_mode="Markdown")

        elif act == "del_cbtn":
            cbtns = data.get("custom_buttons", {})
            if not cbtns:
                bot.send_message(call.message.chat.id, "❌ ডিলিট করার মতো কোনো কাস্টম বাটন নেই!")
            else:
                markup = InlineKeyboardMarkup(row_width=1)
                for btn_n in cbtns.keys():
                    markup.add(make_inline_button(f"🗑️ Delete: {btn_n}", callback_data=f"del_cbtn_{btn_n}", style="danger"))
                bot.send_message(call.message.chat.id, "🗑️ মুছে ফেলার বাটন সিলেক্ট করুন:", reply_markup=markup)

        elif act == "unlock_cond":
            update_user(user_id, "state", "adm_unlock_cond_val")
            bot.send_message(call.message.chat.id, "লক শর্ত সেট করতে লিখুন:\n`TASK_KEY REF_COUNT`\n(যেমন: task_earn 2)", parse_mode="Markdown")

        elif act == "set_prizes":
            update_user(user_id, "state", "adm_set_prizes_val")
            bot.send_message(call.message.chat.id, "লিখুন: `PRIZE_1 PRIZE_2 PRIZE_3`", parse_mode="Markdown")

        elif act == "edit_texts":
            update_user(user_id, "state", "adm_edit_texts_val")
            bot.send_message(call.message.chat.id, "টেক্সট টাইপ সিলেক্ট করে লিখুন:\n`TYPE TEXT`\n(Types: welcome, refer_rules, help_text)", parse_mode="Markdown")

        elif act == "set_daily_range":
            update_user(user_id, "state", "adm_set_daily_range_val")
            bot.send_message(call.message.chat.id, "ডেইলি বোনাসের পরিমাণ লিখুন:")

        elif act == "auto_pay":
            update_user(user_id, "state", "adm_auto_pay_val")
            bot.send_message(call.message.chat.id, "Auto Payment API Key দিন:")

        elif act == "pay_channel":
            update_user(user_id, "state", "adm_pay_ch_val")
            bot.send_message(call.message.chat.id, "পেমেন্ট প্রুফ চ্যানেলের ইউজারনেম লিখুন (যেমন `@my_proofs`):")

        elif act == "del_task":
            update_user(user_id, "state", "adm_del_task_val")
            bot.send_message(call.message.chat.id, "যে টাস্ক ডিলিট করতে চান তার কী লিখুন (shortlink / captcha / micro_task / survey / watch_ads):")

        elif act == "inspect_user":
            update_user(user_id, "state", "adm_inspect_user_val")
            bot.send_message(call.message.chat.id, "🔍 ইউজারের <b>User ID</b> অথবা <b>@username</b> লিখুন:", parse_mode="HTML")

        elif act == "bulk_bonus_menu":
            markup = InlineKeyboardMarkup(row_width=1)
            markup.add(
                make_inline_button("➕ Bulk Bonus (All Users)", callback_data="adm_bulk_add_all", style="success"),
                make_inline_button("🎯 Bulk Bonus (Min Ref)", callback_data="adm_bulk_add_ref", style="success"),
                make_inline_button("🔄 Reset Campaign Bonus", callback_data="adm_bulk_reset_camp", style="danger")
            )
            bot.send_message(call.message.chat.id, "🎁 <b>Bulk Balance / Bonus Control:</b>", parse_mode="HTML", reply_markup=markup)

        elif act == "bulk_add_all":
            update_user(user_id, "state", "adm_bulk_add_all_val")
            bot.send_message(call.message.chat.id, "সব ইউজারকে বোনাস দিতে পরিমাণ লিখুন (যেমন `0.50`):")

        elif act == "bulk_add_ref":
            update_user(user_id, "state", "adm_bulk_add_ref_val")
            bot.send_message(call.message.chat.id, "লিখুন: `MIN_REF BONUS_AMOUNT` (যেমন `3 1.00`)", parse_mode="Markdown")

        elif act == "bulk_reset_camp":
            with db_lock:
                d = load_db()
                camp_map = d.get("campaign_bonus_total", {})
                for uid_k, amt_c in camp_map.items():
                    if uid_k in d["users"]:
                        d["users"][uid_k]["balance"] = max(0.0, d["users"][uid_k]["balance"] - float(amt_c))
                        add_transaction(uid_k, "campaign_reset", -float(amt_c), "Campaign bonus reset by Admin")
                d["campaign_bonus_total"] = {}
                save_db(d)
            bot.send_message(call.message.chat.id, "✅ ক্যাম্পেইন বোনাস রিসেট করা হয়েছে!")

        elif act == "refer_tree":
            update_user(user_id, "state", "adm_refer_tree_val")
            bot.send_message(call.message.chat.id, "🌳 রেফার লিস্ট ও ফ্ল্যাগড রেফার দেখতে ইউজারের <b>User ID</b> লিখুন:", parse_mode="HTML")

        elif act == "wd_mode_menu":
            curr_mode = data.get("withdraw_mode", "manual")
            curr_lim = data.get("auto_withdraw_limit", 20.0)
            markup = InlineKeyboardMarkup(row_width=1)
            markup.add(
                make_inline_button("✋ Manual Approval Mode", callback_data="adm_wd_set_manual", style="primary"),
                make_inline_button(f"⚡ Auto-Approve Under {curr_lim} BDT", callback_data="adm_wd_set_auto", style="success"),
                make_inline_button("⏸️ Pause / Resume Withdraw", callback_data="adm_wd_toggle_pause", style="danger")
            )
            bot.send_message(call.message.chat.id, f"⚙️ <b>Withdraw Mode:</b> <code>{curr_mode}</code> | <b>Auto Limit:</b> <code>{curr_lim} টাকা</code>", parse_mode="HTML", reply_markup=markup)

        elif act == "wd_set_manual":
            with db_lock:
                d = load_db()
                d["withdraw_mode"] = "manual"
                save_db(d)
            bot.send_message(call.message.chat.id, "✅ Withdraw Mode সেট করা হয়েছে: <b>Manual Approval</b>", parse_mode="HTML")

        elif act == "wd_set_auto":
            update_user(user_id, "state", "adm_wd_auto_limit_val")
            bot.send_message(call.message.chat.id, "অটো-অ্যাপ্রুভ সর্বোচ্চ লিমিট (টাকায়) লিখুন (যেমন `25`):")

        elif act == "wd_toggle_pause":
            with db_lock:
                d = load_db()
                d["withdraw_mode"] = "manual" if d.get("withdraw_mode") == "paused" else "paused"
                st_m = d["withdraw_mode"]
                save_db(d)
            bot.send_message(call.message.chat.id, f"✅ Withdraw Mode now: <b>{st_m}</b>", parse_mode="HTML")

        elif act == "receipt_cfg":
            r_st = data.get("receipt_style", "vip")
            r_mk = data.get("receipt_masking", True)
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                make_inline_button("Style: VIP", callback_data="adm_rc_st_vip", style="success"),
                make_inline_button("Style: Gold", callback_data="adm_rc_st_gold", style="primary"),
                make_inline_button("Style: Slip", callback_data="adm_rc_st_slip", style="primary"),
                make_inline_button(f"Masking: {'ON ✅' if r_mk else 'OFF ❌'}", callback_data="adm_rc_toggle_mask", style="danger")
            )
            bot.send_message(call.message.chat.id, f"🧾 <b>Receipt Config:</b> Style=<code>{r_st}</code> | Masking=<code>{r_mk}</code>", parse_mode="HTML", reply_markup=markup)

        elif act in ["rc_st_vip", "rc_st_gold", "rc_st_slip"]:
            chosen_st = act.replace("rc_st_", "")
            with db_lock:
                d = load_db()
                d["receipt_style"] = chosen_st
                save_db(d)
            bot.send_message(call.message.chat.id, f"✅ Receipt Style সেট করা হয়েছে: <b>{chosen_st}</b>", parse_mode="HTML")

        elif act == "rc_toggle_mask":
            with db_lock:
                d = load_db()
                d["receipt_masking"] = not d.get("receipt_masking", True)
                mk_s = d["receipt_masking"]
                save_db(d)
            bot.send_message(call.message.chat.id, f"✅ Number/ID Masking: <b>{'ON' if mk_s else 'OFF'}</b>", parse_mode="HTML")

        elif act == "export_wd_report":
            withs = data.get("pending_withdraws", {})
            if not withs:
                bot.send_message(call.message.chat.id, "❌ কোনো উইথড্র রেকর্ড পাওয়া যায়নি!")
                return
            report_lines = ["📄 WITHDRAWAL REPORT\n" + "=" * 28]
            for wk, it in withs.items():
                report_lines.append(
                    f"ID: {wk} | Status: {it.get('status', 'pending')} | User: {it.get('user_id')} | "
                    f"Method: {it.get('method', '')} | Number: {it.get('wallet')} | Amount: {float(it.get('gross_amount', it.get('amount', 0.0))):.2f}"
                )
            rep_txt = "\n".join(report_lines)
            if len(rep_txt) <= 3800:
                bot.send_message(call.message.chat.id, f"<code>{rep_txt}</code>", parse_mode="HTML")
            else:
                buf = io.BytesIO(rep_txt.encode("utf-8"))
                buf.name = "withdraw_report.txt"
                bot.send_document(call.message.chat.id, buf, caption="📄 Withdrawal Report")

        elif act == "set_promo":
            update_user(user_id, "state", "adm_set_promo_val")
            bot.send_message(
                call.message.chat.id,
                "🎟️ প্রোমো কোড সেট করতে লিখুন:\n`CODE RATE LIMIT EXPIRY_HOURS`\n(যেমন: `BDT50 1.50 100 24`)",
                parse_mode="Markdown"
            )

        elif act == "task_toggle_menu":
            t_map = data.get("tasks", {})
            markup = InlineKeyboardMarkup(row_width=1)
            for tk, tv in t_map.items():
                en_flag = tv.get("enabled", True)
                status_lbl = "ON 🟢" if en_flag else "OFF 🔴"
                markup.add(make_inline_button(f"{tk}: {status_lbl}", callback_data=f"adm_ttog_{tk}", style="primary"))
            markup.add(make_inline_button("🔄 Reset All Today's Task Counts", callback_data="adm_reset_today_tasks", style="danger"))
            bot.send_message(call.message.chat.id, "🎛️ <b>Task Enable/Disable & Daily Limit Reset:</b>", parse_mode="HTML", reply_markup=markup)

        elif act == "reset_today_tasks":
            today_s = get_dhaka_today_str()
            with db_lock:
                d = load_db()
                for uk in d.get("users", {}):
                    d["users"][uk].setdefault("daily_task_counts", {})[today_s] = {}
                save_db(d)
            bot.send_message(call.message.chat.id, "✅ আজকের সব ইউজারের ডেইলি টাস্ক কাউন্ট রিসেট করা হয়েছে!")

        elif act == "force_lb_now":
            with db_lock:
                d = load_db()
                winners = execute_leaderboard_payout(d, manual_trigger=True)
                save_db(d)
            summary_txt = "\n".join(winners) if winners else "কোনো যোগ্য বিজয়ী ছিল না (রেফার ০)।"
            bot.send_message(call.message.chat.id, f"🏆 <b>Leaderboard Payout & Reset Completed!</b>\n\n{summary_txt}", parse_mode="HTML")

        elif act == "restart":
            bot.send_message(call.message.chat.id, "🔄 <b>Bot Server Process Restarting...</b>", parse_mode="HTML")
            os.execl(sys.executable, sys.executable, *sys.argv)

    elif call.data.startswith("adm_ttog_") and int(user_id) == ADMIN_ID:
        tk = call.data.replace("adm_ttog_", "")
        with db_lock:
            d = load_db()
            if tk in d.get("tasks", {}):
                curr_e = d["tasks"][tk].get("enabled", True)
                d["tasks"][tk]["enabled"] = not curr_e
                new_s = "ON 🟢" if d["tasks"][tk]["enabled"] else "OFF 🔴"
                save_db(d)
                bot.answer_callback_query(call.id, f"{tk} -> {new_s}", show_alert=True)

    elif call.data.startswith("del_cbtn_") and int(user_id) == ADMIN_ID:
        btn_n = call.data.replace("del_cbtn_", "")
        with db_lock:
            data = load_db()
            if btn_n in data.get("custom_buttons", {}):
                del data["custom_buttons"][btn_n]
                save_db(data)
                bot.answer_callback_query(call.id, f"✅ '{btn_n}' মুছে ফেলা হয়েছে!", show_alert=True)
                try:
                    bot.delete_message(call.message.chat.id, call.message.message_id)
                except Exception as e:
                    pass

    elif call.data.startswith("appr_proof_") or call.data.startswith("rej_proof_"):
        if int(user_id) != ADMIN_ID:
            return
        act = "appr" if call.data.startswith("appr_proof_") else "rej"
        p_key = call.data.replace("appr_proof_", "").replace("rej_proof_", "")
        with db_lock:
            data = load_db()
            proofs = data.get("pending_proofs", {})
            if p_key in proofs:
                item = proofs[p_key]
                u_id = str(item["user_id"])
                if act == "appr":
                    data["users"][u_id]["balance"] += item["rate"]
                    data["users"][u_id]["completed_tasks"] += 1
                    data["users"][u_id]["pending_tasks"] = max(0, data["users"][u_id]["pending_tasks"] - 1)
                    add_transaction(u_id, "task_reward", item["rate"], f"Task Proof Approved: {item['task_name']}")
                    bot.edit_message_caption(f"✅ Approved! {item['rate']} টাকা added.", call.message.chat.id, call.message.message_id)
                    try:
                        bot.send_message(u_id, f"🎉 আপনার টাস্ক প্রুফ এপ্রুভ হয়েছে! <b>{item['rate']} টাকা</b> ব্যালেন্সে যোগ করা হয়েছে।", parse_mode="HTML")
                    except Exception as e:
                        pass
                else:
                    data["users"][u_id]["rejected_tasks"] += 1
                    data["users"][u_id]["pending_tasks"] = max(0, data["users"][u_id]["pending_tasks"] - 1)
                    bot.edit_message_caption("❌ Task Proof Rejected!", call.message.chat.id, call.message.message_id)
                    try:
                        bot.send_message(u_id, "❌ আপনার জমা দেওয়া টাস্ক প্রুফটি বাতিল করা হয়েছে।", parse_mode="HTML")
                    except Exception as e:
                        pass
                del data["pending_proofs"][p_key]
                save_db(data)

    elif call.data.startswith("appr_with_") or call.data.startswith("rej_with_"):
        if int(user_id) != ADMIN_ID:
            return
        act = "appr" if call.data.startswith("appr_with_") else "rej"
        w_key = call.data.replace("appr_with_", "").replace("rej_with_", "")
        with db_lock:
            data = load_db()
            withs = data.get("pending_withdraws", {})
            if w_key in withs:
                item = withs[w_key]
                if item.get("status") != "pending":
                    bot.answer_callback_query(call.id, "⚠️ রিকোয়েস্টটি ইতিপূর্বে প্রোসেস করা হয়েছে!", show_alert=True)
                    return

                u_id = str(item["user_id"])
                gross_amt = item.get("gross_amount", item["amount"])
                method = item.get("method", "বিকাশ/নগদ")
                u_name = data.get("users", {}).get(u_id, {}).get("name", "User")

                if act == "appr":
                    item["status"] = "approved"
                    data["users"][u_id]["total_withdraw"] += gross_amt
                    bot.edit_message_text(f"✅ Withdrawal Paid ({gross_amt} টাকা) to {item['wallet']} ({method})", call.message.chat.id, call.message.message_id)
                    try:
                        bot.send_message(u_id, f"🎉 আপনার <b>{gross_amt:.2f} টাকা</b> ({method}) উইথড্র সফলভাবে পেমেন্ট করা হয়েছে!", parse_mode="HTML")
                    except Exception as e:
                        pass

                    pay_ch = data.get("payment_proof_channel", "")
                    if pay_ch:
                        send_channel_payment_receipt(
                            channel_username=pay_ch,
                            user_id=u_id,
                            user_name=u_name,
                            method=method,
                            wallet=item["wallet"],
                            amount=gross_amt,
                            receipt_id=w_key.upper()
                        )
                else:
                    item["status"] = "rejected"
                    data["users"][u_id]["balance"] += gross_amt
                    add_transaction(u_id, "withdraw_refund", gross_amt, f"Withdrawal Refund for Request {w_key}")
                    bot.edit_message_text("❌ Withdrawal Rejected & Refunded!", call.message.chat.id, call.message.message_id)
                    try:
                        bot.send_message(u_id, f"❌ আপনার <b>{gross_amt:.2f} টাকা</b> উইথড্র বাতিল করা হয়েছে এবং ব্যালেন্স রিফান্ড করা হয়েছে।", parse_mode="HTML")
                    except Exception as e:
                        pass
                save_db(data)

# ============================================
# --- MAIN MESSAGE ROUTER ---
# ============================================
@bot.message_handler(func=lambda message: True, content_types=['text', 'photo'])
def handle_text_messages(message):
    user_id = message.from_user.id
    data = load_db()

    if data.get("maintenance_mode") and int(user_id) != ADMIN_ID:
        bot.send_message(message.chat.id, "🔴 <b>বট বর্তমানে মেইনটেন্যান্স মোডে আছে।</b>", parse_mode="HTML")
        return

    if str(user_id) in data.get("banned_users", []):
        bot.send_message(message.chat.id, "⛔ আপনি ব্লকড আছেন।")
        return

    user = get_user(user_id, message.from_user.first_name, message.from_user.username or "")
    state = user.get("state")

    # Captcha Code Verification Flow
    if state == "verify_captcha_code":
        c_ans = user.get("temp_data", {}).get("captcha_ans", "")
        if message.text and message.text.strip().upper() == c_ans.upper():
            update_user(user_id, "state", None)
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["temp_data"]["captcha_ans"] = None
                save_db(d)

            left = check_force_join(user_id)
            if left:
                msg = f"👋 <b>Welcome to {BOT_NAME}!</b>\n\nবটটি ব্যবহার করতে নিচের চ্যানেলগুলোতে জয়েন করুন এবং <b>Verify Now</b> বাটনে ক্লিক করুন:"
                bot.send_message(message.chat.id, msg, parse_mode="HTML", reply_markup=get_force_join_markup(left))
            else:
                bot.send_message(message.chat.id, "✅ <b>ক্যাপচা সফল হয়েছে!</b>", parse_mode="HTML", reply_markup=get_main_menu(user_id))
        else:
            bot.send_message(message.chat.id, "❌ <b>ভুল ক্যাপচা কোড!</b> পুনরায় চেষ্টা করতে /start চাপুন।", parse_mode="HTML")
        return

    # Real-time Enforcement Check
    left = check_force_join(user_id)
    if left and int(user_id) != ADMIN_ID:
        bot.send_message(message.chat.id, "⚠️ <b>আপনি আমাদের চ্যানেল থেকে লিভ নিয়েছেন! কাজ চালিয়ে যেতে আবার জয়েন করুন:</b>", parse_mode="HTML", reply_markup=get_force_join_markup(left))
        return

    txt = message.text.strip() if message.text else ""

    # Clear lingering support state if standard menu item pressed
    if txt in [TXT_WALLET, TXT_REFER, TXT_DAILY_BONUS, TXT_MY_WORKS, TXT_WITHDRAW, TXT_LEADERBOARD, TXT_ADMIN, "🔙 Back"]:
        if state == "user_submit_support_ticket":
            update_user(user_id, "state", None)
            state = None

    # Captcha Earning Handler
    if state == "user_solving_earning_captcha":
        ans = user.get("temp_data", {}).get("earn_captcha_ans", "")
        if txt.upper() == ans.upper():
            c_rate = data["tasks"]["captcha"]["rate"]
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["balance"] += c_rate
                today_str = get_dhaka_today_str()
                counts = d["users"][str(user_id)]["daily_task_counts"].get(today_str, {})
                counts["captcha"] = counts.get("captcha", 0) + 1
                d["users"][str(user_id)]["daily_task_counts"][today_str] = counts
                save_db(d)
                add_transaction(user_id, "captcha_earn", c_rate, "Solved Captcha Earn")
            update_user(user_id, "state", None)
            bot.send_message(message.chat.id, f"✅ <b>সঠিক ক্যাপচা!</b> আপনার ওয়ালেটে <b>{c_rate} টাকা</b> যোগ করা হয়েছে।", parse_mode="HTML", reply_markup=get_main_menu(user_id))
        else:
            update_user(user_id, "state", None)
            bot.send_message(message.chat.id, "❌ <b>ভুল কোড!</b> পুনরায় চেষ্টার জন্য বাটন প্রেস করুন।", parse_mode="HTML", reply_markup=get_main_menu(user_id))
        return

    # Promo Code Redeem Handler
    if state == "user_redeem_promo_code":
        code_in = txt.upper()
        with db_lock:
            d = load_db()
            promos = d.get("promo_codes", {})
            p_info = promos.get(code_in)
            if not p_info:
                update_user(user_id, "state", None)
                bot.send_message(message.chat.id, "❌ <b>ভুল বা অকার্যকর প্রোমো কোড!</b>", parse_mode="HTML", reply_markup=get_my_works_menu())
                return
            if time.time() > p_info.get("expires_at", 0):
                update_user(user_id, "state", None)
                bot.send_message(message.chat.id, "⌛ <b>এই প্রোমো কোডের মেয়াদ শেষ হয়ে গেছে!</b>", parse_mode="HTML", reply_markup=get_my_works_menu())
                return
            if len(p_info.get("redeemed_by", [])) >= p_info.get("limit", 0):
                update_user(user_id, "state", None)
                bot.send_message(message.chat.id, "❌ <b>এই প্রোমো কোডের রিডিম লিমিট শেষ হয়ে গেছে!</b>", parse_mode="HTML", reply_markup=get_my_works_menu())
                return
            if str(user_id) in p_info.get("redeemed_by", []) or code_in in d["users"][str(user_id)].get("redeemed_promos", []):
                update_user(user_id, "state", None)
                bot.send_message(message.chat.id, "⚠️ <b>আপনি ইতিমধ্যেই এই প্রোমো কোডটি ব্যবহার করেছেন!</b>", parse_mode="HTML", reply_markup=get_my_works_menu())
                return

            p_rate = float(p_info.get("rate", 0.0))
            d["users"][str(user_id)]["balance"] += p_rate
            d["users"][str(user_id)].setdefault("redeemed_promos", []).append(code_in)
            p_info.setdefault("redeemed_by", []).append(str(user_id))
            d["users"][str(user_id)]["state"] = None
            save_db(d)
            add_transaction(user_id, "promo_code", p_rate, f"Redeemed Promo Code {code_in}")

        bot.send_message(message.chat.id, f"🎉 <b>অভিনন্দন!</b> <code>{code_in}</code> কোড রিডিম করে <b>{p_rate:.2f} টাকা</b> বোনাস পেয়েছেন!", parse_mode="HTML", reply_markup=get_my_works_menu())
        return

    # ==================== USER FLOW STATES ====================
    if state == "enter_bdt_wallet":
        if len(txt) < 10 or not re.match(r'^[0-9]+$', txt):
            bot.send_message(message.chat.id, "❌ ইনভ্যালিড নম্বর! সঠিক বিকাশ/নগদ নম্বর সেন্ড করুন:")
            return
        update_user(user_id, "state", "enter_bdt_amount")
        with db_lock:
            data = load_db()
            data["users"][str(user_id)]["temp_data"]["wallet"] = txt
            save_db(data)
        bot.send_message(message.chat.id, "💵 <b>আপনার উইথড্র টাকার পরিমাণ লিখুন:</b>", parse_mode="HTML")
        return

    elif state == "enter_bdt_amount":
        try:
            amt = float(txt)
            min_w = data.get("min_withdraw", 5.0)
            fee = data.get("withdraw_fee_percent", 1.0)
            fee_amt = amt * (fee / 100.0)
            net_amt = amt - fee_amt

            if amt < min_w or amt > user["balance"]:
                bot.send_message(message.chat.id, f"❌ ইনভ্যালিড পরিমাণ! আপনার ব্যালেন্স: {user['balance']:.2f} টাকা")
                return

            msg_proc = bot.send_message(message.chat.id, "⏳ <b>দয়া করে অপেক্ষা করুন উইথড্র রিকোয়েস্ট পাঠানো হচ্ছে…!</b>", parse_mode="HTML")
            time.sleep(1)
            try:
                bot.delete_message(message.chat.id, msg_proc.message_id)
            except Exception as e:
                pass

            wallet = user["temp_data"].get("wallet", "")
            method = user["temp_data"].get("method", "বিকাশ")
            wd_mode = data.get("withdraw_mode", "manual")
            auto_lim = float(data.get("auto_withdraw_limit", 20.0))
            is_auto_approved = (wd_mode == "auto" and amt <= auto_lim and not data.get("anti_fraud_enabled", True) or (wd_mode == "auto" and amt <= auto_lim and user.get("rejected_tasks", 0) < 3))

            w_key = f"w_{user_id}_{int(time.time())}"
            with db_lock:
                data = load_db()
                data["users"][str(user_id)]["balance"] -= amt
                if is_auto_approved:
                    data["users"][str(user_id)]["total_withdraw"] += amt
                    data["pending_withdraws"][w_key] = {
                        "user_id": user_id,
                        "method": method,
                        "wallet": wallet,
                        "gross_amount": amt,
                        "fee_amount": fee_amt,
                        "net_amount": net_amt,
                        "amount": net_amt,
                        "status": "approved",
                        "time": time.strftime("%Y-%m-%d %H:%M:%S")
                    }
                    add_transaction(user_id, "withdraw_auto_paid", -amt, f"Auto withdrawal {w_key}")
                else:
                    data["pending_withdraws"][w_key] = {
                        "user_id": user_id,
                        "method": method,
                        "wallet": wallet,
                        "gross_amount": amt,
                        "fee_amount": fee_amt,
                        "net_amount": net_amt,
                        "amount": net_amt,
                        "status": "pending",
                        "time": time.strftime("%Y-%m-%d %H:%M:%S")
                    }
                    add_transaction(user_id, "withdraw_pending", -amt, f"Withdrawal request {w_key}")
                save_db(data)

            update_user(user_id, "state", None)

            if is_auto_approved:
                pay_ch = data.get("payment_proof_channel", "")
                if pay_ch:
                    send_channel_payment_receipt(
                        channel_username=pay_ch,
                        user_id=user_id,
                        user_name=user.get("name", "User"),
                        method=method,
                        wallet=wallet,
                        amount=amt,
                        receipt_id=w_key.upper()
                    )
                bot.send_message(message.chat.id, f"✅ <b>আপনার {amt:.2f} টাকা ({method}) উইথড্র অটোমেটিক সাকসেস হয়েছে!</b>", parse_mode="HTML", reply_markup=get_main_menu(user_id))
                return

            # Notify Admin
            try:
                adm_msg = (f"📥 <b>NEW WITHDRAWAL REQUEST!</b>\n\n"
                           f"ID: <code>{w_key}</code>\n"
                           f"User ID: <code>{user_id}</code>\n"
                           f"Name: {user['name']}\n"
                           f"Method: <b>{method}</b>\n"
                           f"Number: <code>{wallet}</code>\n"
                           f"Gross: <b>{amt:.2f} টাকা</b>\n"
                           f"Fee ({fee}%): <b>{fee_amt:.2f} টাকা</b>\n"
                           f"Net: <b>{net_amt:.2f} টাকা</b>")
                markup = InlineKeyboardMarkup(row_width=2)
                markup.add(
                    make_inline_button("✅ Approve", callback_data=f"appr_with_{w_key}", style="success"),
                    make_inline_button("❌ Reject", callback_data=f"rej_with_{w_key}", style="danger")
                )
                bot.send_message(ADMIN_ID, adm_msg, parse_mode="HTML", reply_markup=markup)
            except Exception as e:
                logging.error(f"Failed to notify admin about withdrawal: {e}")

            bot.send_message(message.chat.id, "✅ <b>আপনার উইথড্র ব্যালেন্স ১২-২৪ ঘন্টার মধ্যে পেয়ে যাবেন।</b>", parse_mode="HTML", reply_markup=get_main_menu(user_id))
            return
        except ValueError:
            bot.send_message(message.chat.id, "❌ সঠিক সংখ্যা লিখুন:")
            return

    elif state == "user_submit_support_ticket":
        update_user(user_id, "state", None)
        try:
            bot.send_message(ADMIN_ID, f"📩 <b>New Support Ticket!</b>\nUser: <code>{user_id}</code> (@{user.get('username')})\nMessage: {txt}", parse_mode="HTML")
        except Exception as e:
            pass
        bot.send_message(message.chat.id, "✅ <b>আপনার সাপোর্ট টিকিট এডমিনের কাছে পাঠানো হয়েছে!</b>", parse_mode="HTML", reply_markup=get_main_menu(user_id))
        return

    elif state == "submit_micro_task_ss" and message.photo:
        photo_id = message.photo[-1].file_id
        p_key = f"proof_{user_id}_{int(time.time())}"
        with db_lock:
            data = load_db()
            data["pending_proofs"][p_key] = {
                "user_id": user_id,
                "photo": photo_id,
                "task_name": "Micro Task Proof",
                "rate": data["tasks"]["micro_task"]["rate"]
            }
            data["users"][str(user_id)]["pending_tasks"] += 1
            save_db(data)
        update_user(user_id, "state", None)
        bot.send_message(message.chat.id, "✅ <b>আপনার প্রুফ স্ক্রিনশট জমা নেওয়া হয়েছে! এডমিন চেক করে বোনাস যুক্ত করবে।</b>", parse_mode="HTML", reply_markup=get_main_menu(user_id))
        return

    # ==================== ADMIN INPUT STATES ====================
    if int(user_id) == ADMIN_ID and state:
        if state == "adm_bcast_step_caption":
            if not txt:
                bot.send_message(message.chat.id, "❌ দয়া করে ব্রডকাস্টের ক্যাপশন/লেখা লিখুন:")
                return
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["temp_data"].setdefault("bcast_draft", {})["caption"] = txt
                d["users"][str(user_id)]["state"] = "adm_bcast_step_photo"
                save_db(d)
            bot.send_message(
                message.chat.id,
                "🖼️ <b>ফটো সেন্ড করুন:</b> ব্রডকাস্টের জন্য ছবি পাঠান (ছবি না চাইলে <code>skip</code> লিখুন):",
                parse_mode="HTML"
            )
            return

        elif state == "adm_bcast_step_photo":
            photo_id = message.photo[-1].file_id if message.photo else None
            if not photo_id and txt.lower() != "skip":
                bot.send_message(message.chat.id, "❌ দয়া করে একটি <b>ফটো</b> পাঠান অথবা <code>skip</code> লিখুন:", parse_mode="HTML")
                return
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["temp_data"].setdefault("bcast_draft", {})["photo_id"] = photo_id
                d["users"][str(user_id)]["state"] = "adm_bcast_step_buttons"
                save_db(d)
            bot.send_message(
                message.chat.id,
                "🔘 <b>ধাপ ৩ (ইনলাইন বাটন সেট করা):</b> প্রতি লাইনে একটি করে বাটন লিখুন:\n<code>বাটনের নাম | https://লিংক</code>\n<i>(বাটন না চাইলে <code>skip</code> লিখুন)</i>",
                parse_mode="HTML"
            )
            return

        elif state == "adm_bcast_step_buttons":
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["temp_data"].setdefault("bcast_draft", {})["buttons"] = txt
                d["users"][str(user_id)]["state"] = None
                draft = d["users"][str(user_id)]["temp_data"]["bcast_draft"]
                save_db(d)

            preview_markup = build_broadcast_markup(txt)
            photo_id = draft.get("photo_id")
            caption = draft.get("caption", "")

            try:
                if photo_id:
                    bot.send_photo(message.chat.id, photo_id, caption=caption, parse_mode="HTML", reply_markup=preview_markup)
                else:
                    bot.send_message(message.chat.id, caption, parse_mode="HTML", reply_markup=preview_markup, disable_web_page_preview=True)
            except Exception as e:
                bot.send_message(message.chat.id, f"⚠️ প্রিভিউ এরর: {e}")
                return

            confirm_kb = InlineKeyboardMarkup(row_width=2)
            confirm_kb.add(
                make_inline_button("✅ Confirm & Send Now", callback_data="adm_bcast_confirm_send", style="success"),
                make_inline_button("❌ Cancel", callback_data="adm_bcast_cancel_send", style="danger")
            )
            bot.send_message(message.chat.id, "👆 <b>ধাপ ৪ (Preview & Confirm):</b> নিচের বাটনে চাপ দিয়ে কনফার্ম করুন:", parse_mode="HTML", reply_markup=confirm_kb)
            return

        elif state == "adm_inspect_user_val":
            query_q = txt.lstrip("@").strip().lower()
            found_uid = None
            found_u = None
            for uk, uv in data.get("users", {}).items():
                if uk.lower() == query_q or str(uv.get("username", "")).lower().lstrip("@") == query_q:
                    found_uid = uk
                    found_u = uv
                    break
            update_user(user_id, "state", None)
            if not found_u:
                bot.send_message(message.chat.id, "❌ ইউজার খুঁজে পাওয়া যায়নি!")
                return
            recent_txs = [t for t in data.get("transactions", []) if str(t.get("user_id")) == found_uid][-5:]
            tx_block = "\n".join([f"• {t.get('type')}: {float(t.get('amount', 0.0)):.2f} ({t.get('timestamp', '')})" for t in reversed(recent_txs)]) or "নেই"
            last_act_str = datetime.fromtimestamp(found_u.get("last_active", 0)).strftime("%Y-%m-%d %H:%M:%S") if found_u.get("last_active") else "N/A"
            info_msg = (
                f"🔍 <b>User Inspector:</b> <code>{found_uid}</code>\n"
                f"🏷️ নাম: <b>{found_u.get('name')}</b> (@{found_u.get('username', '')})\n"
                f"💰 ব্যালেন্স: <b>{found_u.get('balance', 0.0):.2f} টাকা</b>\n"
                f"👥 মোট রেফার: <b>{found_u.get('referrals', 0)} জন</b>\n"
                f"🔗 Referred By: <code>{found_u.get('referred_by')}</code>\n"
                f"✅ কমপ্লিট টাস্ক: <b>{found_u.get('completed_tasks', 0)}</b> | ❌ রিজেক্ট টাস্ক: <b>{found_u.get('rejected_tasks', 0)}</b>\n"
                f"🕒 লাস্ট অ্যাক্টিভ: <code>{last_act_str}</code>\n\n"
                f"📜 <b>সাম্প্রতিক লেনদেন:</b>\n{tx_block}"
            )
            bot.send_message(message.chat.id, info_msg, parse_mode="HTML")
            return

        elif state == "adm_bulk_add_all_val":
            try:
                b_val = float(txt)
                with db_lock:
                    d = load_db()
                    for uk in d.get("users", {}):
                        d["users"][uk]["balance"] += b_val
                        d.setdefault("campaign_bonus_total", {})[uk] = d.get("campaign_bonus_total", {}).get(uk, 0.0) + b_val
                        add_transaction(uk, "bulk_bonus", b_val, "Bulk bonus to all users")
                    save_db(d)
                bot.send_message(message.chat.id, f"✅ সব ইউজারকে <b>{b_val:.2f} টাকা</b> বোনাস দেওয়া হয়েছে!", parse_mode="HTML")
            except ValueError:
                bot.send_message(message.chat.id, "❌ সঠিক সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_bulk_add_ref_val":
            try:
                m_ref_s, b_val_s = txt.split()
                m_ref = int(m_ref_s)
                b_val = float(b_val_s)
                cnt_u = 0
                with db_lock:
                    d = load_db()
                    for uk, uv in d.get("users", {}).items():
                        if uv.get("referrals", 0) >= m_ref:
                            d["users"][uk]["balance"] += b_val
                            d.setdefault("campaign_bonus_total", {})[uk] = d.get("campaign_bonus_total", {}).get(uk, 0.0) + b_val
                            add_transaction(uk, "bulk_ref_bonus", b_val, f"Bulk bonus for >={m_ref} refs")
                            cnt_u += 1
                    save_db(d)
                bot.send_message(message.chat.id, f"✅ <b>{cnt_u}</b> জন ইউজারকে <b>{b_val:.2f} টাকা</b> বোনাস দেওয়া হয়েছে!", parse_mode="HTML")
            except Exception:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `MIN_REF BONUS_AMOUNT`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_refer_tree_val":
            u_q = txt.strip()
            u_obj = data.get("users", {}).get(u_q)
            update_user(user_id, "state", None)
            if not u_obj:
                bot.send_message(message.chat.id, "❌ ইউজার পাওয়া যায়নি!")
                return
            ref_l = u_obj.get("referral_list", [])
            fl_l = u_obj.get("flagged_referrals", [])
            ref_txt = "\n".join([f"• <code>{r.get('id')}</code> ({r.get('name')})" for r in ref_l[-15:]]) or "নেই"
            fl_txt = "\n".join([f"🚩 <code>{f.get('id')}</code> — {f.get('reason')}" for f in fl_l[-10:]]) or "নেই"
            bot.send_message(
                message.chat.id,
                f"🌳 <b>Referral Tree for</b> <code>{u_q}</code>\n\n<b>Verified Referrals ({len(ref_l)}):</b>\n{ref_txt}\n\n<b>Flagged Referrals ({len(fl_l)}):</b>\n{fl_txt}",
                parse_mode="HTML"
            )
            return

        elif state == "adm_wd_auto_limit_val":
            try:
                lim_v = float(txt)
                with db_lock:
                    d = load_db()
                    d["withdraw_mode"] = "auto"
                    d["auto_withdraw_limit"] = lim_v
                    save_db(d)
                bot.send_message(message.chat.id, f"✅ Auto-Withdraw চালু হয়েছে! লিমিট: <b>{lim_v:.2f} টাকা</b>", parse_mode="HTML")
            except ValueError:
                bot.send_message(message.chat.id, "❌ সঠিক সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_promo_val":
            try:
                p_code, p_rate_s, p_lim_s, p_exp_s = txt.split()
                code_up = p_code.strip().upper()
                p_rate = float(p_rate_s)
                p_lim = int(p_lim_s)
                p_exp_hrs = float(p_exp_s)
                with db_lock:
                    d = load_db()
                    d.setdefault("promo_codes", {})[code_up] = {
                        "rate": p_rate,
                        "limit": p_lim,
                        "expires_at": time.time() + (p_exp_hrs * 3600.0),
                        "redeemed_by": []
                    }
                    save_db(d)
                bot.send_message(message.chat.id, f"✅ Promo Code <code>{code_up}</code> সেট হয়েছে! Rate: <b>{p_rate:.2f} টাকা</b> | Limit: <b>{p_lim}</b> | Expiry: <b>{p_exp_hrs}h</b>", parse_mode="HTML")
            except Exception:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `CODE RATE LIMIT EXPIRY_HOURS`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_input_add_ch":
            if txt.startswith("@"):
                with db_lock:
                    data = load_db()
                    data["force_channels"].append(txt)
                    save_db(data)
                bot.send_message(message.chat.id, f"✅ চ্যানেল যুক্ত হয়েছে: {txt}")
            else:
                bot.send_message(message.chat.id, "❌ চ্যানেল `@` দিয়ে শুরু হতে হবে।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_input_rem_ch":
            with db_lock:
                data = load_db()
                if txt in data["force_channels"]:
                    data["force_channels"].remove(txt)
                    save_db(data)
                    bot.send_message(message.chat.id, f"🗑️ চ্যানেল রিমুভ হয়েছে: {txt}")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_ref_bonus_val":
            try:
                v = float(txt)
                with db_lock:
                    data = load_db()
                    data["ref_bonus_verify"] = v
                    save_db(data)
                bot.send_message(message.chat.id, f"✅ নতুন রেফার বোনাস: {v} টাকা")
            except:
                bot.send_message(message.chat.id, "❌ সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_min_w_val":
            try:
                v = float(txt)
                with db_lock:
                    data = load_db()
                    data["min_withdraw"] = v
                    save_db(data)
                bot.send_message(message.chat.id, f"✅ মিনিমাম উইথড্র: {v} টাকা")
            except:
                bot.send_message(message.chat.id, "❌ সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_fee_val":
            try:
                v = float(txt)
                with db_lock:
                    data = load_db()
                    data["withdraw_fee_percent"] = v
                    save_db(data)
                bot.send_message(message.chat.id, f"✅ উইথড্র ফি: {v}%")
            except:
                bot.send_message(message.chat.id, "❌ সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_shortlink_val":
            try:
                lnk, rate, lim, desc = txt.split(" ", 3)
                with db_lock:
                    data = load_db()
                    en_old = data["tasks"].get("shortlink", {}).get("enabled", True)
                    data["tasks"]["shortlink"] = {"link": lnk, "rate": float(rate), "limit": int(lim), "desc": desc, "enabled": en_old}
                    save_db(data)
                bot.send_message(message.chat.id, "✅ Shortlink Task Updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `LINK RATE LIMIT DESC`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_captcha_earn_val":
            try:
                rate, lim, desc = txt.split(" ", 2)
                with db_lock:
                    data = load_db()
                    en_old = data["tasks"].get("captcha", {}).get("enabled", True)
                    data["tasks"]["captcha"] = {"rate": float(rate), "limit": int(lim), "desc": desc, "enabled": en_old}
                    save_db(data)
                bot.send_message(message.chat.id, "✅ Captcha Task Updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `RATE LIMIT DESC`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_micro_val":
            try:
                lnk, rate, lim, req = txt.split(" ", 3)
                with db_lock:
                    data = load_db()
                    en_old = data["tasks"].get("micro_task", {}).get("enabled", True)
                    data["tasks"]["micro_task"] = {"link": lnk, "rate": float(rate), "limit": int(lim), "req": req, "desc": "Micro Task", "enabled": en_old}
                    save_db(data)
                bot.send_message(message.chat.id, "✅ Micro Task Updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `LINK RATE LIMIT REQ`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_survey_val":
            try:
                lnk, rate, desc = txt.split(" ", 2)
                with db_lock:
                    data = load_db()
                    en_old = data["tasks"].get("survey", {}).get("enabled", True)
                    data["tasks"]["survey"] = {"link": lnk, "rate": float(rate), "desc": desc, "enabled": en_old}
                    save_db(data)
                bot.send_message(message.chat.id, "✅ Survey & Apps Task Updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `LINK RATE DESC`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_ban_unban_val":
            u_target = txt.strip()
            if u_target == str(ADMIN_ID):
                bot.send_message(message.chat.id, "❌ আপনি নিজেকে ব্যান করতে পারবেন না!")
                update_user(user_id, "state", None)
                return
            with db_lock:
                data = load_db()
                if u_target in data["banned_users"]:
                    data["banned_users"].remove(u_target)
                    bot.send_message(message.chat.id, f"🟢 User {u_target} Unbanned!")
                else:
                    data["banned_users"].append(u_target)
                    bot.send_message(message.chat.id, f"⛔ User {u_target} Banned!")
                save_db(data)
            update_user(user_id, "state", None)
            return

        elif state in ["adm_input_bcast_text", "adm_input_bcast_pin"]:
            mode = "pin" if state == "adm_input_bcast_pin" else "text"
            succ, fail = 0, 0
            for uid in list(data["users"].keys()):
                try:
                    m = bot.send_message(int(uid), f"📢 <b>Broadcast Notice:</b>\n\n{txt}", parse_mode="HTML")
                    if mode == "pin":
                        try:
                            bot.pin_chat_message(int(uid), m.message_id)
                        except Exception as e:
                            pass
                    succ += 1
                except Exception as e:
                    fail += 1
                time.sleep(0.05)
            bot.send_message(message.chat.id, f"✅ Broadcast sent!\nSuccess: {succ}\nFailed/Blocked: {fail}")
            update_user(user_id, "state", None)
            return

        elif state == "adm_add_bal_val":
            try:
                u_target, amt = txt.split()
                v_amt = float(amt)
                with db_lock:
                    data = load_db()
                    if u_target in data["users"]:
                        data["users"][u_target]["balance"] += v_amt
                        add_transaction(u_target, "admin_add", v_amt, "Added balance by Admin")
                        save_db(data)
                        bot.send_message(message.chat.id, f"✅ Added {v_amt} টাকা to {u_target}")
                        try:
                            bot.send_message(int(u_target), f"🎉 Admin added {v_amt} টাকা to your balance!")
                        except Exception as e:
                            pass
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `USER_ID AMOUNT`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_cut_bal_val":
            try:
                u_target, amt = txt.split()
                v_amt = float(amt)
                with db_lock:
                    data = load_db()
                    if u_target in data["users"]:
                        data["users"][u_target]["balance"] = max(0.0, data["users"][u_target]["balance"] - v_amt)
                        add_transaction(u_target, "admin_cut", -v_amt, "Cut balance by Admin")
                        save_db(data)
                        bot.send_message(message.chat.id, f"✅ Cut {v_amt} টাকা from {u_target}")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `USER_ID AMOUNT`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_add_cbtn_val":
            parts = txt.split("|", 1)
            b_name = parts[0].strip()
            b_resp = parts[1].strip() if len(parts) > 1 else "Button clicked!"
            with db_lock:
                data = load_db()
                data["custom_buttons"][b_name] = b_resp
                save_db(data)
            bot.send_message(message.chat.id, f"✅ Custom button '{b_name}' added!", reply_markup=get_main_menu(user_id))
            update_user(user_id, "state", None)
            return

        elif state == "adm_unlock_cond_val":
            try:
                t_key, ref_c = txt.split()
                with db_lock:
                    data = load_db()
                    if t_key in data["unlock_conditions"]:
                        data["unlock_conditions"][t_key]["ref"] = int(ref_c)
                        save_db(data)
                        bot.send_message(message.chat.id, f"✅ Unlock condition for {t_key} set to {ref_c} refs!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `TASK_KEY REF_COUNT`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_prizes_val":
            try:
                p1, p2, p3 = txt.split()
                with db_lock:
                    data = load_db()
                    data["leaderboard_prizes"] = [float(p1), float(p2), float(p3)]
                    save_db(data)
                bot.send_message(message.chat.id, "✅ Leaderboard prizes updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `PRIZE_1 PRIZE_2 PRIZE_3`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_edit_texts_val":
            try:
                t_type, t_val = txt.split(" ", 1)
                with db_lock:
                    data = load_db()
                    if t_type in data["sys_texts"]:
                        data["sys_texts"][t_type] = t_val
                        save_db(data)
                        bot.send_message(message.chat.id, f"✅ Text '{t_type}' updated!")
            except:
                bot.send_message(message.chat.id, "❌ ফরম্যাট: `TYPE TEXT`", parse_mode="Markdown")
            update_user(user_id, "state", None)
            return

        elif state == "adm_set_daily_range_val":
            try:
                v = float(txt)
                with db_lock:
                    data = load_db()
                    data["daily_bonus_amount"] = v
                    save_db(data)
                bot.send_message(message.chat.id, f"✅ Daily Bonus set to {v} টাকা")
            except:
                bot.send_message(message.chat.id, "❌ সংখ্যা লিখুন।")
            update_user(user_id, "state", None)
            return

        elif state == "adm_auto_pay_val":
            with db_lock:
                data = load_db()
                data["auto_payment_api"] = txt.strip()
                save_db(data)
            bot.send_message(message.chat.id, "✅ Auto-Payment API Saved!")
            update_user(user_id, "state", None)
            return

        elif state == "adm_pay_ch_val":
            with db_lock:
                data = load_db()
                data["payment_proof_channel"] = txt.strip()
                save_db(data)
            bot.send_message(message.chat.id, f"✅ Payment Proof Channel set to {txt}")
            update_user(user_id, "state", None)
            return

        elif state == "adm_del_task_val":
            t_key = txt.strip()
            with db_lock:
                data = load_db()
                if t_key in data["tasks"]:
                    del data["tasks"][t_key]
                    save_db(data)
                    bot.send_message(message.chat.id, f"🗑️ Task '{t_key}' deleted!")
            update_user(user_id, "state", None)
            return

    # ==================== MAIN MENU COMMANDS ====================
    if txt == TXT_WALLET:
        msg = (f"👤 <b>Account Details Dashboard</b>\n\n"
               f"🏷️ নাম: <b>{user['name']}</b>\n"
               f"🆔 টেলিগ্রাম চ্যাট আইডি: <code>{user_id}</code>\n"
               f"💰 মোট ব্যালেন্স: <b>{user['balance']:.2f} টাকা</b>\n"
               f"👥 মোট রেফার: <b>{user['referrals']} জন</b>\n"
               f"📤 মোট উইথড্র: <b>{user['total_withdraw']:.2f} টাকা</b>\n"
               f"⏳ পেন্ডিং টাস্ক: <b>{user['pending_tasks']} টি</b>\n"
               f"❌ রিজেক্ট টাস্ক: <b>{user['rejected_tasks']} টি</b>")
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            make_inline_button("🔄 রিফ্রেশ করুন", callback_data="refresh_wallet", style="primary"),
            make_inline_button("📜 History", callback_data="view_tx_history", style="success")
        )
        bot.send_message(message.chat.id, msg, parse_mode="HTML", reply_markup=markup)

    elif txt == TXT_REFER:
        bot_uname = bot.get_me().username
        ref_link = f"https://t.me/{bot_uname}?start={user_id}"
        msg = (f"⚡ <b>Instant Referral Program</b>\n\n"
               f"👤 নাম: <b>{user['name']}</b>\n"
               f"👥 মোট রেফার: <b>{user['referrals']} জন</b>\n"
               f"🔗 রেফার লিংক:\n<code>{ref_link}</code>\n\n"
               f"📜 <b>রুলস:</b> {data['sys_texts']['refer_rules']}")

        markup = InlineKeyboardMarkup(row_width=2)
        share_tg = f"https://t.me/share/url?url={ref_link}&text=Join%20Bot%20and%20Earn!"
        share_wa = f"https://api.whatsapp.com/send?text=Join%20Bot%20and%20Earn:%20{ref_link}"
        markup.add(
            make_inline_button("📲 WhatsApp-শেয়ার", url=share_wa, style="success"),
            make_inline_button("✈️ Telegram-শেয়ার", url=share_tg, style="primary")
        )
        bot.send_message(message.chat.id, msg, parse_mode="HTML", reply_markup=markup)

    elif txt == TXT_DAILY_BONUS:
        markup = InlineKeyboardMarkup()
        markup.add(make_inline_button("🎁 Claim Daily Bonus", callback_data="claim_daily_bonus", style="success"))
        bot.send_message(message.chat.id, "🎁 <b>দৈনিক বোনাস ক্লেম করতে নিচের বাটনে চাপ দিন:</b>", parse_mode="HTML", reply_markup=markup)

    elif txt == TXT_MY_WORKS:
        bot.send_message(message.chat.id, "🛠️ <b>My Works Panel:</b>\n\nপছন্দের টাস্ক বেছে নিন:", parse_mode="HTML", reply_markup=get_my_works_menu())

    elif txt == "🎟️ 𝑷𝒓𝒐𝒎𝒐 𝑪𝒐𝒅𝒆":
        update_user(user_id, "state", "user_redeem_promo_code")
        bot.send_message(message.chat.id, "🎟️ <b>আপনার প্রোমো কোডটি লিখে পাঠান:</b>", parse_mode="HTML")

    elif txt == "🎯 𝑻𝒂𝒔𝒌 & 𝑬𝒂𝒓𝒏":
        if not data.get("tasks", {}).get("micro_task", {}).get("enabled", True):
            bot.send_message(message.chat.id, "⏸️ এই টাস্কটি বর্তমানে সাময়িকভাবে বন্ধ আছে।")
            return
        cond = data["unlock_conditions"].get("task_earn", {"ref": 0})
        if user.get("referrals", 0) < cond["ref"]:
            bot.send_message(message.chat.id, f"🔒 <b>এই কাজ থেকে আয় করতে অন্তত {cond['ref']} জন বন্ধুকে শেয়ার করুন।</b>", parse_mode="HTML")
        else:
            update_user(user_id, "state", "submit_micro_task_ss")
            bot.send_message(message.chat.id, f"🎯 <b>Micro Task:</b>\n{data['tasks']['micro_task']['desc']}\nLink: {data['tasks']['micro_task']['link']}\n\nকাজ শেষ করে নিচে প্রুফ স্ক্রিনশট পাঠান:", parse_mode="HTML")

    elif txt == "📺 𝑾𝒂𝒕𝒄𝒉 𝑨𝒅𝒔":
        if not data.get("tasks", {}).get("watch_ads", {}).get("enabled", True):
            bot.send_message(message.chat.id, "⏸️ এই টাস্কটি বর্তমানে সাময়িকভাবে বন্ধ আছে।")
            return
        cond = data["unlock_conditions"].get("watch_ads", {"ref": 0})
        if user.get("referrals", 0) < cond["ref"]:
            bot.send_message(message.chat.id, f"🔒 <b>এই কাজ আনলক করতে অন্তত {cond['ref']} জন বন্ধুকে শেয়ার করুন।</b>", parse_mode="HTML")
        else:
            ad_task = data["tasks"].get("watch_ads", {"desc": "Watch Video Ads", "link": "https://example.com/ads", "rate": 0.01})
            markup = InlineKeyboardMarkup()
            markup.add(make_inline_button("▶️ Watch Ad Now", url=ad_task["link"], style="success"))
            bot.send_message(message.chat.id, f"📺 <b>Watch Ads Task:</b>\n{ad_task['desc']}\nReward Rate: {ad_task['rate']} টাকা", parse_mode="HTML", reply_markup=markup)

    elif txt == "🌐 𝑺𝒉𝒐𝒓𝒕𝒍𝒊𝒏𝒌 𝑩𝒐𝒏𝒖𝒔":
        if not data.get("tasks", {}).get("shortlink", {}).get("enabled", True):
            bot.send_message(message.chat.id, "⏸️ এই টাস্কটি বর্তমানে সাময়িকভাবে বন্ধ আছে।")
            return
        st = data["tasks"]["shortlink"]
        markup = InlineKeyboardMarkup()
        markup.add(make_inline_button("🔗 Open Shortlink", url=st["link"], style="success"))
        bot.send_message(message.chat.id, f"🌐 <b>Shortlink Task:</b>\n{st['desc']}\nLink: {st['link']}\nRate: {st['rate']} টাকা", parse_mode="HTML", reply_markup=markup)

    elif txt == "📋 𝑺𝒖𝒓𝒗𝒆𝒚 & 𝑮𝒂𝒎𝒆𝒔":
        if not data.get("tasks", {}).get("survey", {}).get("enabled", True):
            bot.send_message(message.chat.id, "⏸️ এই টাস্কটি বর্তমানে সাময়িকভাবে বন্ধ আছে।")
            return
        cond = data["unlock_conditions"].get("survey_apps", {"ref": 0})
        if user.get("referrals", 0) < cond["ref"]:
            bot.send_message(message.chat.id, f"🔒 <b>এই সার্ভে কাজ আনলক করতে অন্তত {cond['ref']} জন রেফার লাগবে।</b>", parse_mode="HTML")
        else:
            sv = data["tasks"]["survey"]
            markup = InlineKeyboardMarkup()
            markup.add(make_inline_button("📋 Start Survey", url=sv["link"], style="success"))
            bot.send_message(message.chat.id, f"📋 <b>Survey Task:</b>\n{sv['desc']}\nRate: {sv['rate']} টাকা", parse_mode="HTML", reply_markup=markup)

    elif txt == "⌨️ 𝑪𝒂𝒑𝒕𝒄𝒉𝒂 𝑬𝒂𝒓𝒏":
        if not data.get("tasks", {}).get("captcha", {}).get("enabled", True):
            bot.send_message(message.chat.id, "⏸️ এই টাস্কটি বর্তমানে সাময়িকভাবে বন্ধ আছে।")
            return
        cond = data["unlock_conditions"].get("captcha_earn", {"ref": 0})
        if user.get("referrals", 0) < cond["ref"]:
            bot.send_message(message.chat.id, f"🔒 <b>ক্যাপচা আয় আনলক করতে অন্তত {cond['ref']} জন রেফার লাগবে।</b>", parse_mode="HTML")
        else:
            today_str = get_dhaka_today_str()
            c_limit = data["tasks"]["captcha"].get("limit", 20)
            user_counts = user.get("daily_task_counts", {}).get(today_str, {})
            c_done = user_counts.get("captcha", 0)

            if c_done >= c_limit:
                bot.send_message(message.chat.id, "❌ <b>আজকের ক্যাপচা সীমা শেষ হয়ে গেছে! কাল আবার চেষ্টা করুন।</b>", parse_mode="HTML")
                return

            img_buf, c_code = generate_image_captcha()
            update_user(user_id, "state", "user_solving_earning_captcha")
            with db_lock:
                d = load_db()
                d["users"][str(user_id)]["temp_data"]["earn_captcha_ans"] = c_code
                save_db(d)
            bot.send_photo(message.chat.id, img_buf, caption=f"⌨️ <b>Captcha Earning Task ({c_done+1}/{c_limit}):</b>\n\nনিচের ছবিতে দেয়া কোডটি সঠিকভাবে মেসেজে লিখুন:", parse_mode="HTML")

    elif txt == "🔙 Back":
        bot.send_message(message.chat.id, "Main Menu", reply_markup=get_main_menu(user_id))

    elif txt == TXT_WITHDRAW:
        if data.get("withdraw_mode") == "paused":
            bot.send_message(message.chat.id, "⏸️ <b>উইথড্র সিস্টেম সাময়িকভাবে বন্ধ আছে।</b>", parse_mode="HTML")
            return
        msg = f"📥 <b>Withdrawal System</b>\n\nআপনার ব্যালেন্স: <b>{user['balance']:.2f} টাকা</b>\nমিনিমাম উইথড্র: <b>{data.get('min_withdraw', 5.0)} টাকা</b>\n\nপেমেন্ট মেথড সিলেক্ট করুন:"
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            make_inline_button("📲 বিকাশ", callback_data="select_wd_bkash", style="success"),
            make_inline_button("📲 নগদ", callback_data="select_wd_nagad", style="success")
        )
        bot.send_message(message.chat.id, msg, parse_mode="HTML", reply_markup=markup)

    elif txt == TXT_LEADERBOARD:
        prizes = data.get("leaderboard_prizes", [10.0, 4.0, 1.0])
        msg = (f"📊 <b>Weekly Top Leaderboard Rewards</b> 📊\n\n"
               f"🥇 1st Place: <b>{prizes[0]} টাকা</b>\n"
               f"🥈 2nd Place: <b>{prizes[1]} টাকা</b>\n"
               f"🥉 3rd Place: <b>{prizes[2]} টাকা</b>\n\n"
               f"⏰ <i>প্রতি সোমবার দুপুর ১২:০০ টায় স্বয়ংক্রিয়ভাবে বিজয়ীদের পুরস্কৃত করা হয়!</i>")
        bot.send_message(message.chat.id, msg, parse_mode="HTML")

    elif txt == TXT_SETTINGS:
        update_user(user_id, "state", "user_submit_support_ticket")
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            make_inline_button("🇧🇩 বাংলা", callback_data="set_lang_bn", style="primary"),
            make_inline_button("🇬🇧 English", callback_data="set_lang_en", style="primary")
        )
        bot.send_message(message.chat.id, f"⚙️ <b>Settings & Support</b>\n\n{data['sys_texts']['help_text']}\n\nআপনার কোনো বার্তা থাকলে নিচে টাইপ করুন:", parse_mode="HTML", reply_markup=markup)

    elif txt == TXT_ADMIN and int(user_id) == ADMIN_ID:
        bot.send_message(message.chat.id, "⚙️ <b>Admin Control Panel:</b>", parse_mode="HTML", reply_markup=get_admin_inline_menu())

    elif txt in data.get("custom_buttons", {}):
        resp = data["custom_buttons"][txt]
        bot.send_message(message.chat.id, f"🔘 <b>{txt}</b>\n\n{resp}", parse_mode="HTML")

# ============================================
# --- ENGINE START ---
# ============================================
if __name__ == "__main__":
    keep_alive()
    logging.info(f"🚀 {BOT_NAME} Engine Started Successfully on Render...")
    bot.infinity_polling(timeout=20, long_polling_timeout=10)
