import os
import io
import json
import time
import urllib.parse
from datetime import datetime, timedelta
from threading import Thread, Event, Lock

import telebot
from telebot import types
from telebot.apihelper import ApiTelegramException
from pymongo import MongoClient, IndexModel, ASCENDING
from flask import Flask

# =====================================================================
# 1. الإعدادات الأساسية والاتصال بالسيرفر
# =====================================================================
TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_ID = 8873553496
MONGO_URI = os.environ.get("MONGO_URI")
PORT = int(os.environ.get("PORT", 5001))

app = Flask(__name__)

# إدارة خيوط وحالات البوتات النشطة بأمان تام لمنع التكرار أو التداخل
active_bot_instances = {}   # {username_lower: bot_instance}
bot_stop_events = {}        # {username_lower: threading.Event}
bot_usernames_display = {}  # {username_lower: OriginalCaseUsername}
bots_lock = Lock()
PRIMARY_BOT_USERNAME = None

@app.route("/")
def home():
    active_list = ", ".join([f"@{bot_usernames_display.get(u, u)}" for u in active_bot_instances.keys()])
    return f"✅ Server is Alive! | Active Bots ({len(active_bot_instances)}): {active_list}"

def run_web():
    app.run(host="0.0.0.0", port=PORT)

# =====================================================================
# 2. الاتصال بقاعدة البيانات وبناء الفهارس (MongoDB Lean Schema)
# =====================================================================
client = MongoClient(MONGO_URI, tlsAllowInvalidCertificates=True)
db = client["bot_database_new"]

users_col = db["users"]
settings_col = db["settings"]
states_col = db["admin_states"]
clones_col = db["bot_clones"]
analytics_col = db["analytics"]
channels_col = db["admin_channels"]

try:
    client.admin.command("ping")
    users_col.create_indexes([
        IndexModel([("user_id", ASCENDING)], unique=True),
        IndexModel([("joined_at", ASCENDING)]),
        IndexModel([("clicked_vip", ASCENDING)]),
        IndexModel([("source_tag", ASCENDING)]),
        IndexModel([("last_bot", ASCENDING)])
    ])
    channels_col.create_indexes([
        IndexModel([("chat_id", ASCENDING), ("bot_uname", ASCENDING)], unique=True)
    ])
    print("✅ تم الاتصال بـ MongoDB وتهيئة الفهارس بنجاح!")
except Exception as e:
    print(f"❌ خطأ في الاتصال بقاعدة البيانات: {e}")

# =====================================================================
# 3. الإعدادات الافتراضية الشاملة (كل حرف وزر قابل للتعديل)
# =====================================================================
DEFAULT_SETTINGS = {
    # الوسائط والحماية
    "media_type": "video",
    "media_file": "https://qu.ax/YazP4",
    "protect_content": True,

    # الروابط والأسعار
    "share_link": "https://t.me/joinchat/hRhhXjTZcCU2NjVh",
    "vip_stars_url": "https://t.me/m/7_KEyMT7OTg8",
    "alt_pay_url": "https://t.me/Gh64yu",
    "vip_price": "1000",

    # النصوص الأساسية (بالعبرية للمستخدمين)
    "welcome_text": (
        "<b>היי {first_name}! 👋🔥\n\n"
        "פתיחת הקבוצה נעולה (0/2 שיתופים) 🎁\n"
        "+50,000 סרטונים בלעדיים מחכים לך!</b>\n\n"
        "<blockquote>🚀 לחצו על \"שתף\" ושתפו את הקישור עם 2 חברים או קבוצות לפתיחה מיידית 👇</blockquote>"
    ),
    "vip_text": (
        "<blockquote><b>מחיר כניסה: {price} כוכבי טלגרם 😎</b></blockquote>\n"
        "<blockquote><b>התוכן כולל: 4,000 סרטונים + 2 קבוצות במתנה (ישראלית וערבית) ❤️</b></blockquote>\n"
        "<blockquote><b>שלח הודעה כאן לתשלום ולקבלת הקישורים:⬇️✅</b></blockquote>\n"
        "<b>https://t.me/m/7_KEyMT7OTg8</b>"
    ),
    "share_prefix_text": "התוכן המלא פתוח / ללא הגבלה🔥👇",

    # التنبيهات المنبثقة (Alerts) القابلة للتعديل بالكامل
    "share_alert_text": "⚠️ השיתוף לא הושלם! שתף את הקישור עם 2 חברים כדי לפתוח את הקבוצה 📲",
    "vip_already_text": "⚠️ כבר קיבלת את הפרטים היום! נסה שוב מאוחר יותר.",

    # نصوص الأزرار
    "btn_share_text": "🔗 שיתוף (0/2)",
    "btn_verify_text": "📥 אימות פתיחה",
    "btn_vip_text": "👑 פתיחה מהירה - VIP",
    "btn_pay_stars_text": "⭐ תשלום כוכבים (הודעה ישירה)",
    "btn_pay_alt_text": "💳 תשלום בדרך אחרת (ללא כוכבים)",

    # إظهار / إخفاء الأزرار
    "show_btn_share": True,
    "show_btn_verify": True,
    "show_btn_vip": True,
    "show_btn_pay_stars": True,
    "show_btn_pay_alt": True,
    "custom_buttons": [],

    # السلوك والتوقيت والصيانة
    "cooldown_hours": 24,
    "auto_approve": False,
    "maintenance_mode": False,
    "maintenance_text": "⚠️ <b>הבוט נמצא כעת בתחזוקה ושדרוג, נחזור לפעילות בקרוב!</b>",

    # الإشعارات والرد الآلي
    "notify_mode": "all",  # all | new_only | off
    "notify_vip_click": True,
    "auto_reply_enabled": False,
    "auto_reply_text": "✅ ההודעה שלך התקבלה! למענה מהיר ורכישת VIP שלח הודעה כאן: https://t.me/m/7_KEyMT7OTg8",

    # الأمان والإذاعة
    "banned_users": [],
    "sub_admins": [],
    "bc_sleep": 0.06,
    "bc_footer": "",
    "paused_bots": []
}

# جميع المفاتيح التي يمكن تخصيصها بشكل مستقل لكل بوت
PER_BOT_KEYS = [
    "welcome_text", "vip_text", "share_prefix_text",
    "share_alert_text", "vip_already_text", "maintenance_text", "auto_reply_text",
    "btn_share_text", "btn_verify_text", "btn_vip_text",
    "btn_pay_stars_text", "btn_pay_alt_text",
    "share_link", "vip_stars_url", "alt_pay_url", "vip_price",
    "media_type", "media_file"
]

KEY_LABELS = {
    "welcome_text": "💬 نص الترحيب",
    "vip_text": "💎 نص رسالة VIP",
    "share_prefix_text": "📤 نص المشاركة التلقائي",
    "share_alert_text": "⚠️ تنبيه عدم إكمال المشاركة",
    "vip_already_text": "⏳ تنبيه تكرار طلب VIP",
    "maintenance_text": "🚧 رسالة الصيانة/الإيقاف",
    "auto_reply_text": "🤖 نص الرد الآلي",
    "btn_share_text": "🔗 زر المشاركة",
    "btn_verify_text": "📥 زر التحقق",
    "btn_vip_text": "👑 زر فتح VIP",
    "btn_pay_stars_text": "⭐ زر الدفع بالنجوم",
    "btn_pay_alt_text": "💳 زر الدفع البديل",
    "share_link": "🔗 رابط المشاركة (القناة)",
    "vip_stars_url": "⭐ رابط الدفع بالنجوم",
    "alt_pay_url": "💳 رابط الدفع البديل",
    "vip_price": "💰 سعر VIP",
    "media_type": "🎞️ نوع الوسائط",
    "media_file": "🎬 ملف/رابط الوسائط"
}

HTML_KEYS = {
    "welcome_text", "vip_text", "maintenance_text", "auto_reply_text", "bc_footer"
}

# =====================================================================
# 4. محرك الكاش السريع (100% RAM + Auto-Schema Healing)
# =====================================================================
_SETTINGS_CACHE = {}

def clean_bot_key(bot_uname):
    return str(bot_uname).lower().lstrip("@") if bot_uname else None

def reload_settings_cache():
    global _SETTINGS_CACHE
    doc = settings_col.find_one({"_id": "bot_config"})
    if not doc:
        settings_col.insert_one({"_id": "bot_config", **DEFAULT_SETTINGS})
        _SETTINGS_CACHE = DEFAULT_SETTINGS.copy()
    else:
        # دمج تلقائي لأي إعداد جديد يُضاف مستقبلاً في DEFAULT_SETTINGS
        merged = {**DEFAULT_SETTINGS, **doc}
        missing = {k: v for k, v in DEFAULT_SETTINGS.items() if k not in doc}
        if missing:
            settings_col.update_one({"_id": "bot_config"}, {"$set": missing})
        _SETTINGS_CACHE = merged

reload_settings_cache()

def get_setting(key, bot_uname=None):
    c_uname = clean_bot_key(bot_uname)
    if c_uname:
        custom_key = f"{key}_{c_uname}"
        if custom_key in _SETTINGS_CACHE and _SETTINGS_CACHE[custom_key] is not None:
            return _SETTINGS_CACHE[custom_key]
    return _SETTINGS_CACHE.get(key, DEFAULT_SETTINGS.get(key))

def is_custom_setting(key, bot_uname):
    c_uname = clean_bot_key(bot_uname)
    if not c_uname:
        return False
    custom_key = f"{key}_{c_uname}"
    return custom_key in _SETTINGS_CACHE and _SETTINGS_CACHE[custom_key] is not None

def update_setting(key, value, bot_uname=None):
    c_uname = clean_bot_key(bot_uname)
    target_key = f"{key}_{c_uname}" if c_uname else key
    _SETTINGS_CACHE[target_key] = value
    settings_col.update_one({"_id": "bot_config"}, {"$set": {target_key: value}}, upsert=True)

def unset_single_custom_setting(key, bot_uname):
    c_uname = clean_bot_key(bot_uname)
    if not c_uname:
        return
    target_key = f"{key}_{c_uname}"
    _SETTINGS_CACHE.pop(target_key, None)
    settings_col.update_one({"_id": "bot_config"}, {"$unset": {target_key: ""}})

def reset_bot_custom_config(bot_uname):
    c_uname = clean_bot_key(bot_uname)
    if not c_uname:
        return
    unset_fields = {f"{k}_{c_uname}": "" for k in PER_BOT_KEYS}
    for k in unset_fields:
        _SETTINGS_CACHE.pop(k, None)
    settings_col.update_one({"_id": "bot_config"}, {"$unset": unset_fields})

def clone_bot_settings(from_uname, to_uname):
    src = clean_bot_key(from_uname)
    dst = clean_bot_key(to_uname)
    if not src or not dst or src == dst:
        return 0
    reset_bot_custom_config(dst)
    updates = {}
    for k in PER_BOT_KEYS:
        src_key = f"{k}_{src}"
        if src_key in _SETTINGS_CACHE and _SETTINGS_CACHE[src_key] is not None:
            dst_key = f"{k}_{dst}"
            _SETTINGS_CACHE[dst_key] = _SETTINGS_CACHE[src_key]
            updates[dst_key] = _SETTINGS_CACHE[src_key]
    if updates:
        settings_col.update_one({"_id": "bot_config"}, {"$set": updates}, upsert=True)
    return len(updates)

def is_bot_paused(bot_uname):
    c_uname = clean_bot_key(bot_uname)
    paused = [clean_bot_key(x) for x in (get_setting("paused_bots") or [])]
    return c_uname in paused

def toggle_bot_pause(bot_uname):
    c_uname = clean_bot_key(bot_uname)
    paused = [clean_bot_key(x) for x in (get_setting("paused_bots") or [])]
    if c_uname in paused:
        paused.remove(c_uname)
        status = True
    else:
        paused.append(c_uname)
        status = False
    update_setting("paused_bots", paused)
    return status

# =====================================================================
# 5. التنظيف الجذري لقاعدة البيانات وتوفير المساحة (Cascade Purge)
# =====================================================================
def purge_bot_completely(bot_uname, user_action="migrate"):
    """
    يحذف كل أثر للبوت من قاعدة البيانات لمنع امتلاء المساحة:
    - التوكن من clones_col
    - جميع الإعدادات المخصصة من settings_col والكاش
    - جميع القنوات المسجلة باسمه من channels_col
    - اسمه من قائمة الإيقاف المؤقت
    - مستخدموه: إما نقلهم للأساسي (migrate) أو حذفهم لتوفير المساحة (delete)
    """
    c_uname = clean_bot_key(bot_uname)
    orig_uname = bot_usernames_display.get(c_uname, bot_uname)

    # 1. إيقاف خيط البوت بأمان
    with bots_lock:
        ev = bot_stop_events.pop(c_uname, None)
        if ev:
            ev.set()
        active_bot_instances.pop(c_uname, None)
        bot_usernames_display.pop(c_uname, None)

    # 2. حذف من مجموعة النسخ الاحتياطية (غير حساس لحالة الأحرف)
    clones_col.delete_many({"username": {"$regex": f"^{c_uname}$", "$options": "i"}})

    # 3. مسح إعداداته المخصصة
    reset_bot_custom_config(c_uname)

    # 4. إزالته من قائمة الإيقاف
    paused = [clean_bot_key(x) for x in (get_setting("paused_bots") or []) if clean_bot_key(x) != c_uname]
    update_setting("paused_bots", paused)

    # 5. حذف قنواته المرتبطة به
    ch_res = channels_col.delete_many({"bot_uname": {"$regex": f"^{c_uname}$", "$options": "i"}})

    # 6. معالجة مستخدميه
    if user_action == "delete":
        u_res = users_col.delete_many({"last_bot": {"$regex": f"^{c_uname}$", "$options": "i"}})
        users_affected = u_res.deleted_count
    else:
        target_primary = bot_usernames_display.get(PRIMARY_BOT_USERNAME, PRIMARY_BOT_USERNAME) or "primary"
        u_res = users_col.update_many(
            {"last_bot": {"$regex": f"^{c_uname}$", "$options": "i"}},
            {"$set": {"last_bot": target_primary}}
        )
        users_affected = u_res.modified_count

    return {"channels_deleted": ch_res.deleted_count, "users_affected": users_affected}

def optimize_mongodb_storage():
    """تنظيف البيانات اليتيمة والحقول الفارغة لتقليص حجم MongoDB"""
    valid_bots = set(active_bot_instances.keys())
    if PRIMARY_BOT_USERNAME:
        valid_bots.add(PRIMARY_BOT_USERNAME)
    for c in clones_col.find({}, {"username": 1}):
        if c.get("username"):
            valid_bots.add(clean_bot_key(c["username"]))

    # حذف قنوات البوتات المحذوفة سابقاً
    orphan_chs = 0
    for ch in channels_col.find({}, {"_id": 1, "bot_uname": 1}):
        if clean_bot_key(ch.get("bot_uname")) not in valid_bots:
            channels_col.delete_one({"_id": ch["_id"]})
            orphan_chs += 1

    # حذف مفاتيح الإعدادات المخصصة لبوتات لم تعد موجودة
    doc = settings_col.find_one({"_id": "bot_config"}) or {}
    orphan_keys = {}
    for k in list(doc.keys()):
        if k == "_id" or k in DEFAULT_SETTINGS:
            continue
        matched = False
        for b in valid_bots:
            if k.endswith(f"_{b}"):
                matched = True
                break
        if not matched:
            orphan_keys[k] = ""
            _SETTINGS_CACHE.pop(k, None)

    if orphan_keys:
        settings_col.update_one({"_id": "bot_config"}, {"$unset": orphan_keys})

    # حذف الحالات القديمة العالقة لأكثر من 24 ساعة
    old_states = states_col.delete_many({"updated_at": {"$lt": datetime.now() - timedelta(hours=24)}})

    # ضغط مستندات المستخدمين بإزالة القيم الفارغة
    users_col.update_many({"source_tag": "direct"}, {"$unset": {"source_tag": ""}})

    return {
        "orphan_channels": orphan_chs,
        "orphan_settings": len(orphan_keys),
        "old_states": old_states.deleted_count
    }

# =====================================================================
# 6. إدارة الحالات السحابية والإشعارات المركزية
# =====================================================================
def set_state(user_id, state_name, extra_data=None):
    states_col.update_one(
        {"user_id": user_id},
        {"$set": {"state": state_name, "data": extra_data or {}, "updated_at": datetime.now()}},
        upsert=True
    )

def get_state(user_id):
    return states_col.find_one({"user_id": user_id})

def clear_state(user_id):
    states_col.delete_one({"user_id": user_id})

def log_metric(metric_name, inc=1):
    today = datetime.now().strftime("%Y-%m-%d")
    analytics_col.update_one({"date": today}, {"$inc": {metric_name: inc}}, upsert=True)

def notify_admin_central(text, reply_markup=None, parse_mode="Markdown", fallback_bot=None):
    hub_bot = None
    if PRIMARY_BOT_USERNAME and PRIMARY_BOT_USERNAME in active_bot_instances:
        hub_bot = active_bot_instances[PRIMARY_BOT_USERNAME]
    elif active_bot_instances:
        hub_bot = next(iter(active_bot_instances.values()))
    else:
        hub_bot = fallback_bot

    if not hub_bot:
        return

    try:
        hub_bot.send_message(ADMIN_ID, text, reply_markup=reply_markup, parse_mode=parse_mode, protect_content=True)
    except Exception:
        if fallback_bot and fallback_bot != hub_bot:
            try:
                fallback_bot.send_message(ADMIN_ID, text, reply_markup=reply_markup, parse_mode=parse_mode, protect_content=True)
            except Exception:
                pass

# =====================================================================
# 7. أدوات التنسيق وفحص صحة HTML قبل الحفظ
# =====================================================================
def extract_html_with_custom_emojis(message):
    try:
        entities = message.entities or []
        has_custom_emoji = any(e.type == "custom_emoji" for e in entities)
        if not has_custom_emoji:
            return (message.html_text or message.text or "").strip()

        text = message.text or ""
        utf16_bytes = text.encode("utf-16-le")
        total_units = len(utf16_bytes) // 2

        insertions = {}
        for ent in entities:
            start, end = ent.offset, ent.offset + ent.length
            open_tag, close_tag = "", ""
            if ent.type == "custom_emoji":
                open_tag, close_tag = f'<tg-emoji emoji-id="{ent.custom_emoji_id}">', "</tg-emoji>"
            elif ent.type == "bold":
                open_tag, close_tag = "<b>", "</b>"
            elif ent.type == "italic":
                open_tag, close_tag = "<i>", "</i>"
            elif ent.type == "underline":
                open_tag, close_tag = "<u>", "</u>"
            elif ent.type == "strikethrough":
                open_tag, close_tag = "<s>", "</s>"
            elif ent.type == "code":
                open_tag, close_tag = "<code>", "</code>"
            elif ent.type == "pre":
                open_tag, close_tag = "<pre>", "</pre>"
            elif ent.type == "spoiler":
                open_tag, close_tag = '<span class="tg-spoiler">', "</span>"
            elif ent.type == "blockquote":
                open_tag, close_tag = "<blockquote>", "</blockquote>"
            elif ent.type == "expandable_blockquote":
                open_tag, close_tag = "<blockquote expandable>", "</blockquote>"
            elif ent.type == "text_link":
                open_tag, close_tag = f'<a href="{ent.url}">', "</a>"

            if open_tag:
                insertions.setdefault(start, []).append(open_tag)
                insertions.setdefault(end, []).insert(0, close_tag)

        out_bytes = bytearray()
        for idx in range(total_units + 1):
            if idx in insertions:
                out_bytes.extend("".join(insertions[idx]).encode("utf-16-le"))
            if idx < total_units:
                out_bytes.extend(utf16_bytes[idx*2 : idx*2 + 2])

        return out_bytes.decode("utf-16-le").strip()
    except Exception:
        return (message.html_text or message.text or "").strip()

def validate_telegram_html(bot_instance, chat_id, html_text):
    """يفحص صحة HTML بإرسال معاينة وحذفها فوراً لمنع حفظ كود مكسور"""
    try:
        test_msg = bot_instance.send_message(chat_id, html_text, parse_mode="HTML", disable_web_page_preview=True)
        try:
            bot_instance.delete_message(chat_id, test_msg.message_id)
        except Exception:
            pass
        return True, None
    except ApiTelegramException as e:
        return False, str(e)

def is_admin_or_sub(user_id):
    return user_id == ADMIN_ID or user_id in (get_setting("sub_admins") or [])

def is_banned(user_id):
    if user_id == ADMIN_ID:
        return False
    return user_id in (get_setting("banned_users") or [])

# =====================================================================
# 8. المحرك الموحد لأوامر البوت ولوحة التحكم
# =====================================================================
def register_bot_handlers(bot_instance, bot_uname_orig):
    bot_uname = clean_bot_key(bot_uname_orig)

    def get_texts(first_name="", target_bot=None):
        b_name = clean_bot_key(target_bot) or bot_uname
        share_link = get_setting("share_link", b_name)
        share_prefix = get_setting("share_prefix_text", b_name)
        price = str(get_setting("vip_price", b_name))
        share_text = f"{share_prefix} {share_link}".strip()

        raw_welcome = get_setting("welcome_text", b_name)
        raw_vip = get_setting("vip_text", b_name)

        return {
            "welcome": raw_welcome.replace("{first_name}", first_name).replace("{price}", price),
            "vip_text": raw_vip.replace("{first_name}", first_name).replace("{price}", price),
            "btn_share": get_setting("btn_share_text", b_name),
            "btn_verify": get_setting("btn_verify_text", b_name),
            "btn_vip": get_setting("btn_vip_text", b_name),
            "share_url": f"https://t.me/share/url?url={urllib.parse.quote(share_text)}",
            "share_alert": get_setting("share_alert_text", b_name),
            "vip_already": get_setting("vip_already_text", b_name),
            "btn_pay_stars": get_setting("btn_pay_stars_text", b_name),
            "btn_pay_alt": get_setting("btn_pay_alt_text", b_name),
            "stars_url": get_setting("vip_stars_url", b_name),
            "alt_url": get_setting("alt_pay_url", b_name)
        }

    def send_welcome_message(user_id, first_name, source_tag=None):
        if is_banned(user_id):
            return

        if (is_bot_paused(bot_uname) or get_setting("maintenance_mode")) and not is_admin_or_sub(user_id):
            try:
                bot_instance.send_message(user_id, get_setting("maintenance_text", bot_uname), parse_mode="HTML")
            except Exception:
                pass
            return

        now = datetime.now()
        cooldown = int(get_setting("cooldown_hours") or 0)

        if not is_admin_or_sub(user_id):
            user = users_col.find_one({"user_id": user_id})
            is_new = user is None

            if cooldown > 0 and user and user.get("last_welcome"):
                if now - user.get("last_welcome") < timedelta(hours=cooldown):
                    return

            update_fields = {"last_welcome": now, "name": first_name, "last_bot": bot_uname}
            if is_new:
                update_fields["joined_at"] = now
                if source_tag and source_tag != "direct":
                    update_fields["source_tag"] = source_tag
                log_metric("new_users")
            else:
                log_metric("returning_users")

            users_col.update_one({"user_id": user_id}, {"$set": update_fields}, upsert=True)

            notify_mode = get_setting("notify_mode")
            if notify_mode == "all" or (notify_mode == "new_only" and is_new):
                markup = types.InlineKeyboardMarkup(row_width=2)
                markup.add(
                    types.InlineKeyboardButton("📩 رد", callback_data=f"reply|{user_id}|{bot_uname}"),
                    types.InlineKeyboardButton("🚫 حظر", callback_data=f"quickban|{user_id}")
                )
                src_txt = f"\n🔗 المصدر: `{source_tag}`" if (is_new and source_tag) else ""
                notify_admin_central(
                    f"👤 **مشترك {'جديد' if is_new else 'عائد'}** | عبر: @{bot_uname_orig}\n"
                    f"📛 الاسم: {first_name}\n"
                    f"🆔 ID: `{user_id}`{src_txt}",
                    reply_markup=markup,
                    fallback_bot=bot_instance
                )

        t = get_texts(first_name)
        markup = types.InlineKeyboardMarkup()
        if get_setting("show_btn_share"):
            markup.add(types.InlineKeyboardButton(t["btn_share"], url=t["share_url"]))
        if get_setting("show_btn_verify"):
            markup.add(types.InlineKeyboardButton(t["btn_verify"], callback_data="check_share"))
        if get_setting("show_btn_vip"):
            markup.add(types.InlineKeyboardButton(t["btn_vip"], callback_data="show_vip_info"))

        for cb in (get_setting("custom_buttons") or []):
            if cb.get("target") == "welcome" and cb.get("text") and cb.get("url"):
                markup.add(types.InlineKeyboardButton(cb["text"], url=cb["url"]))

        media_type = get_setting("media_type", bot_uname)
        media_file = get_setting("media_file", bot_uname)
        protect = bool(get_setting("protect_content"))
        kb = markup if markup.keyboard else None

        try:
            if media_type == "video" and media_file:
                bot_instance.send_video(user_id, media_file, caption=t["welcome"], parse_mode="HTML", protect_content=protect, reply_markup=kb)
            elif media_type == "photo" and media_file:
                bot_instance.send_photo(user_id, media_file, caption=t["welcome"], parse_mode="HTML", protect_content=protect, reply_markup=kb)
            elif media_type == "animation" and media_file:
                bot_instance.send_animation(user_id, media_file, caption=t["welcome"], parse_mode="HTML", protect_content=protect, reply_markup=kb)
            else:
                bot_instance.send_message(user_id, t["welcome"], parse_mode="HTML", protect_content=protect, reply_markup=kb)
        except Exception as e:
            print(f"⚠️ خطأ إرسال ترحيب في @{bot_uname_orig}: {e}")
            # بديل طوارئ في حال كان file_id غير صالح لهذا البوت
            if media_type != "text":
                try:
                    bot_instance.send_message(user_id, t["welcome"], parse_mode="HTML", protect_content=protect, reply_markup=kb)
                except Exception:
                    pass

    # --- الالتقاط التلقائي للقنوات ---
    @bot_instance.my_chat_member_handler()
    def track_bot_channels(update):
        chat = update.chat
        new_status = update.new_chat_member.status
        if chat.type == "channel":
            if new_status == "administrator":
                channels_col.update_one(
                    {"chat_id": chat.id, "bot_uname": bot_uname},
                    {"$set": {
                        "title": chat.title or "قناة بدون اسم",
                        "username": chat.username,
                        "added_at": datetime.now()
                    }},
                    upsert=True
                )
            elif new_status in ["left", "kicked", "member", "restricted"]:
                channels_col.delete_one({"chat_id": chat.id, "bot_uname": bot_uname})

    @bot_instance.message_handler(commands=["start"])
    def start_cmd(message):
        parts = message.text.split(maxsplit=1)
        source_tag = parts[1].strip() if len(parts) > 1 else None
        send_welcome_message(message.chat.id, message.from_user.first_name, source_tag)

    @bot_instance.chat_join_request_handler()
    def join_req(request):
        if is_bot_paused(bot_uname):
            return
        if get_setting("auto_approve"):
            try:
                bot_instance.approve_chat_join_request(request.chat.id, request.from_user.id)
            except Exception:
                pass
        send_welcome_message(request.from_user.id, request.from_user.first_name, "join_request")

    # =================================================================
    # لوحات تحكم المدير الذكية (مبسطة، منظمة، ومفصولة بوضوح)
    # =================================================================
    def get_admin_keyboard():
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("📊 الإحصائيات", callback_data="adm_stats"),
            types.InlineKeyboardButton("🤖 إدارة البوتات", callback_data="adm_bots_hub")
        )
        markup.add(
            types.InlineKeyboardButton("📢 إذاعة للمشتركين", callback_data="adm_bc_start"),
            types.InlineKeyboardButton("📣 إذاعة للقنوات", callback_data="adm_ch_hub")
        )
        markup.add(
            types.InlineKeyboardButton("📝 النصوص والتنبيهات", callback_data="adm_texts"),
            types.InlineKeyboardButton("🔗 الروابط والأسعار", callback_data="adm_settings")
        )
        markup.add(
            types.InlineKeyboardButton("🎬 الوسائط والحماية", callback_data="adm_media"),
            types.InlineKeyboardButton("👁️ الأزرار الظاهرة", callback_data="adm_buttons_vis")
        )
        markup.add(
            types.InlineKeyboardButton("⏱️ التوقيت والصيانة", callback_data="adm_behavior"),
            types.InlineKeyboardButton("🔔 الإشعارات والرد", callback_data="adm_notify")
        )
        markup.add(
            types.InlineKeyboardButton("🛡️ الأمان والمشرفون", callback_data="adm_security"),
            types.InlineKeyboardButton("💾 القاعدة والمساحة", callback_data="adm_data")
        )
        return markup

    @bot_instance.message_handler(commands=["admin"])
    def admin_panel(message):
        if message.chat.id == ADMIN_ID:
            clear_state(ADMIN_ID)
            st_icon = "🔴 متوقف" if is_bot_paused(bot_uname) else "🟢 نشط"
            role_txt = "👑 أساسي" if bot_uname == PRIMARY_BOT_USERNAME else "🤖 احتياطي"
            bot_instance.send_message(
                ADMIN_ID,
                f"🛠️ **لوحة التحكم السحابية الذكية**\n"
                f"📍 البوت المفتوح: @{bot_uname_orig} ({role_txt} | {st_icon})\n"
                f"📡 البوتات النشطة: `{len(active_bot_instances)}`",
                reply_markup=get_admin_keyboard(),
                parse_mode="Markdown",
                protect_content=True
            )

    # --- لوحة إدارة البوتات وتخصيصها عن بُعد ---
    def get_bots_hub_keyboard():
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("➕ إضافة توكن بوت احتياطي جديد", callback_data="clone_add"))

        if PRIMARY_BOT_USERNAME:
            p_disp = bot_usernames_display.get(PRIMARY_BOT_USERNAME, PRIMARY_BOT_USERNAME)
            p_paused = is_bot_paused(PRIMARY_BOT_USERNAME)
            p_online = PRIMARY_BOT_USERNAME in active_bot_instances
            p_status = "🔴 متوقف" if p_paused else ("🟢 يعمل" if p_online else "⚠️ غير متصل")
            markup.add(types.InlineKeyboardButton(
                f"👑 [الأساسي] @{p_disp} ({p_status})",
                callback_data=f"botmanage|{PRIMARY_BOT_USERNAME}"
            ))

        seen = {PRIMARY_BOT_USERNAME}
        for c in clones_col.find({}):
            uname = clean_bot_key(c.get("username"))
            if not uname or uname in seen:
                continue
            seen.add(uname)
            disp = bot_usernames_display.get(uname, c.get("username"))
            c_paused = is_bot_paused(uname)
            c_online = uname in active_bot_instances
            c_status = "🔴 متوقف" if c_paused else ("🟢 يعمل" if c_online else "⛔ مفصول")
            markup.add(types.InlineKeyboardButton(
                f"🤖 [احتياطي] @{disp} ({c_status})",
                callback_data=f"botmanage|{uname}"
            ))

        markup.add(types.InlineKeyboardButton("🔙 رجوع للرئيسية", callback_data="adm_home"))
        return markup

    def get_single_bot_manage_keyboard(target_uname):
        t_clean = clean_bot_key(target_uname)
        paused = is_bot_paused(t_clean)
        tog_btn_text = "▶️ تشغيل البوت الآن" if paused else "⏸️ إيقاف البوت مؤقتاً"

        def tag(k):
            return "🎨" if is_custom_setting(k, t_clean) else "🌍"

        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(types.InlineKeyboardButton(tog_btn_text, callback_data=f"bottog|{t_clean}"))
        markup.add(
            types.InlineKeyboardButton(f"{tag('welcome_text')} الترحيب", callback_data=f"rem|welcome_text|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('vip_text')} رسالة VIP", callback_data=f"rem|vip_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('media_file')} الوسائط", callback_data=f"rem|media_file|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('share_link')} رابط القناة", callback_data=f"rem|share_link|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('vip_stars_url')} رابط النجوم", callback_data=f"rem|vip_stars_url|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('alt_pay_url')} الدفع البديل", callback_data=f"rem|alt_pay_url|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('vip_price')} السعر", callback_data=f"rem|vip_price|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('share_prefix_text')} نص المشاركة", callback_data=f"rem|share_prefix_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('share_alert_text')} تنبيه المشاركة", callback_data=f"rem|share_alert_text|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('vip_already_text')} تنبيه VIP", callback_data=f"rem|vip_already_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('btn_share_text')} زر المشاركة", callback_data=f"rem|btn_share_text|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('btn_verify_text')} زر التحقق", callback_data=f"rem|btn_verify_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('btn_vip_text')} زر VIP", callback_data=f"rem|btn_vip_text|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('btn_pay_stars_text')} زر النجوم", callback_data=f"rem|btn_pay_stars_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('btn_pay_alt_text')} زر البديل", callback_data=f"rem|btn_pay_alt_text|{t_clean}"),
            types.InlineKeyboardButton(f"{tag('maintenance_text')} نص الصيانة", callback_data=f"rem|maintenance_text|{t_clean}")
        )
        markup.add(
            types.InlineKeyboardButton("📋 نسخ إعدادات من بوت آخر", callback_data=f"clonecfg_menu|{t_clean}"),
            types.InlineKeyboardButton("🔄 استعادة الإعدادات العامة", callback_data=f"remreset|{t_clean}")
        )
        if t_clean != PRIMARY_BOT_USERNAME:
            markup.add(types.InlineKeyboardButton("🗑️ حذف البوت وتنظيف بياناته", callback_data=f"clone_del_ask|{t_clean}"))
        markup.add(types.InlineKeyboardButton("🔙 رجوع لإدارة البوتات", callback_data="adm_bots_hub"))
        return markup

    # --- لوحة النصوص والتنبيهات الشاملة ---
    def get_texts_keyboard():
        def tag(k):
            return "🎨" if is_custom_setting(k, bot_uname) else "🌍"
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton(f"{tag('welcome_text')} نص الترحيب", callback_data="set_welcome_text"),
            types.InlineKeyboardButton(f"{tag('vip_text')} نص رسالة VIP", callback_data="set_vip_text")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('share_prefix_text')} مقدمة المشاركة", callback_data="set_share_prefix_text"),
            types.InlineKeyboardButton(f"{tag('share_alert_text')} تنبيه المشاركة", callback_data="set_share_alert_text")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('vip_already_text')} تنبيه تكرار VIP", callback_data="set_vip_already_text"),
            types.InlineKeyboardButton(f"{tag('btn_share_text')} زر المشاركة", callback_data="set_btn_share_text")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('btn_verify_text')} زر التحقق", callback_data="set_btn_verify_text"),
            types.InlineKeyboardButton(f"{tag('btn_vip_text')} زر فتح VIP", callback_data="set_btn_vip_text")
        )
        markup.add(
            types.InlineKeyboardButton(f"{tag('btn_pay_stars_text')} زر النجوم", callback_data="set_btn_pay_stars_text"),
            types.InlineKeyboardButton(f"{tag('btn_pay_alt_text')} زر البديل", callback_data="set_btn_pay_alt_text")
        )
        markup.add(
            types.InlineKeyboardButton("🌍 تعديل النصوص العامة (لكل البوتات)", callback_data="adm_global_texts")
        )
        markup.add(
            types.InlineKeyboardButton("🔄 استعادة الافتراضي لهذا البوت", callback_data="reset_bot_texts"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_global_texts_keyboard():
        markup = types.InlineKeyboardMarkup(row_width=2)
        for k in ["welcome_text", "vip_text", "share_prefix_text", "share_alert_text", "vip_already_text",
                  "btn_share_text", "btn_verify_text", "btn_vip_text", "btn_pay_stars_text", "btn_pay_alt_text"]:
            markup.add(types.InlineKeyboardButton(f"🌍 {KEY_LABELS[k]}", callback_data=f"gset_{k}"))
        markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_texts"))
        return markup

    def get_media_keyboard():
        m_type = get_setting("media_type", bot_uname)
        prot = "✅ مفعّلة" if get_setting("protect_content") else "❌ معطّلة"
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"🔄 نوع الترحيب (@{bot_uname_orig}): [{m_type.upper()}]", callback_data="cycle_media_type"),
            types.InlineKeyboardButton("📤 تغيير الوسائط (رابط URL أو ملف)", callback_data="set_media_file"),
            types.InlineKeyboardButton("🌍 رابط وسائط عام (لكل البوتات)", callback_data="gset_media_file"),
            types.InlineKeyboardButton(f"🛡️ حماية المحتوى من النسخ: {prot}", callback_data="tog_protect_content"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_settings_keyboard():
        def tag(k):
            return "🎨" if is_custom_setting(k, bot_uname) else "🌍"
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"{tag('share_link')} رابط المشاركة (@{bot_uname_orig})", callback_data="set_share_link"),
            types.InlineKeyboardButton(f"{tag('vip_stars_url')} رابط الدفع بالنجوم", callback_data="set_vip_stars_url"),
            types.InlineKeyboardButton(f"{tag('alt_pay_url')} رابط الدفع البديل", callback_data="set_alt_pay_url"),
            types.InlineKeyboardButton(f"{tag('vip_price')} سعر VIP (الحالي: {get_setting('vip_price', bot_uname)})", callback_data="set_vip_price"),
            types.InlineKeyboardButton("🌍 تعديل الروابط العامة (لكل البوتات)", callback_data="adm_global_links"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_global_links_keyboard():
        markup = types.InlineKeyboardMarkup(row_width=1)
        for k in ["share_link", "vip_stars_url", "alt_pay_url", "vip_price"]:
            markup.add(types.InlineKeyboardButton(f"🌍 {KEY_LABELS[k]}", callback_data=f"gset_{k}"))
        markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_settings"))
        return markup

    def get_buttons_vis_keyboard():
        def ic(k): return "✅ ظاهر" if get_setting(k) else "❌ مخفي"
        custom_cnt = len(get_setting("custom_buttons") or [])
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"زر المشاركة: {ic('show_btn_share')}", callback_data="tog_show_btn_share"),
            types.InlineKeyboardButton(f"زر التحقق: {ic('show_btn_verify')}", callback_data="tog_show_btn_verify"),
            types.InlineKeyboardButton(f"زر فتح VIP: {ic('show_btn_vip')}", callback_data="tog_show_btn_vip"),
            types.InlineKeyboardButton(f"زر الدفع بالنجوم: {ic('show_btn_pay_stars')}", callback_data="tog_show_btn_pay_stars"),
            types.InlineKeyboardButton(f"زر الدفع البديل: {ic('show_btn_pay_alt')}", callback_data="tog_show_btn_pay_alt"),
            types.InlineKeyboardButton("➕ إضافة زر رابط مخصص", callback_data="cbtn_add_menu"),
            types.InlineKeyboardButton(f"🗑️ حذف زر مخصص (الحالي: {custom_cnt})", callback_data="cbtn_del_menu"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_behavior_keyboard():
        cd = get_setting("cooldown_hours")
        app_st = "✅ مفعّل" if get_setting("auto_approve") else "❌ معطّل"
        mnt_st = "🔴 مفعّل" if get_setting("maintenance_mode") else "🟢 معطّل"
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"⏳ مدة قفل الترحيب/VIP: {cd} ساعة", callback_data="gset_cooldown_hours"),
            types.InlineKeyboardButton(f"✅ القبول التلقائي لطلبات الانضمام: {app_st}", callback_data="tog_auto_approve"),
            types.InlineKeyboardButton(f"🚧 وضع الصيانة العام (كل البوتات): {mnt_st}", callback_data="tog_maintenance_mode"),
            types.InlineKeyboardButton("📝 تعديل رسالة الصيانة العامة", callback_data="gset_maintenance_text"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_notify_keyboard():
        mode_map = {"all": "الكل", "new_only": "الجدد فقط", "off": "إيقاف"}
        n_mode = mode_map.get(get_setting("notify_mode"), "الكل")
        vip_n = "✅ مفعّل" if get_setting("notify_vip_click") else "❌ معطّل"
        ar_st = "✅ مفعّل" if get_setting("auto_reply_enabled") else "❌ معطّل"
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"🔔 إشعارات الدخول: {n_mode}", callback_data="cycle_notify_mode"),
            types.InlineKeyboardButton(f"👑 تنبيه ضغط VIP: {vip_n}", callback_data="tog_notify_vip_click"),
            types.InlineKeyboardButton(f"🤖 الرد الآلي: {ar_st}", callback_data="tog_auto_reply_enabled"),
            types.InlineKeyboardButton("📝 تعديل نص الرد الآلي العام", callback_data="gset_auto_reply_text"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_security_keyboard():
        banned_cnt = len(get_setting("banned_users") or [])
        subs_cnt = len(get_setting("sub_admins") or [])
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"🚫 حظر مستخدم (المحظورون: {banned_cnt})", callback_data="sec_ban_user"),
            types.InlineKeyboardButton("✅ فك حظر مستخدم", callback_data="sec_unban_user"),
            types.InlineKeyboardButton(f"👮 إضافة مشرف مساعد ({subs_cnt})", callback_data="sec_add_sub"),
            types.InlineKeyboardButton("🗑️ إزالة مشرف مساعد", callback_data="sec_del_sub"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_data_keyboard():
        sp = get_setting("bc_sleep")
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("🧹 تحرير المساحة وتنظيف MongoDB", callback_data="adm_optimize_db"),
            types.InlineKeyboardButton("👻 تنظيف صامت للمشتركين المحظورين", callback_data="adm_clean_db"),
            types.InlineKeyboardButton("📤 تصدير نسخة احتياطية (JSON)", callback_data="adm_backup"),
            types.InlineKeyboardButton("📥 استعادة نسخة احتياطية", callback_data="adm_restore_ask"),
            types.InlineKeyboardButton(f"⚡ سرعة الإذاعة ({sp} ثانية)", callback_data="cycle_bc_sleep"),
            types.InlineKeyboardButton("📝 تعديل تذييل الإذاعة الثابت", callback_data="gset_bc_footer"),
            types.InlineKeyboardButton("🔄 تصفير تواريخ المستخدمين", callback_data="confirm_reset_ask"),
            types.InlineKeyboardButton("⚠️ إعادة ضبط المصنع للإعدادات", callback_data="factory_reset_ask"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    # --- لوحة القنوات ---
    def get_channels_hub_keyboard():
        ch_count = channels_col.count_documents({"bot_uname": bot_uname})
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(f"🚀 إرسال إذاعة للقنوات الآن ({ch_count} قناة)", callback_data="ch_bc_start"),
            types.InlineKeyboardButton(f"📋 القنوات المسجلة وإدارتها ({ch_count})", callback_data="ch_list_view"),
            types.InlineKeyboardButton("➕ إضافة قناة يدوياً (ID أو توجيه)", callback_data="ch_add_manual"),
            types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
        )
        return markup

    def get_ch_bc_config_keyboard(session):
        pin_txt = "✅ تثبيت المنشور بالقنوات: مفعّل" if session.get("pin") else "❌ تثبيت المنشور بالقنوات: معطّل"
        btns = session.get("buttons") or []
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(pin_txt, callback_data="chbc_toggle_pin"),
            types.InlineKeyboardButton(f"➕ إضافة زر رابط للمنشور (المضاف: {len(btns)})", callback_data="chbc_add_btn")
        )
        if btns:
            markup.add(types.InlineKeyboardButton("🗑️ مسح الأزرار المضافة", callback_data="chbc_clear_btns"))
        markup.add(
            types.InlineKeyboardButton("📨 المتابعة لإرسال المنشور (نص / وسائط)", callback_data="chbc_ready_send"),
            types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_ch_hub")
        )
        return markup

    def run_channel_broadcast(bc_message_id, session):
        channels = list(channels_col.find({"bot_uname": bot_uname}))
        total_ch = len(channels)
        if total_ch == 0:
            bot_instance.send_message(ADMIN_ID, f"⚠️ لا توجد قنوات مسجلة للبوت @{bot_uname_orig} حالياً.")
            return

        reply_markup = None
        btns = session.get("buttons") or []
        if btns:
            reply_markup = types.InlineKeyboardMarkup(row_width=1)
            for b in btns:
                reply_markup.add(types.InlineKeyboardButton(b["text"], url=b["url"]))

        status_msg = bot_instance.send_message(
            ADMIN_ID,
            f"⏳ **جاري النشر في قنوات @{bot_uname_orig}...** (`{total_ch}` قناة)",
            parse_mode="Markdown"
        )

        success_cnt, fail_cnt = 0, 0
        failed_titles = []

        for ch in channels:
            c_id = ch.get("chat_id")
            c_title = ch.get("title", str(c_id))
            sent = False
            while not sent:
                try:
                    copied = bot_instance.copy_message(
                        chat_id=c_id,
                        from_chat_id=ADMIN_ID,
                        message_id=bc_message_id,
                        reply_markup=reply_markup
                    )
                    if session.get("pin"):
                        try:
                            bot_instance.pin_chat_message(c_id, copied.message_id, disable_notification=True)
                        except Exception:
                            pass
                    success_cnt += 1
                    sent = True
                    time.sleep(0.2)
                except ApiTelegramException as e:
                    if e.error_code == 429:
                        retry_after = int(e.result_json.get("parameters", {}).get("retry_after", 5))
                        time.sleep(retry_after + 1)
                    else:
                        fail_cnt += 1
                        failed_titles.append(c_title)
                        sent = True
                except Exception:
                    fail_cnt += 1
                    failed_titles.append(c_title)
                    sent = True

        try:
            bot_instance.delete_message(ADMIN_ID, status_msg.message_id)
        except Exception:
            pass

        report = (
            f"📣 **تقرير إذاعة القنوات (@{bot_uname_orig}):**\n\n"
            f"✅ تم النشر بنجاح في: `{success_cnt}` قناة\n"
            f"❌ فشل النشر في: `{fail_cnt}` قناة"
        )
        if failed_titles:
            report += "\n⚠️ قنوات تعذر النشر فيها:\n• " + "\n• ".join(failed_titles[:10])

        bot_instance.send_message(ADMIN_ID, report, parse_mode="Markdown", reply_markup=get_channels_hub_keyboard())

    # --- لوحة الإذاعة المتقدمة ---
    def get_bc_config_keyboard(session):
        mode = session.get("mode", "current")
        mode_txt = "🤖 الإرسال عبر: البوت الحالي فقط" if mode == "current" else "🌐 الإرسال عبر: كل البوتات معاً (ذكاء موحد)"
        pin_txt = "✅ تثبيت الرسالة: مفعّل" if session.get("pin") else "❌ تثبيت الرسالة: معطّل"
        btn_txt = f"✅ زر مرفق: {session.get('btn_text')}" if session.get("btn_text") else "➕ إضافة زر رابط للرسالة"
        del_val = session.get("auto_delete", 0)
        del_map = {0: "بدون حذف تلقائي", 3600: "حذف بعد 1 ساعة", 86400: "حذف بعد 24 ساعة"}
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(mode_txt, callback_data="bc_toggle_mode"),
            types.InlineKeyboardButton(pin_txt, callback_data="bc_toggle_pin"),
            types.InlineKeyboardButton(btn_txt, callback_data="bc_add_btn"),
            types.InlineKeyboardButton(f"⏳ {del_map.get(del_val, 'بدون حذف')}", callback_data="bc_cycle_del"),
            types.InlineKeyboardButton("🚀 المتابعة لإرسال رسالة الإذاعة", callback_data="bc_ready_send"),
            types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_home")
        )
        return markup

    def run_advanced_broadcast(bc_message_id, session):
        now = datetime.now()
        segment = session.get("segment", "all")
        mode = session.get("mode", "current")
        sleep_delay = float(get_setting("bc_sleep") or 0.06)

        if segment == "new_24h":
            query = {"joined_at": {"$gte": now - timedelta(hours=24)}}
            seg_name = "المستخدمون الجدد (24 ساعة)"
        elif segment == "vip_interested":
            query = {"clicked_vip": True}
            seg_name = "المهتمون بالـ VIP"
        else:
            query = {}
            seg_name = "جميع المشتركين"

        if mode == "current":
            query["last_bot"] = {"$in": [None, bot_uname]}

        users = list(users_col.find(query, {"user_id": 1, "last_bot": 1}))
        total_users = len(users)
        count, deleted_count, fail_count = 0, 0, 0
        sent_records = []

        reply_markup = None
        if session.get("btn_text") and session.get("btn_url"):
            reply_markup = types.InlineKeyboardMarkup()
            reply_markup.add(types.InlineKeyboardButton(session["btn_text"], url=session["btn_url"]))

        status_msg = bot_instance.send_message(
            ADMIN_ID,
            f"⏳ **بدأت الإذاعة** ({'كل البوتات' if mode == 'all_bots' else f'@{bot_uname_orig}'})\n"
            f"🎯 الفئة: `{seg_name}` ({total_users} مشترك)",
            parse_mode="Markdown"
        )

        footer = get_setting("bc_footer") or ""

        for index, u in enumerate(users):
            target_id = u.get("user_id")
            if not target_id or is_banned(target_id):
                continue

            u_bot_key = clean_bot_key(u.get("last_bot"))
            sender_bot = bot_instance
            if mode == "all_bots" and u_bot_key in active_bot_instances:
                sender_bot = active_bot_instances[u_bot_key]

            sent = False
            while not sent:
                try:
                    if sender_bot == bot_instance:
                        copied = sender_bot.copy_message(
                            chat_id=target_id,
                            from_chat_id=ADMIN_ID,
                            message_id=bc_message_id,
                            reply_markup=reply_markup,
                            protect_content=bool(get_setting("protect_content"))
                        )
                    else:
                        # تمرير الرسالة للبوت الآخر عبر توجيه صامت للأدمن ثم نسخها
                        fwd = sender_bot.forward_message(ADMIN_ID, ADMIN_ID, bc_message_id)
                        copied = sender_bot.copy_message(
                            chat_id=target_id,
                            from_chat_id=ADMIN_ID,
                            message_id=fwd.message_id,
                            reply_markup=reply_markup,
                            protect_content=bool(get_setting("protect_content"))
                        )
                        try:
                            sender_bot.delete_message(ADMIN_ID, fwd.message_id)
                        except Exception:
                            pass

                    if footer:
                        try:
                            sender_bot.send_message(target_id, footer, parse_mode="HTML", disable_web_page_preview=True)
                        except Exception:
                            pass
                    count += 1
                    sent = True
                    if session.get("auto_delete", 0) > 0:
                        sent_records.append((sender_bot, target_id, copied.message_id))
                    if session.get("pin"):
                        try:
                            sender_bot.pin_chat_message(target_id, copied.message_id)
                        except Exception:
                            pass
                    time.sleep(sleep_delay)
                except ApiTelegramException as e:
                    if e.error_code == 429:
                        retry_after = int(e.result_json.get("parameters", {}).get("retry_after", 5))
                        time.sleep(retry_after + 1)
                    elif e.error_code in [400, 403]:
                        users_col.delete_one({"user_id": target_id})
                        deleted_count += 1
                        sent = True
                    else:
                        fail_count += 1
                        sent = True
                except Exception:
                    fail_count += 1
                    sent = True

            if (index + 1) % 250 == 0:
                try:
                    bot_instance.edit_message_text(
                        f"⏳ جاري الإذاعة... ({index + 1}/{total_users})\n✅ نجح: `{count}` | 🗑️ حُذف: `{deleted_count}`",
                        chat_id=ADMIN_ID, message_id=status_msg.message_id, parse_mode="Markdown"
                    )
                except Exception:
                    pass

        bot_instance.send_message(
            ADMIN_ID,
            f"📊 **تقرير الإذاعة:**\n✅ نجح: `{count}`\n🗑️ حُذف (محظور): `{deleted_count}`\n❌ فشل: `{fail_count}`",
            parse_mode="Markdown"
        )

        if session.get("auto_delete", 0) > 0 and sent_records:
            def schedule_deletion(records, delay):
                time.sleep(delay)
                for s_bot, c_id, m_id in records:
                    try:
                        s_bot.delete_message(c_id, m_id)
                        time.sleep(0.05)
                    except Exception:
                        pass
            Thread(target=schedule_deletion, args=(sent_records, session["auto_delete"]), daemon=True).start()

    def run_silent_db_clean():
        users = list(users_col.find({"last_bot": {"$in": [None, bot_uname]}}, {"user_id": 1}))
        deleted, active = 0, 0
        bot_instance.send_message(ADMIN_ID, f"👻 جاري فحص `{len(users)}` سجل تابع لـ @{bot_uname_orig} بصمت...", parse_mode="Markdown")
        for u in users:
            uid = u.get("user_id")
            if not uid:
                users_col.delete_one({"_id": u["_id"]})
                deleted += 1
                continue
            try:
                bot_instance.send_chat_action(uid, "typing")
                active += 1
                time.sleep(0.05)
            except ApiTelegramException as e:
                if e.error_code == 429:
                    time.sleep(int(e.result_json.get("parameters", {}).get("retry_after", 5)) + 1)
                elif e.error_code in [400, 403]:
                    users_col.delete_one({"user_id": uid})
                    deleted += 1
            except Exception:
                pass
        bot_instance.send_message(ADMIN_ID, f"✅ **اكتمل التنظيف (@{bot_uname_orig})!**\n🟢 نشطون: `{active}`\n🗑️ أُزيلوا: `{deleted}`", parse_mode="Markdown")

    # =================================================================
    # معالجة الأزرار التفاعلية (Callbacks)
    # =================================================================
    @bot_instance.callback_query_handler(func=lambda call: True)
    def handle_callbacks(call):
        user_id = call.from_user.id
        chat_id = call.message.chat.id
        if is_banned(user_id):
            return

        if (is_bot_paused(bot_uname) or get_setting("maintenance_mode")) and not is_admin_or_sub(user_id):
            bot_instance.answer_callback_query(call.id, "⚠️ הבוט נמצא כעת בתחזוקה.", show_alert=True)
            return

        t = get_texts()

        if call.data == "check_share":
            bot_instance.answer_callback_query(call.id, t["share_alert"], show_alert=True)

        elif call.data == "show_vip_info":
            now = datetime.now()
            cooldown = int(get_setting("cooldown_hours") or 0)

            if not is_admin_or_sub(user_id):
                user = users_col.find_one({"user_id": user_id})
                users_col.update_one(
                    {"user_id": user_id},
                    {"$set": {"clicked_vip": True, "last_vip_click": now, "last_bot": bot_uname}},
                    upsert=True
                )
                log_metric("vip_clicks")

                if get_setting("notify_vip_click"):
                    m = types.InlineKeyboardMarkup()
                    m.add(types.InlineKeyboardButton("📩 راسله الآن", callback_data=f"reply|{user_id}|{bot_uname}"))
                    notify_admin_central(
                        f"👑 **اهتمام VIP جديد!** | عبر: @{bot_uname_orig}\n"
                        f"👤 المستخدم: {call.from_user.first_name} (`{user_id}`)",
                        reply_markup=m,
                        fallback_bot=bot_instance
                    )

                if cooldown > 0 and user and user.get("last_vip_request"):
                    if now - user.get("last_vip_request") < timedelta(hours=cooldown):
                        bot_instance.answer_callback_query(call.id, t["vip_already"], show_alert=True)
                        return

            try:
                bot_instance.answer_callback_query(call.id)
            except Exception:
                pass

            vip_markup = types.InlineKeyboardMarkup(row_width=1)
            if get_setting("show_btn_pay_stars"):
                vip_markup.add(types.InlineKeyboardButton(t["btn_pay_stars"], url=t["stars_url"]))
            if get_setting("show_btn_pay_alt"):
                vip_markup.add(types.InlineKeyboardButton(t["btn_pay_alt"], url=t["alt_url"]))

            for cb in (get_setting("custom_buttons") or []):
                if cb.get("target") == "vip" and cb.get("text") and cb.get("url"):
                    vip_markup.add(types.InlineKeyboardButton(cb["text"], url=cb["url"]))

            bot_instance.send_message(
                chat_id, t["vip_text"], parse_mode="HTML",
                reply_markup=vip_markup if vip_markup.keyboard else None,
                protect_content=bool(get_setting("protect_content"))
            )
            if not is_admin_or_sub(user_id):
                users_col.update_one({"user_id": user_id}, {"$set": {"last_vip_request": now}}, upsert=True)

        elif is_admin_or_sub(user_id) and call.data.startswith("reply|"):
            parts = call.data.split("|", 2)
            target_id = parts[1]
            via_bot = parts[2] if len(parts) > 2 else bot_uname
            set_state(user_id, "reply_user", {"target_id": target_id, "via_bot": via_bot})
            bot_instance.answer_callback_query(call.id, "✅ أرسل الرد الآن")
            bot_instance.send_message(user_id, f"✍️ اكتب الرد للمستخدم `{target_id}` (سيُرسل عبر @{via_bot}):", parse_mode="Markdown")

        elif user_id == ADMIN_ID and call.data.startswith("quickban|"):
            target_id = int(call.data.split("|")[1])
            banned = get_setting("banned_users") or []
            if target_id not in banned:
                banned.append(target_id)
                update_setting("banned_users", banned)
            bot_instance.answer_callback_query(call.id, f"🚫 تم حظر {target_id}", show_alert=True)

        # =============================================================
        # أوامر المدير الرئيسي فقط
        # =============================================================
        elif user_id == ADMIN_ID:
            if call.data == "adm_home":
                clear_state(ADMIN_ID)
                st_icon = "🔴 متوقف" if is_bot_paused(bot_uname) else "🟢 نشط"
                role_txt = "👑 أساسي" if bot_uname == PRIMARY_BOT_USERNAME else "🤖 احتياطي"
                bot_instance.edit_message_text(
                    f"🛠️ **لوحة التحكم السحابية الذكية**\n"
                    f"📍 البوت المفتوح: @{bot_uname_orig} ({role_txt} | {st_icon})",
                    chat_id, call.message.message_id, reply_markup=get_admin_keyboard(), parse_mode="Markdown"
                )

            elif call.data == "adm_stats":
                now = datetime.now()
                today_str = now.strftime("%Y-%m-%d")
                today_doc = analytics_col.find_one({"date": today_str}) or {}
                total = users_col.count_documents({})
                new_24h = users_col.count_documents({"joined_at": {"$gte": now - timedelta(hours=24)}})
                vip_clicks = users_col.count_documents({"clicked_vip": True})

                bot_pipe = [{"$group": {"_id": "$last_bot", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]
                bot_stats = list(users_col.aggregate(bot_pipe))
                bot_lines = []
                for b in bot_stats:
                    b_key = clean_bot_key(b["_id"])
                    b_vip = users_col.count_documents({"last_bot": b["_id"], "clicked_vip": True})
                    disp = bot_usernames_display.get(b_key, b["_id"] or "غير محدد")
                    bot_lines.append(f"  • @{disp}: `{b['count']}` مشترك (`{b_vip}` VIP)")

                src_pipe = [
                    {"$match": {"source_tag": {"$exists": True, "$ne": None}}},
                    {"$group": {"_id": "$source_tag", "count": {"$sum": 1}}},
                    {"$sort": {"count": -1}},
                    {"$limit": 5}
                ]
                sources = list(users_col.aggregate(src_pipe))
                src_lines = "\n".join([f"  • `{s['_id']}`: `{s['count']}`" for s in sources]) or "  • لا توجد وسوم إحالة بعد"

                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home"))
                bot_instance.edit_message_text(
                    f"📊 **إحصائيات المنظومة السحابية:**\n\n"
                    f"👥 إجمالي المشتركين: `{total}`\n"
                    f"🆕 مشتركو آخر 24 ساعة: `{new_24h}`\n"
                    f"👑 إجمالي مهتمي VIP: `{vip_clicks}`\n"
                    f"📅 نشاط اليوم: `{today_doc.get('new_users', 0)}` جديد | `{today_doc.get('vip_clicks', 0)}` VIP\n\n"
                    f"🤖 **تفصيل الأداء حسب كل بوت:**\n" + ("\n".join(bot_lines) or "  • لا يوجد") + "\n\n"
                    f"🔗 **أعلى مصادر الزيارات:**\n{src_lines}",
                    chat_id, call.message.message_id, reply_markup=markup, parse_mode="Markdown"
                )

            # --- إدارة البوتات ---
            elif call.data == "adm_bots_hub":
                bot_instance.edit_message_text(
                    "🤖 **مركز التحكم بالبوتات السحابية**\n"
                    "اختر أي بوت للتحكم فيه، إيقافه، تخصيصه، أو حذفه وتنظيف بياناته:",
                    chat_id, call.message.message_id, reply_markup=get_bots_hub_keyboard(), parse_mode="Markdown"
                )

            elif call.data.startswith("botmanage|"):
                target_uname = clean_bot_key(call.data.split("|", 1)[1])
                disp = bot_usernames_display.get(target_uname, target_uname)
                paused = is_bot_paused(target_uname)
                online = target_uname in active_bot_instances
                st_str = "🔴 متوقف مؤقتاً" if paused else ("🟢 يعمل الآن" if online else "⛔ غير متصل")
                bot_instance.edit_message_text(
                    f"⚙️ **إعدادات البوت: @{disp}**\n"
                    f"📡 الحالة: **{st_str}**\n"
                    f"_(🌍 = يأخذ من العام | 🎨 = مخصص لهذا البوت)_",
                    chat_id, call.message.message_id,
                    reply_markup=get_single_bot_manage_keyboard(target_uname),
                    parse_mode="Markdown"
                )

            elif call.data.startswith("bottog|"):
                target_uname = clean_bot_key(call.data.split("|", 1)[1])
                disp = bot_usernames_display.get(target_uname, target_uname)
                now_running = toggle_bot_pause(target_uname)
                msg_alert = f"▶️ تم تشغيل @{disp} بنجاح!" if now_running else f"⏸️ تم إيقاف @{disp} مؤقتاً!"
                bot_instance.answer_callback_query(call.id, msg_alert, show_alert=True)
                st_str = "🟢 يعمل الآن" if now_running else "🔴 متوقف مؤقتاً"
                bot_instance.edit_message_text(
                    f"⚙️ **إعدادات البوت: @{disp}**\n"
                    f"📡 الحالة: **{st_str}**\n"
                    f"_(🌍 = يأخذ من العام | 🎨 = مخصص لهذا البوت)_",
                    chat_id, call.message.message_id,
                    reply_markup=get_single_bot_manage_keyboard(target_uname),
                    parse_mode="Markdown"
                )

            elif call.data.startswith("rem|"):
                _, k, target_uname = call.data.split("|", 2)
                t_clean = clean_bot_key(target_uname)
                disp = bot_usernames_display.get(t_clean, t_clean)
                set_state(ADMIN_ID, "remote_edit", {"key": k, "target_bot": t_clean})
                bot_instance.answer_callback_query(call.id)

                curr_val = get_setting(k, t_clean)
                hint = "\n💡 المتغيرات المتاحة: `{first_name}` ، `{price}`" if k in ["welcome_text", "vip_text"] else ""
                m = types.InlineKeyboardMarkup()
                if is_custom_setting(k, t_clean):
                    m.add(types.InlineKeyboardButton("🌍 إعادة هذا الحقل للإعداد العام", callback_data=f"remunset|{k}|{t_clean}"))
                m.add(types.InlineKeyboardButton("❌ إلغاء", callback_data=f"botmanage|{t_clean}"))

                bot_instance.send_message(
                    ADMIN_ID,
                    f"✍️ **تعديل {KEY_LABELS.get(k, k)} للبوت @{disp}:**{hint}\n\n"
                    f"📋 **القيمة الحالية (اضغط للنسخ):**\n<code>{curr_val}</code>",
                    parse_mode="HTML",
                    reply_markup=m
                )

            elif call.data.startswith("remunset|"):
                _, k, target_uname = call.data.split("|", 2)
                t_clean = clean_bot_key(target_uname)
                clear_state(ADMIN_ID)
                unset_single_custom_setting(k, t_clean)
                bot_instance.answer_callback_query(call.id, "✅ تم إرجاعه للإعداد العام!", show_alert=True)
                disp = bot_usernames_display.get(t_clean, t_clean)
                bot_instance.edit_message_text(
                    f"⚙️ **إعدادات البوت: @{disp}**",
                    chat_id, call.message.message_id,
                    reply_markup=get_single_bot_manage_keyboard(t_clean),
                    parse_mode="Markdown"
                )

            elif call.data.startswith("clonecfg_menu|"):
                dst_uname = clean_bot_key(call.data.split("|", 1)[1])
                m = types.InlineKeyboardMarkup(row_width=1)
                all_u = set(active_bot_instances.keys())
                if PRIMARY_BOT_USERNAME:
                    all_u.add(PRIMARY_BOT_USERNAME)
                for c in clones_col.find({}, {"username": 1}):
                    if c.get("username"):
                        all_u.add(clean_bot_key(c["username"]))
                for u in all_u:
                    if u != dst_uname:
                        disp = bot_usernames_display.get(u, u)
                        m.add(types.InlineKeyboardButton(f"📥 نسخ من @{disp}", callback_data=f"clonecfg_do|{u}|{dst_uname}"))
                m.add(types.InlineKeyboardButton("🔙 رجوع", callback_data=f"botmanage|{dst_uname}"))
                bot_instance.edit_message_text(
                    "📋 **اختر البوت الذي تريد نسخ إعداداته المخصصة منه:**",
                    chat_id, call.message.message_id, reply_markup=m, parse_mode="Markdown"
                )

            elif call.data.startswith("clonecfg_do|"):
                _, src_u, dst_u = call.data.split("|", 2)
                copied_cnt = clone_bot_settings(src_u, dst_u)
                bot_instance.answer_callback_query(call.id, f"✅ تم نسخ {copied_cnt} إعداد مخصص بنجاح!", show_alert=True)
                disp = bot_usernames_display.get(dst_u, dst_u)
                bot_instance.edit_message_text(
                    f"⚙️ **إعدادات البوت: @{disp}**",
                    chat_id, call.message.message_id,
                    reply_markup=get_single_bot_manage_keyboard(dst_u),
                    parse_mode="Markdown"
                )

            elif call.data.startswith("remreset|"):
                target_uname = clean_bot_key(call.data.split("|", 1)[1])
                reset_bot_custom_config(target_uname)
                bot_instance.answer_callback_query(call.id, "✅ تمت استعادة الإعدادات العامة لهذا البوت!", show_alert=True)
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_single_bot_manage_keyboard(target_uname))

            elif call.data == "clone_add":
                set_state(ADMIN_ID, "add_clone_token")
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(ADMIN_ID, "🤖 أرسل الآن **توكن البوت الجديد (Bot Token)** من @BotFather لتشغيله فوراً:")

            elif call.data.startswith("clone_del_ask|"):
                uname = clean_bot_key(call.data.split("|", 1)[1])
                disp = bot_usernames_display.get(uname, uname)
                u_cnt = users_col.count_documents({"last_bot": {"$regex": f"^{uname}$", "$options": "i"}})
                ch_cnt = channels_col.count_documents({"bot_uname": {"$regex": f"^{uname}$", "$options": "i"}})
                m = types.InlineKeyboardMarkup(row_width=1)
                m.add(
                    types.InlineKeyboardButton(f"📦 حذف البوت + نقل ({u_cnt}) مشترك للأساسي", callback_data=f"clone_del_do|{uname}|migrate"),
                    types.InlineKeyboardButton(f"🗑️ حذف البوت + مسح ({u_cnt}) مشترك لتوفير المساحة", callback_data=f"clone_del_do|{uname}|delete"),
                    types.InlineKeyboardButton("❌ إلغاء", callback_data=f"botmanage|{uname}")
                )
                bot_instance.edit_message_text(
                    f"⚠️ **تأكيد حذف البوت @{disp} نهائياً:**\n\n"
                    f"سيتم مسح التوكن، الإعدادات المخصصة، و (`{ch_cnt}`) قناة مرتبطة به تلقائياً.\n"
                    f"كيف تريد التعامل مع مشتركيه (`{u_cnt}`)؟",
                    chat_id, call.message.message_id, reply_markup=m, parse_mode="Markdown"
                )

            elif call.data.startswith("clone_del_do|"):
                _, uname, action = call.data.split("|", 2)
                res = purge_bot_completely(uname, user_action=action)
                bot_instance.answer_callback_query(
                    call.id,
                    f"🗑️ تم الحذف! (حُذفت {res['channels_deleted']} قناة | عولج {res['users_affected']} مشترك)",
                    show_alert=True
                )
                bot_instance.edit_message_text(
                    "🤖 **مركز التحكم بالبوتات السحابية**",
                    chat_id, call.message.message_id, reply_markup=get_bots_hub_keyboard(), parse_mode="Markdown"
                )

            # --- الأقسام الفرعية للإعدادات ---
            elif call.data == "adm_texts":
                bot_instance.edit_message_text(
                    f"📝 **النصوص والتنبيهات لـ (@{bot_uname_orig})**\n_(🌍 عام | 🎨 مخصص لهذا البوت)_",
                    chat_id, call.message.message_id, reply_markup=get_texts_keyboard(), parse_mode="Markdown"
                )
            elif call.data == "adm_global_texts":
                bot_instance.edit_message_text(
                    "🌍 **تعديل النصوص العامة الافتراضية**\n_(تُطبق على أي بوت لا يملك نصاً مخصصاً)_",
                    chat_id, call.message.message_id, reply_markup=get_global_texts_keyboard(), parse_mode="Markdown"
                )
            elif call.data == "reset_bot_texts":
                reset_bot_custom_config(bot_uname)
                bot_instance.answer_callback_query(call.id, f"✅ تمت استعادة إعدادات @{bot_uname_orig} العامة!", show_alert=True)
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_texts_keyboard())

            elif call.data == "adm_settings":
                bot_instance.edit_message_text(
                    f"🔗 **الروابط والأسعار لـ (@{bot_uname_orig})**",
                    chat_id, call.message.message_id, reply_markup=get_settings_keyboard(), parse_mode="Markdown"
                )
            elif call.data == "adm_global_links":
                bot_instance.edit_message_text(
                    "🌍 **تعديل الروابط والأسعار العامة (لكل البوتات)**",
                    chat_id, call.message.message_id, reply_markup=get_global_links_keyboard(), parse_mode="Markdown"
                )

            elif call.data == "adm_media":
                bot_instance.edit_message_text(
                    f"🎬 **الوسائط والحماية لـ (@{bot_uname_orig})**\n💡 يفضل رابط URL مباشر ليعمل على كل البوتات دون مشاكل.",
                    chat_id, call.message.message_id, reply_markup=get_media_keyboard(), parse_mode="Markdown"
                )
            elif call.data == "adm_buttons_vis":
                bot_instance.edit_message_text("👁️ **إدارة الأزرار الظاهرة**", chat_id, call.message.message_id, reply_markup=get_buttons_vis_keyboard(), parse_mode="Markdown")
            elif call.data == "adm_behavior":
                bot_instance.edit_message_text("⏱️ **التوقيت والصيانة**", chat_id, call.message.message_id, reply_markup=get_behavior_keyboard(), parse_mode="Markdown")
            elif call.data == "adm_notify":
                bot_instance.edit_message_text("🔔 **الإشعارات والرد الآلي**", chat_id, call.message.message_id, reply_markup=get_notify_keyboard(), parse_mode="Markdown")
            elif call.data == "adm_security":
                bot_instance.edit_message_text("🛡️ **الأمان والمشرفون**", chat_id, call.message.message_id, reply_markup=get_security_keyboard(), parse_mode="Markdown")
            elif call.data == "adm_data":
                bot_instance.edit_message_text("💾 **إدارة قاعدة البيانات والمساحة**", chat_id, call.message.message_id, reply_markup=get_data_keyboard(), parse_mode="Markdown")

            # --- تعديل إعداد خاص بالبوت الحالي (set_) أو عام لكل البوتات (gset_) ---
            elif call.data.startswith("set_") or call.data.startswith("gset_"):
                is_global = call.data.startswith("gset_")
                key = call.data.split("_", 1)[1]
                target_b = None if is_global else (bot_uname if key in PER_BOT_KEYS else None)
                set_state(ADMIN_ID, "edit_setting", {"key": key, "target_bot": target_b})
                bot_instance.answer_callback_query(call.id)

                curr_val = get_setting(key, target_b)
                scope_note = "🌍 (عام لجميع البوتات)" if not target_b else f"🎨 (مخصص للبوت @{bot_uname_orig} فقط)"
                hint = "\n💡 المتغيرات المتاحة: `{first_name}` ، `{price}`" if key in ["welcome_text", "vip_text"] else ""

                bot_instance.send_message(
                    ADMIN_ID,
                    f"✍️ **تعديل {KEY_LABELS.get(key, key)}** {scope_note}{hint}\n\n"
                    f"📋 **القيمة الحالية (اضغط للنسخ):**\n<code>{curr_val}</code>",
                    parse_mode="HTML"
                )

            # --- الأزرار المخصصة ---
            elif call.data == "cbtn_add_menu":
                m = types.InlineKeyboardMarkup(row_width=1)
                m.add(
                    types.InlineKeyboardButton("👋 إضافة زر في الترحيب", callback_data="cbtn_target_welcome"),
                    types.InlineKeyboardButton("👑 إضافة زر في VIP", callback_data="cbtn_target_vip"),
                    types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_buttons_vis")
                )
                bot_instance.edit_message_text("➕ اختر مكان الزر:", chat_id, call.message.message_id, reply_markup=m)

            elif call.data in ["cbtn_target_welcome", "cbtn_target_vip"]:
                target = "welcome" if call.data == "cbtn_target_welcome" else "vip"
                set_state(ADMIN_ID, f"cbtn_add_{target}")
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(ADMIN_ID, "🔗 أرسل **نص الزر | الرابط**\nمثال: `🎬 عينة | https://t.me/YourChannel`", parse_mode="Markdown")

            elif call.data == "cbtn_del_menu":
                cbtns = get_setting("custom_buttons") or []
                if not cbtns:
                    bot_instance.answer_callback_query(call.id, "⚠️ لا توجد أزرار مخصصة.", show_alert=True)
                    return
                m = types.InlineKeyboardMarkup(row_width=1)
                for idx, cb in enumerate(cbtns):
                    m.add(types.InlineKeyboardButton(f"🗑️ {cb.get('text')}", callback_data=f"cbtn_del_{idx}"))
                m.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_buttons_vis"))
                bot_instance.edit_message_text("🗑️ اضغط لحذف الزر:", chat_id, call.message.message_id, reply_markup=m)

            elif call.data.startswith("cbtn_del_"):
                idx = int(call.data.split("_")[-1])
                cbtns = get_setting("custom_buttons") or []
                if 0 <= idx < len(cbtns):
                    cbtns.pop(idx)
                    update_setting("custom_buttons", cbtns)
                bot_instance.edit_message_text("👁️ **إدارة الأزرار الظاهرة**", chat_id, call.message.message_id, reply_markup=get_buttons_vis_keyboard(), parse_mode="Markdown")

            # --- التبديلات السريعة ---
            elif call.data.startswith("tog_"):
                key = call.data.replace("tog_", "")
                update_setting(key, not bool(get_setting(key)))
                bot_instance.answer_callback_query(call.id, "✅ تم التحديث!")
                if key.startswith("show_btn_"):
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_buttons_vis_keyboard())
                elif key == "protect_content":
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_media_keyboard())
                elif key in ["auto_approve", "maintenance_mode"]:
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_behavior_keyboard())
                elif key in ["notify_vip_click", "auto_reply_enabled"]:
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_notify_keyboard())

            elif call.data == "cycle_media_type":
                order = ["video", "photo", "animation", "text"]
                curr = get_setting("media_type", bot_uname)
                nxt = order[(order.index(curr) + 1) % len(order)] if curr in order else "video"
                update_setting("media_type", nxt, bot_uname)
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_media_keyboard())

            elif call.data == "cycle_notify_mode":
                order = ["all", "new_only", "off"]
                curr = get_setting("notify_mode")
                nxt = order[(order.index(curr) + 1) % len(order)] if curr in order else "all"
                update_setting("notify_mode", nxt)
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_notify_keyboard())

            elif call.data == "cycle_bc_sleep":
                order = [0.06, 0.1, 0.2]
                curr = float(get_setting("bc_sleep") or 0.06)
                nxt = order[(order.index(curr) + 1) % len(order)] if curr in order else 0.06
                update_setting("bc_sleep", nxt)
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_data_keyboard())

            elif call.data in ["sec_ban_user", "sec_unban_user", "sec_add_sub", "sec_del_sub"]:
                set_state(ADMIN_ID, call.data)
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(ADMIN_ID, "🆔 أرسل رقم الـ ID الآن:")

            # --- الصيانة وتوفير المساحة ---
            elif call.data == "adm_optimize_db":
                res = optimize_mongodb_storage()
                bot_instance.answer_callback_query(
                    call.id,
                    f"🧹 تم التنظيف! ({res['orphan_channels']} قناة يتيمة | {res['orphan_settings']} إعداد قديم | {res['old_states']} حالة)",
                    show_alert=True
                )

            elif call.data == "adm_backup":
                bot_instance.answer_callback_query(call.id, "⏳ جاري التجهيز...")
                all_users = list(users_col.find({}, {"_id": 0}))
                for u in all_users:
                    for k, v in u.items():
                        if isinstance(v, datetime):
                            u[k] = v.isoformat()
                bio = io.BytesIO(json.dumps(all_users, ensure_ascii=False, indent=2).encode("utf-8"))
                bio.name = f"backup_{datetime.now().strftime('%Y_%m_%d')}.json"
                bot_instance.send_document(ADMIN_ID, bio, caption=f"💾 نسخة احتياطية (`{len(all_users)}` سجل)", parse_mode="Markdown")

            elif call.data == "adm_restore_ask":
                set_state(ADMIN_ID, "restore_json")
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(ADMIN_ID, "📥 أرسل ملف `.json` الآن:")

            elif call.data == "adm_clean_db":
                bot_instance.answer_callback_query(call.id, "👻 بدأ الفحص الصامت...")
                Thread(target=run_silent_db_clean, daemon=True).start()

            elif call.data == "confirm_reset_ask":
                m = types.InlineKeyboardMarkup()
                m.add(types.InlineKeyboardButton("✅ نعم، صفّر", callback_data="confirm_reset"), types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_data"))
                bot_instance.edit_message_text("⚠️ تأكيد تصفير تواريخ المستخدمين؟", chat_id, call.message.message_id, reply_markup=m)

            elif call.data == "confirm_reset":
                users_col.update_many({}, {"$unset": {"last_welcome": "", "last_vip_request": ""}})
                bot_instance.edit_message_text("✅ تم التصفير.", chat_id, call.message.message_id, reply_markup=get_data_keyboard())

            elif call.data == "factory_reset_ask":
                m = types.InlineKeyboardMarkup()
                m.add(types.InlineKeyboardButton("⚠️ نعم، استعادة", callback_data="factory_reset_do"), types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_data"))
                bot_instance.edit_message_text("⚠️ استعادة الإعدادات الافتراضية؟", chat_id, call.message.message_id, reply_markup=m)

            elif call.data == "factory_reset_do":
                settings_col.delete_one({"_id": "bot_config"})
                reload_settings_cache()
                bot_instance.edit_message_text("✅ تمت الاستعادة!", chat_id, call.message.message_id, reply_markup=get_admin_keyboard())

            # --- القنوات ---
            elif call.data == "adm_ch_hub":
                clear_state(ADMIN_ID)
                bot_instance.edit_message_text(
                    f"📣 **إدارة وإذاعة القنوات (@{bot_uname_orig})**\n"
                    "يتم التقاط أي قناة ترفع فيها البوت مشرفاً تلقائياً:",
                    chat_id, call.message.message_id, reply_markup=get_channels_hub_keyboard(), parse_mode="Markdown"
                )

            elif call.data == "ch_list_view":
                chs = list(channels_col.find({"bot_uname": bot_uname}))
                if not chs:
                    bot_instance.answer_callback_query(call.id, "⚠️ لا توجد قنوات مسجلة لهذا البوت بعد.", show_alert=True)
                    return
                m = types.InlineKeyboardMarkup(row_width=1)
                for ch in chs:
                    title = ch.get("title", str(ch["chat_id"]))
                    m.add(types.InlineKeyboardButton(f"🗑️ حذف: {title}", callback_data=f"ch_del|{ch['chat_id']}"))
                m.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_ch_hub"))
                bot_instance.edit_message_text(
                    f"📋 **القنوات المسجلة للبوت @{bot_uname_orig} ({len(chs)}):**",
                    chat_id, call.message.message_id, reply_markup=m, parse_mode="Markdown"
                )

            elif call.data.startswith("ch_del|"):
                c_id = int(call.data.split("|", 1)[1])
                channels_col.delete_one({"chat_id": c_id, "bot_uname": bot_uname})
                bot_instance.answer_callback_query(call.id, "✅ تم حذف القناة.")
                chs = list(channels_col.find({"bot_uname": bot_uname}))
                if not chs:
                    bot_instance.edit_message_text(
                        f"📣 **إدارة وإذاعة القنوات (@{bot_uname_orig})**",
                        chat_id, call.message.message_id, reply_markup=get_channels_hub_keyboard(), parse_mode="Markdown"
                    )
                else:
                    m = types.InlineKeyboardMarkup(row_width=1)
                    for ch in chs:
                        title = ch.get("title", str(ch["chat_id"]))
                        m.add(types.InlineKeyboardButton(f"🗑️ حذف: {title}", callback_data=f"ch_del|{ch['chat_id']}"))
                    m.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_ch_hub"))
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=m)

            elif call.data == "ch_add_manual":
                set_state(ADMIN_ID, "ch_wait_manual")
                bot_instance.answer_callback_query(call.id)
                bot_instance.send_message(
                    ADMIN_ID,
                    "➕ **إضافة قناة يدوياً:**\nأرسل معرّف القناة `-100...` أو `@username` أو أعد توجيه رسالة منها:",
                    parse_mode="Markdown"
                )

            elif call.data == "ch_bc_start":
                if channels_col.count_documents({"bot_uname": bot_uname}) == 0:
                    bot_instance.answer_callback_query(call.id, "⚠️ أضف قناة واحدة على الأقل أولاً!", show_alert=True)
                    return
                sess = {"pin": False, "buttons": []}
                set_state(ADMIN_ID, "chbc_config", sess)
                bot_instance.edit_message_text(
                    f"🎛️ **تجهيز منشور القنوات (@{bot_uname_orig}):**",
                    chat_id, call.message.message_id, reply_markup=get_ch_bc_config_keyboard(sess), parse_mode="Markdown"
                )

            elif call.data in ["chbc_toggle_pin", "chbc_add_btn", "chbc_clear_btns", "chbc_ready_send"]:
                st = get_state(ADMIN_ID)
                if not st or not st.get("data"):
                    return
                sess = st["data"]
                if call.data == "chbc_toggle_pin":
                    sess["pin"] = not sess.get("pin", False)
                    set_state(ADMIN_ID, "chbc_config", sess)
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_ch_bc_config_keyboard(sess))
                elif call.data == "chbc_clear_btns":
                    sess["buttons"] = []
                    set_state(ADMIN_ID, "chbc_config", sess)
                    bot_instance.answer_callback_query(call.id, "🗑️ تم مسح الأزرار.")
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_ch_bc_config_keyboard(sess))
                elif call.data == "chbc_add_btn":
                    set_state(ADMIN_ID, "chbc_wait_btn", sess)
                    bot_instance.answer_callback_query(call.id)
                    bot_instance.send_message(ADMIN_ID, "🔗 أرسل **نص الزر | الرابط**:", parse_mode="Markdown")
                elif call.data == "chbc_ready_send":
                    set_state(ADMIN_ID, "chbc_wait_msg", sess)
                    bot_instance.answer_callback_query(call.id)
                    bot_instance.send_message(ADMIN_ID, "📨 **أرسل الآن المنشور للقنوات:**", parse_mode="Markdown")

            # --- الإذاعة للمشتركين ---
            elif call.data == "adm_bc_start":
                markup = types.InlineKeyboardMarkup(row_width=1)
                markup.add(
                    types.InlineKeyboardButton("👥 جميع المشتركين", callback_data="bc_seg_all"),
                    types.InlineKeyboardButton("🆕 المشتركون الجدد (24 ساعة)", callback_data="bc_seg_new_24h"),
                    types.InlineKeyboardButton("👑 المهتمون بالـ VIP فقط", callback_data="bc_seg_vip_interested"),
                    types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_home")
                )
                bot_instance.edit_message_text("📢 **اختر الفئة المستهدفة:**", chat_id, call.message.message_id, reply_markup=markup, parse_mode="Markdown")

            elif call.data.startswith("bc_seg_"):
                seg = call.data.replace("bc_seg_", "")
                sess = {"segment": seg, "mode": "current", "pin": False, "btn_text": None, "btn_url": None, "auto_delete": 0}
                set_state(ADMIN_ID, "bc_config", sess)
                bot_instance.edit_message_text("🎛️ **خيارات الإذاعة المتقدمة:**", chat_id, call.message.message_id, reply_markup=get_bc_config_keyboard(sess), parse_mode="Markdown")

            elif call.data in ["bc_toggle_mode", "bc_toggle_pin", "bc_cycle_del", "bc_add_btn", "bc_ready_send"]:
                st = get_state(ADMIN_ID)
                if not st or not st.get("data"):
                    return
                sess = st["data"]
                if call.data == "bc_toggle_mode":
                    sess["mode"] = "all_bots" if sess.get("mode") == "current" else "current"
                    set_state(ADMIN_ID, "bc_config", sess)
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_bc_config_keyboard(sess))
                elif call.data == "bc_toggle_pin":
                    sess["pin"] = not sess.get("pin", False)
                    set_state(ADMIN_ID, "bc_config", sess)
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_bc_config_keyboard(sess))
                elif call.data == "bc_cycle_del":
                    curr = sess.get("auto_delete", 0)
                    sess["auto_delete"] = 3600 if curr == 0 else (86400 if curr == 3600 else 0)
                    set_state(ADMIN_ID, "bc_config", sess)
                    bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=get_bc_config_keyboard(sess))
                elif call.data == "bc_add_btn":
                    set_state(ADMIN_ID, "bc_wait_btn", sess)
                    bot_instance.answer_callback_query(call.id)
                    bot_instance.send_message(ADMIN_ID, "🔗 أرسل `نص الزر | الرابط`:", parse_mode="Markdown")
                elif call.data == "bc_ready_send":
                    set_state(ADMIN_ID, "bc_wait_msg", sess)
                    bot_instance.answer_callback_query(call.id)
                    bot_instance.send_message(ADMIN_ID, "📨 **أرسل الآن رسالة الإذاعة:**", parse_mode="Markdown")

    # =================================================================
    # معالجة رسائل المدير والمشرفين
    # =================================================================
    @bot_instance.message_handler(func=lambda message: is_admin_or_sub(message.chat.id), content_types=["text", "photo", "video", "animation", "document", "voice", "audio"])
    def handle_admin_messages(message):
        uid = message.chat.id
        st_doc = get_state(uid)

        if uid == ADMIN_ID and st_doc:
            state = st_doc.get("state")
            data = st_doc.get("data", {})

            # 1. حفظ تعديل إعداد (محلي أو عام) مع فاحص HTML
            if state == "edit_setting":
                key = data.get("key")
                target_b = data.get("target_bot")

                if key == "media_file":
                    clear_state(ADMIN_ID)
                    if message.content_type == "video":
                        update_setting("media_file", message.video.file_id, target_b)
                        update_setting("media_type", "video", target_b)
                    elif message.content_type == "photo":
                        update_setting("media_file", message.photo[-1].file_id, target_b)
                        update_setting("media_type", "photo", target_b)
                    elif message.content_type == "animation":
                        update_setting("media_file", message.animation.file_id, target_b)
                        update_setting("media_type", "animation", target_b)
                    elif message.content_type == "text":
                        update_setting("media_file", message.text.strip(), target_b)
                    bot_instance.reply_to(message, "✅ تم تحديث الوسائط بنجاح!", reply_markup=get_media_keyboard())
                    return

                if message.content_type == "text":
                    val = extract_html_with_custom_emojis(message) if key in HTML_KEYS else message.text.strip()
                    if key == "cooldown_hours":
                        val = int(val) if val.isdigit() else 24
                    elif key == "bc_footer" and val == "حذف":
                        val = ""

                    # فحص صحة HTML قبل الحفظ لمنع الأخطاء
                    if key in HTML_KEYS and val:
                        ok, err = validate_telegram_html(bot_instance, ADMIN_ID, val)
                        if not ok:
                            bot_instance.reply_to(
                                message,
                                f"❌ **خطأ في تنسيق HTML! لم يتم الحفظ.**\n"
                                f"تأكد من إغلاق الوسوم مثل `<b>...</b>` بشكل صحيح:\n`{err}`",
                                parse_mode="Markdown"
                            )
                            return

                    clear_state(ADMIN_ID)
                    update_setting(key, val, target_b)
                    scope_msg = f"للبوت (@{bot_uname_orig}) فقط" if target_b else "بشكل عام لجميع البوتات"
                    bot_instance.reply_to(message, f"✅ تم حفظ **{KEY_LABELS.get(key, key)}** {scope_msg}!", parse_mode="Markdown", reply_markup=get_admin_keyboard())
                return

            # 2. التعديل عن بُعد لأي بوت من مركز إدارة البوتات
            if state == "remote_edit":
                key = data.get("key")
                target_bot = data.get("target_bot")
                disp = bot_usernames_display.get(target_bot, target_bot)

                if key == "media_file":
                    clear_state(ADMIN_ID)
                    if message.content_type == "video":
                        update_setting("media_file", message.video.file_id, target_bot)
                        update_setting("media_type", "video", target_bot)
                    elif message.content_type == "photo":
                        update_setting("media_file", message.photo[-1].file_id, target_bot)
                        update_setting("media_type", "photo", target_bot)
                    elif message.content_type == "animation":
                        update_setting("media_file", message.animation.file_id, target_bot)
                        update_setting("media_type", "animation", target_bot)
                    elif message.content_type == "text":
                        update_setting("media_file", message.text.strip(), target_bot)
                    bot_instance.reply_to(message, f"✅ تم تحديث الوسائط للبوت **@{disp}**!", parse_mode="Markdown", reply_markup=get_single_bot_manage_keyboard(target_bot))
                    return

                if message.content_type == "text":
                    val = extract_html_with_custom_emojis(message) if key in HTML_KEYS else message.text.strip()
                    if key in HTML_KEYS and val:
                        ok, err = validate_telegram_html(bot_instance, ADMIN_ID, val)
                        if not ok:
                            bot_instance.reply_to(message, f"❌ **خطأ في تنسيق HTML! لم يتم الحفظ:**\n`{err}`", parse_mode="Markdown")
                            return
                    clear_state(ADMIN_ID)
                    update_setting(key, val, target_bot)
                    bot_instance.reply_to(
                        message,
                        f"✅ تم تخصيص **{KEY_LABELS.get(key, key)}** للبوت **@{disp}** بنجاح!",
                        parse_mode="Markdown",
                        reply_markup=get_single_bot_manage_keyboard(target_bot)
                    )
                return

            # 3. إضافة بوت احتياطي جديد
            if state == "add_clone_token" and message.content_type == "text":
                new_token = message.text.strip()
                clear_state(ADMIN_ID)
                try:
                    test_bot = telebot.TeleBot(new_token)
                    info = test_bot.get_me()
                    c_uname = clean_bot_key(info.username)
                    if c_uname in active_bot_instances:
                        bot_instance.reply_to(message, f"⚠️ البوت **@{info.username}** يعمل بالفعل في السيرفر!", parse_mode="Markdown")
                        return
                    clones_col.update_one(
                        {"username": info.username},
                        {"$set": {"token": new_token, "username": info.username, "added_at": datetime.now()}},
                        upsert=True
                    )
                    Thread(target=launch_bot_polling, args=(new_token, False), daemon=True).start()
                    bot_instance.reply_to(message, f"🚀 تم تشغيل البوت الاحتياطي **@{info.username}** بنجاح!", parse_mode="Markdown", reply_markup=get_bots_hub_keyboard())
                except Exception as e:
                    bot_instance.reply_to(message, f"❌ التوكن غير صالح: `{e}`", parse_mode="Markdown")
                return

            # 4. إضافة قناة يدوياً
            if state == "ch_wait_manual":
                target_chat = None
                if message.forward_from_chat and message.forward_from_chat.type == "channel":
                    target_chat = message.forward_from_chat.id
                elif message.content_type == "text":
                    txt = message.text.strip()
                    target_chat = int(txt) if (txt.startswith("-") and txt[1:].isdigit()) else txt

                if not target_chat:
                    bot_instance.reply_to(message, "⚠️ أرسل ID قناة صحيح أو أعد توجيه رسالة منها.")
                    return

                try:
                    chat_info = bot_instance.get_chat(target_chat)
                    bot_info = bot_instance.get_me()
                    member = bot_instance.get_chat_member(chat_info.id, bot_info.id)
                    if member.status != "administrator":
                        bot_instance.reply_to(message, f"⚠️ البوت @{bot_uname_orig} ليس مشرفاً في **{chat_info.title}**!", parse_mode="Markdown")
                        return
                    clear_state(ADMIN_ID)
                    channels_col.update_one(
                        {"chat_id": chat_info.id, "bot_uname": bot_uname},
                        {"$set": {
                            "title": chat_info.title or "قناة بدون اسم",
                            "username": chat_info.username,
                            "added_at": datetime.now()
                        }},
                        upsert=True
                    )
                    bot_instance.reply_to(message, f"✅ تم إضافة **{chat_info.title}** بنجاح!", parse_mode="Markdown", reply_markup=get_channels_hub_keyboard())
                except Exception as e:
                    bot_instance.reply_to(message, f"❌ تعذر الوصول للقناة:\n`{e}`", parse_mode="Markdown")
                return

            if state == "chbc_wait_btn" and message.content_type == "text":
                if "|" not in message.text:
                    bot_instance.reply_to(message, "⚠️ استخدم `|` بين نص الزر والرابط.")
                    return
                btn_text, btn_url = [x.strip() for x in message.text.split("|", 1)]
                btns = data.get("buttons") or []
                btns.append({"text": btn_text, "url": btn_url})
                data["buttons"] = btns
                set_state(ADMIN_ID, "chbc_config", data)
                bot_instance.reply_to(message, f"✅ تم إضافة الزر (**{btn_text}**):", parse_mode="Markdown", reply_markup=get_ch_bc_config_keyboard(data))
                return

            if state == "chbc_wait_msg":
                clear_state(ADMIN_ID)
                Thread(target=run_channel_broadcast, args=(message.message_id, data), daemon=True).start()
                return

            if state in ["cbtn_add_welcome", "cbtn_add_vip"] and message.content_type == "text":
                if "|" not in message.text:
                    bot_instance.reply_to(message, "⚠️ استخدم `|` بين النص والرابط.")
                    return
                btn_text, btn_url = [x.strip() for x in message.text.split("|", 1)]
                clear_state(ADMIN_ID)
                target = "welcome" if state == "cbtn_add_welcome" else "vip"
                cbtns = get_setting("custom_buttons") or []
                cbtns.append({"target": target, "text": btn_text, "url": btn_url})
                update_setting("custom_buttons", cbtns)
                bot_instance.reply_to(message, f"✅ تمت إضافة **{btn_text}**!", parse_mode="Markdown", reply_markup=get_buttons_vis_keyboard())
                return

            if state == "restore_json" and message.content_type == "document":
                clear_state(ADMIN_ID)
                try:
                    file_info = bot_instance.get_file(message.document.file_id)
                    records = json.loads(bot_instance.download_file(file_info.file_path).decode("utf-8"))
                    restored = 0
                    for r in records:
                        if "user_id" in r:
                            for dt_key in ["joined_at", "last_welcome", "last_vip_request", "last_vip_click"]:
                                if isinstance(r.get(dt_key), str):
                                    try:
                                        r[dt_key] = datetime.fromisoformat(r[dt_key])
                                    except Exception:
                                        pass
                            users_col.update_one({"user_id": r["user_id"]}, {"$set": r}, upsert=True)
                            restored += 1
                    bot_instance.reply_to(message, f"✅ تمت استعادة `{restored}` سجل!", parse_mode="Markdown", reply_markup=get_admin_keyboard())
                except Exception as e:
                    bot_instance.reply_to(message, f"❌ خطأ: {e}")
                return

            if state in ["sec_ban_user", "sec_unban_user", "sec_add_sub", "sec_del_sub"] and message.content_type == "text":
                clear_state(ADMIN_ID)
                try:
                    target_uid = int(message.text.strip())
                    if state == "sec_ban_user":
                        lst = get_setting("banned_users") or []
                        if target_uid not in lst:
                            lst.append(target_uid)
                        update_setting("banned_users", lst)
                    elif state == "sec_unban_user":
                        update_setting("banned_users", [x for x in (get_setting("banned_users") or []) if x != target_uid])
                    elif state == "sec_add_sub":
                        lst = get_setting("sub_admins") or []
                        if target_uid not in lst:
                            lst.append(target_uid)
                        update_setting("sub_admins", lst)
                    elif state == "sec_del_sub":
                        update_setting("sub_admins", [x for x in (get_setting("sub_admins") or []) if x != target_uid])
                    bot_instance.reply_to(message, "✅ تم التحديث!", reply_markup=get_security_keyboard())
                except Exception:
                    bot_instance.reply_to(message, "⚠️ أرسل ID صحيح.")
                return

            if state == "bc_wait_btn" and message.content_type == "text":
                if "|" in message.text:
                    parts = message.text.split("|", 1)
                    data["btn_text"], data["btn_url"] = parts[0].strip(), parts[1].strip()
                    set_state(ADMIN_ID, "bc_config", data)
                    bot_instance.send_message(ADMIN_ID, "✅ تم إضافة الزر!", reply_markup=get_bc_config_keyboard(data))
                return

            if state == "bc_wait_msg":
                clear_state(ADMIN_ID)
                Thread(target=run_advanced_broadcast, args=(message.message_id, data), daemon=True).start()
                return

        # الرد الذكي العابر للبوتات (للمدير والمشرفين المساعدين)
        if st_doc and st_doc.get("state") == "reply_user":
            data = st_doc.get("data", {})
            clear_state(uid)
            target_id = data.get("target_id")
            via_bot_uname = clean_bot_key(data.get("via_bot", bot_uname))
            sender_instance = active_bot_instances.get(via_bot_uname) or bot_instance

            try:
                if sender_instance == bot_instance:
                    sender_instance.copy_message(
                        chat_id=target_id, from_chat_id=uid, message_id=message.message_id,
                        protect_content=bool(get_setting("protect_content"))
                    )
                else:
                    if message.content_type == "text":
                        sender_instance.send_message(target_id, message.html_text, parse_mode="HTML", protect_content=bool(get_setting("protect_content")))
                    else:
                        fwd = sender_instance.forward_message(uid, uid, message.message_id)
                        sender_instance.copy_message(target_id, uid, fwd.message_id, protect_content=bool(get_setting("protect_content")))
                        try:
                            sender_instance.delete_message(uid, fwd.message_id)
                        except Exception:
                            pass

                bot_instance.reply_to(message, f"✅ تم إرسال الرد إلى `{target_id}` عبر @{via_bot_uname}!", parse_mode="Markdown")
            except Exception as e:
                bot_instance.reply_to(message, f"❌ فشل الإرسال: {e}")
            return

        if uid == ADMIN_ID and message.reply_to_message and message.content_type == "text" and (message.text in ["/bc", "/broadcast", "إذاعة", "اذاعة"]):
            quick_session = {"segment": "all", "mode": "current", "pin": False, "btn_text": None, "btn_url": None, "auto_delete": 0}
            Thread(target=run_advanced_broadcast, args=(message.reply_to_message.message_id, quick_session), daemon=True).start()

    # =================================================================
    # توجيه رسائل المستخدمين العاديين مباشرة إلى غرفة العمليات
    # =================================================================
    @bot_instance.message_handler(func=lambda message: not is_admin_or_sub(message.chat.id), content_types=["text", "photo", "video", "animation", "document", "voice", "audio"])
    def forward_user_msg(message):
        uid = message.chat.id
        if is_banned(uid):
            return
        if is_bot_paused(bot_uname) or get_setting("maintenance_mode"):
            try:
                bot_instance.send_message(uid, get_setting("maintenance_text", bot_uname), parse_mode="HTML")
            except Exception:
                pass
            return
        if get_setting("auto_reply_enabled"):
            try:
                bot_instance.reply_to(message, get_setting("auto_reply_text", bot_uname), parse_mode="HTML", protect_content=bool(get_setting("protect_content")))
            except Exception:
                pass

        hub_bot = active_bot_instances.get(PRIMARY_BOT_USERNAME) or (next(iter(active_bot_instances.values())) if active_bot_instances else bot_instance)
        try:
            if hub_bot == bot_instance:
                bot_instance.forward_message(ADMIN_ID, uid, message.message_id)
            else:
                msg_content = message.text if message.content_type == "text" else f"[{message.content_type.upper()}]"
                m = types.InlineKeyboardMarkup()
                m.add(types.InlineKeyboardButton("📩 رد سريع", callback_data=f"reply|{uid}|{bot_uname}"))
                hub_bot.send_message(
                    ADMIN_ID,
                    f"📩 **رسالة من مستخدم** (@{bot_uname_orig})\n👤 {message.from_user.first_name} (`{uid}`):\n\n{msg_content}",
                    parse_mode="Markdown",
                    reply_markup=m
                )
                if message.content_type != "text":
                    bot_instance.forward_message(ADMIN_ID, uid, message.message_id)
        except Exception:
            pass

# =====================================================================
# 9. حلقة التشغيل المستقلة والمحمية ضد التكرار والحظر
# =====================================================================
def launch_bot_polling(token_str, is_primary=False):
    global PRIMARY_BOT_USERNAME
    bot_uname_clean = None
    bot_uname_orig = None
    stop_event = Event()

    while not stop_event.is_set():
        try:
            bot_instance = telebot.TeleBot(token_str, threaded=True, num_threads=6)
            bot_instance.remove_webhook()
            info = bot_instance.get_me()
            bot_uname_orig = info.username
            bot_uname_clean = clean_bot_key(bot_uname_orig)

            with bots_lock:
                # منع تشغيل خيطين لنفس البوت
                if bot_uname_clean in active_bot_instances and not is_primary:
                    return
                if is_primary:
                    PRIMARY_BOT_USERNAME = bot_uname_clean
                active_bot_instances[bot_uname_clean] = bot_instance
                bot_stop_events[bot_uname_clean] = stop_event
                bot_usernames_display[bot_uname_clean] = bot_uname_orig

            print(f"🚀 بدأ تشغيل البوت بنجاح: @{bot_uname_orig}")
            register_bot_handlers(bot_instance, bot_uname_orig)
            bot_instance.infinity_polling(
                skip_pending=True,
                timeout=60,
                long_polling_timeout=60,
                allowed_updates=["message", "callback_query", "chat_join_request", "my_chat_member"]
            )
        except ApiTelegramException as e:
            with bots_lock:
                if bot_uname_clean:
                    active_bot_instances.pop(bot_uname_clean, None)
            if e.error_code == 401:
                alert_name = f"@{bot_uname_orig}" if bot_uname_orig else f"{token_str[:10]}..."
                print(f"⛔ تم إيقاف البوت لأن التوكن محظور أو ملغى: {alert_name}")
                notify_admin_central(
                    f"🚨 **تنبيه طوارئ عاجل!**\n"
                    f"تم حظر أو إيقاف البوت **{alert_name}** من تيليجرام للتو!\n"
                    f"يرجى الدخول إلى `🤖 إدارة البوتات` لحذفه أو استبداله."
                )
                break
            if stop_event.is_set():
                break
            print(f"⚠️ خطأ تيليجرام في البوت ({bot_uname_orig or token_str[:10]}): {e} - إعادة المحاولة بعد 5 ثوانٍ...")
            time.sleep(5)
        except Exception as e:
            with bots_lock:
                if bot_uname_clean:
                    active_bot_instances.pop(bot_uname_clean, None)
            if stop_event.is_set():
                break
            print(f"⚠️ خطأ اتصال في البوت ({bot_uname_orig or token_str[:10]}): {e} - إعادة المحاولة بعد 5 ثوانٍ...")
            time.sleep(5)

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()

    if TOKEN:
        Thread(target=launch_bot_polling, args=(TOKEN, True), daemon=True).start()

    for clone in clones_col.find({}):
        c_token = clone.get("token")
        if c_token and c_token != TOKEN:
            Thread(target=launch_bot_polling, args=(c_token, False), daemon=True).start()

    while True:
        time.sleep(60)
