import os
import time
import uuid
import urllib.parse
import telebot
from telebot import types
from pymongo import MongoClient
from flask import Flask
from threading import Thread
from datetime import datetime, timedelta

# --- الإعدادات الأساسية ---
TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_ID = 8873553496
BOT_USERNAME = "CASFXWBOT"
MONGO_URI = os.environ.get("MONGO_URI")
PORT = int(os.environ.get("PORT", 5001))

app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running!"

def run_web():
    app.run(host="0.0.0.0", port=PORT)

bot = telebot.TeleBot(TOKEN)
bot.remove_webhook()

# --- الاتصال بقاعدة البيانات ---
client = MongoClient(MONGO_URI, tlsAllowInvalidCertificates=True)
db = client["bot_database_new"]
users_col = db["users"]
settings_col = db["settings"]
groups_col = db["groups"]
requests_col = db["pending_requests"]

# حالات انتظار إدخال الأدمن
admin_states = {}

# --- الإعدادات الافتراضية (تُحفظ في MongoDB ويمكن تعديلها من البوت) ---
DEFAULT_SHARE_TEXT = "תוכן מלא פתוח / ללא הגבלה🔥👇 https://t.me/joinchat/HPUTZEI9UTRhMWUx"
DEFAULT_SHARE_URL = f"https://t.me/share/url?url={urllib.parse.quote(DEFAULT_SHARE_TEXT)}"

DEFAULT_CONFIG = {
    "_id": "main_config",
    "welcome_sticker": "",  # معرف ملصق الترحيب (يمكن تعيينه من لوحة الأدمن)
    "video_url": "https://files.catbox.moe/k79dhg.mp4",
    "welcome_text": (
        "<b>היי {name}! רוצים טעם מהסוד? 🤤\n\n"
        "פתיחת הכספת המתוקה (0/2 שיתופים) 🍓 67k+ סרטונים בלעדיים</b>\n\n"
        "<blockquote>לחצו על \"שתף\" כדי לקבל את הפינוק שלכם ממש עכשיו 🔞</blockquote>"
    ),
    "vip_text": (
        "<blockquote><b>מחיר כניסה: 1000 כוכבי טלגרם ⭐️</b></blockquote>\n"
        "<blockquote><b>התוכן כולל: 4,000 סרטונים + 2 קבוצות במתנה (ישראלית וערבית) 🇮🇱</b></blockquote>\n"
        "<blockquote><b>שלח הודעה כאן לתשלום ולקבלת הקישורים:⬇️💋</b></blockquote>\n"
        "<b>⭐️https://t.me/m/7_KEyMT7OTg8</b>"
    ),
    "approve_delay": 5,  # بالدقائق (الافتراضي 5 دقائق)
    "buttons": [
        {"id": "btn_1", "text": "🔐 שיתוף 0/2", "type": "url", "value": DEFAULT_SHARE_URL},
        {"id": "btn_2", "text": "📥 אימות שיתוף", "type": "alert", "value": "⚠️ סליחה יקירי, עליך לשתף קודם! 📲"},
        {"id": "btn_3", "text": "👑 רכישת מנוי VIP", "type": "vip", "value": "buy_vip"}
    ]
}

def get_config():
    cfg = settings_col.find_one({"_id": "main_config"})
    if not cfg:
        settings_col.insert_one(DEFAULT_CONFIG.copy())
        return DEFAULT_CONFIG.copy()
    return cfg

def update_config(update_dict):
    settings_col.update_one({"_id": "main_config"}, {"$set": update_dict}, upsert=True)

# --- بناء لوحة أزرار الترحيب ديناميكياً ---
def build_welcome_markup():
    cfg = get_config()
    markup = types.InlineKeyboardMarkup()
    for btn in cfg.get("buttons", []):
        b_type = btn.get("type")
        if b_type == "url":
            markup.add(types.InlineKeyboardButton(btn["text"], url=btn["value"]))
        elif b_type == "vip":
            markup.add(types.InlineKeyboardButton(btn["text"], callback_data="buy_vip"))
        else:
            markup.add(types.InlineKeyboardButton(btn["text"], callback_data=f"cbtn_{btn['id']}"))
    return markup

# --- إرسال رسالة الترحيب وحفظ المشترك ---
def send_welcome_message(user_id, first_name):
    cfg = get_config()
    if user_id != ADMIN_ID:
        now = datetime.now()
        user = users_col.find_one({"user_id": user_id})
        if user and user.get("last_welcome"):
            if now - user.get("last_welcome") < timedelta(hours=24):
                return
        users_col.update_one(
            {"user_id": user_id},
            {"$set": {"last_welcome": now, "name": first_name}},
            upsert=True
        )
        # إشعار الأدمن بالمشترك الجديد
        try:
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("📩 رد على المستخدم", callback_data=f"reply_{user_id}"))
            bot.send_message(
                ADMIN_ID,
                f"👤 <b>مشترك جديد:</b> {first_name}\nID: <code>{user_id}</code>",
                parse_mode="HTML",
                reply_markup=markup,
                protect_content=True
            )
        except:
            pass

    # إرسال ملصق الترحيب إذا كان مفعلاً
    sticker_id = cfg.get("welcome_sticker", "").strip()
    if sticker_id:
        try:
            bot.send_sticker(user_id, sticker_id, protect_content=True)
        except Exception as e:
            print(f"Error sending welcome sticker: {e}")

    welcome_caption = cfg["welcome_text"].replace("{name}", str(first_name))
    markup = build_welcome_markup()
    video_val = (cfg.get("video_url") or "").strip()

    try:
        if video_val:
            bot.send_video(
                user_id,
                video_val,
                caption=welcome_caption,
                parse_mode="HTML",
                protect_content=True,
                reply_markup=markup
            )
        else:
            bot.send_message(
                user_id,
                welcome_caption,
                parse_mode="HTML",
                disable_web_page_preview=True,
                protect_content=True,
                reply_markup=markup
            )
    except Exception as e:
        print(f"Error sending welcome: {e}")

# --- العامل الخلفي لقبول طلبات الانضمام في المجموعات تلقائياً ---
def auto_approve_worker():
    while True:
        try:
            now = datetime.now()
            due_requests = list(requests_col.find({"approve_at": {"$lte": now}}))
            for req in due_requests:
                chat_id = req["chat_id"]
                user_id = req["user_id"]
                try:
                    bot.approve_chat_join_request(chat_id, user_id)
                except Exception as e:
                    print(f"Approve info ({chat_id}/{user_id}): {e}")
                finally:
                    requests_col.delete_one({"_id": req["_id"]})
        except Exception as e:
            print(f"Worker error: {e}")
        time.sleep(10)  # يفحص الطابور كل 10 ثوانٍ

# --- تتبع المجموعات التي يكون البوت مشرفاً فيها ---
@bot.my_chat_member_handler()
def track_bot_groups(update):
    chat = update.chat
    if chat.type not in ["group", "supergroup"]:
        return
    new_status = update.new_chat_member.status
    if new_status in ["administrator", "creator"]:
        groups_col.update_one(
            {"chat_id": chat.id},
            {"$set": {"title": chat.title, "username": chat.username, "updated_at": datetime.now()}},
            upsert=True
        )
    else:
        groups_col.delete_one({"chat_id": chat.id})

# --- استقبال طلبات الانضمام في المجموعات فقط ---
@bot.chat_join_request_handler(func=lambda request: request.chat.type in ["group", "supergroup"])
def join_req(request):
    chat = request.chat
    user = request.from_user

    # تسجيل/تحديث المجموعة في قاعدة البيانات تلقائياً
    groups_col.update_one(
        {"chat_id": chat.id},
        {"$set": {"title": chat.title, "username": chat.username, "updated_at": datetime.now()}},
        upsert=True
    )

    # إرسال الترحيب في الخاص
    send_welcome_message(user.id, user.first_name)

    # جدولة قبول طلب الانضمام حسب المدة المحددة
    cfg = get_config()
    delay_minutes = int(cfg.get("approve_delay", 5))

    if delay_minutes <= 0:
        try:
            bot.approve_chat_join_request(chat.id, user.id)
        except Exception as e:
            print(f"Instant approve error: {e}")
    else:
        approve_time = datetime.now() + timedelta(minutes=delay_minutes)
        requests_col.update_one(
            {"chat_id": chat.id, "user_id": user.id},
            {"$set": {
                "chat_id": chat.id,
                "user_id": user.id,
                "user_name": user.first_name,
                "approve_at": approve_time
            }},
            upsert=True
        )

# --- لوحة تحكم الأدمن ---
def get_admin_panel_markup():
    cfg = get_config()
    delay = cfg.get("approve_delay", 5)
    delay_label = "فوري (0 د)" if delay == 0 else f"كل {delay} دقيقة"
    groups_count = groups_col.count_documents({})
    users_count = users_col.count_documents({})
    sticker_status = "✅" if cfg.get("welcome_sticker") else "❌"
    video_status = "✅" if cfg.get("video_url") else "❌"

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton(f"⏳ القبول: {delay_label}", callback_data="adm_delay"),
        types.InlineKeyboardButton(f"👥 المجموعات ({groups_count})", callback_data="adm_groups")
    )
    markup.add(
        types.InlineKeyboardButton("📝 نص الترحيب", callback_data="adm_edit_welcome"),
        types.InlineKeyboardButton(f"🎬 فيديو الترحيب ({video_status})", callback_data="adm_edit_video")
    )
    markup.add(
        types.InlineKeyboardButton(f"🎭 ملصق الترحيب ({sticker_status})", callback_data="adm_edit_sticker"),
        types.InlineKeyboardButton("👑 نص الـ VIP", callback_data="adm_edit_vip")
    )
    markup.add(
        types.InlineKeyboardButton("🔘 إدارة الأزرار", callback_data="adm_buttons"),
        types.InlineKeyboardButton(f"📊 المشتركين ({users_count})", callback_data="adm_stats")
    )
    markup.add(
        types.InlineKeyboardButton("🔄 تصفير الـ 24 ساعة", callback_data="adm_reset_prompt")
    )
    return markup

def send_admin_panel(chat_id, message_id=None):
    admin_states.pop(chat_id, None)
    cfg = get_config()
    pending_count = requests_col.count_documents({})
    sticker_text = "مفعّل ✅" if cfg.get("welcome_sticker") else "غير مفعّل ❌"
    video_text = "مفعّل ✅" if cfg.get("video_url") else "محذوف (نص فقط) ❌"
    text = (
        "⚙️ <b>لوحة تحكم البوت الشاملة</b>\n\n"
        f"• <b>مدة قبول الطلبات:</b> {cfg.get('approve_delay', 5)} دقيقة\n"
        f"• <b>الطلبات في الانتظار حالياً:</b> {pending_count}\n"
        f"• <b>فيديو الترحيب:</b> {video_text}\n"
        f"• <b>ملصق الترحيب:</b> {sticker_text}\n"
        f"• <b>عدد الأزرار النشطة:</b> {len(cfg.get('buttons', []))}\n\n"
        "اختر القسم الذي تريد تعديله من الأسفل:"
    )
    markup = get_admin_panel_markup()
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, parse_mode="HTML", reply_markup=markup)
            return
        except:
            pass
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, protect_content=True)

# --- الأوامر الأساسية ---
@bot.message_handler(commands=["start"])
def start(message):
    send_welcome_message(message.chat.id, message.from_user.first_name)
    if message.chat.id == ADMIN_ID:
        send_admin_panel(ADMIN_ID)

@bot.message_handler(commands=["admin", "panel"])
def admin_cmd(message):
    if message.chat.id == ADMIN_ID:
        send_admin_panel(ADMIN_ID)

@bot.message_handler(commands=["reset_all"])
def reset_all(message):
    if message.chat.id == ADMIN_ID:
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("✅ نعم، تصفير التواريخ", callback_data="confirm_reset"))
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="cancel_reset"))
        bot.reply_to(message, "⚠️ <b>تنبيه:</b> هل أنت متأكد من تصفير تواريخ الترحيب لجميع المستخدمين؟", parse_mode="HTML", reply_markup=markup, protect_content=True)

@bot.message_handler(commands=["stats"])
def stats(message):
    if message.chat.id == ADMIN_ID:
        count = users_col.count_documents({})
        groups_count = groups_col.count_documents({})
        pending = requests_col.count_documents({})
        bot.reply_to(
            message,
            f"📊 <b>إحصائيات البوت:</b>\n\n"
            f"👥 المشتركين النشطين: <code>{count}</code>\n"
            f"🛡 المجموعات المفعلة: <code>{groups_count}</code>\n"
            f"⏳ طلبات انضمام بالانتظار: <code>{pending}</code>",
            parse_mode="HTML",
            protect_content=True
        )

# --- الإذاعة الشاملة ---
@bot.message_handler(func=lambda message: message.chat.id == ADMIN_ID and message.reply_to_message and (message.text in ["/bc", "/broadcast", "إذاعة", "اذاعة"]))
def broadcast(message):
    users = users_col.find()
    count = 0
    deleted_count = 0
    fail_count = 0

    target_message_id = message.reply_to_message.message_id
    bot.send_message(ADMIN_ID, "⏳ جاري بدء الإذاعة...", protect_content=True)

    for u in users:
        target_id = u.get("user_id")
        try:
            bot.copy_message(chat_id=target_id, from_chat_id=ADMIN_ID, message_id=target_message_id, protect_content=True)
            count += 1
            time.sleep(0.05)
        except Exception as e:
            error_message = str(e).lower()
            if "blocked" in error_message or "deactivated" in error_message or "chat not found" in error_message:
                users_col.delete_one({"user_id": target_id})
                deleted_count += 1
            else:
                fail_count += 1
            continue

    bot.send_message(
        ADMIN_ID,
        f"📊 <b>تقرير الإذاعة والتحسين:</b>\n\n"
        f"✅ تم الإرسال بنجاح: <code>{count}</code>\n"
        f"🗑️ تم حذف المحظورين/الوهميين: <code>{deleted_count}</code>\n"
        f"❌ أخطاء أخرى: <code>{fail_count}</code>",
        parse_mode="HTML",
        protect_content=True
    )

# --- معالجة الأزرار التفاعلية (للمستخدمين والأدمن) ---
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user_id = call.from_user.id
    data = call.data
    now = datetime.now()
    cfg = get_config()

    # 1. أزرار المستخدمين الديناميكية
    if data.startswith("cbtn_"):
        btn_id = data.replace("cbtn_", "")
        target_btn = next((b for b in cfg.get("buttons", []) if b["id"] == btn_id), None)
        if target_btn:
            bot.answer_callback_query(call.id, target_btn["value"], show_alert=True)
        else:
            bot.answer_callback_query(call.id, "⚠️ هذا الزر لم يعد متاحاً.", show_alert=True)
        return

    elif data == "buy_vip":
        user = users_col.find_one({"user_id": user_id})
        last_vip = user.get("last_vip_click") if user else None

        if user_id != ADMIN_ID and last_vip and (now - last_vip < timedelta(hours=24)):
            bot.answer_callback_query(call.id, "⚠️ כבר קיבלת את הפרטים היום! נסה שוב מחר.", show_alert=True)
        else:
            users_col.update_one({"user_id": user_id}, {"$set": {"last_vip_click": now}}, upsert=True)
            bot.answer_callback_query(call.id)
            bot.send_message(user_id, cfg["vip_text"], parse_mode="HTML", protect_content=True)
        return

    # حماية أوامر الأدمن
    if user_id != ADMIN_ID:
        return

    # 2. أزرار الأدمن
    if data == "adm_main":
        send_admin_panel(ADMIN_ID, call.message.message_id)

    elif data == "adm_stats":
        bot.answer_callback_query(call.id)
        send_admin_panel(ADMIN_ID, call.message.message_id)

    # --- التحكم في وقت القبول ---
    elif data == "adm_delay":
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("⚡ قبول فوري (0)", callback_data="set_delay_0"),
            types.InlineKeyboardButton("⏱ كل 5 دقائق", callback_data="set_delay_5"),
            types.InlineKeyboardButton("⏱ كل 10 دقائق", callback_data="set_delay_10"),
            types.InlineKeyboardButton("⏱ كل 15 دقيقة", callback_data="set_delay_15"),
            types.InlineKeyboardButton("✏️ إدخال وقت مخصص", callback_data="set_delay_custom")
        )
        markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_main"))
        bot.edit_message_text(
            f"⏳ <b>التحكم في وقت قبول طلبات الانضمام</b>\n\n"
            f"الوقت الحالي: <b>{cfg.get('approve_delay', 5)} دقيقة</b>\n"
            f"اختر المدة الجديدة من الأزرار أو أدخل رقماً مخصصاً:",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data.startswith("set_delay_"):
        val = data.replace("set_delay_", "")
        if val == "custom":
            admin_states[ADMIN_ID] = {"action": "wait_custom_delay"}
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_delay"))
            bot.edit_message_text(
                "✍️ أرسل الآن عدد الدقائق (رقم فقط، مثلاً: <code>3</code> أو <code>30</code>، أو <code>0</code> للقبول الفوري):",
                ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
            )
        else:
            mins = int(val)
            update_config({"approve_delay": mins})
            bot.answer_callback_query(call.id, f"✅ تم ضبط القبول على {mins} دقيقة", show_alert=True)
            send_admin_panel(ADMIN_ID, call.message.message_id)

    # --- عرض المجموعات المشرف فيها ---
    elif data == "adm_groups":
        all_groups = list(groups_col.find())
        markup = types.InlineKeyboardMarkup()
        text_lines = ["👥 <b>المجموعات التي البوت مشرف فيها:</b>\n"]
        
        if not all_groups:
            text_lines.append("لا توجد مجموعات مسجلة حالياً. أضف البوت كمشرف في أي مجموعة وسيظهر هنا تلقائياً.")
        else:
            for g in all_groups:
                g_id = g["chat_id"]
                try:
                    chat_info = bot.get_chat(g_id)
                    member = bot.get_chat_member(g_id, bot.get_me().id)
                    if member.status not in ["administrator", "creator"]:
                        groups_col.delete_one({"chat_id": g_id})
                        continue
                    title = chat_info.title
                    groups_col.update_one({"chat_id": g_id}, {"$set": {"title": title}})
                    pending_g = requests_col.count_documents({"chat_id": g_id})
                    text_lines.append(f"• <b>{title}</b>\n  ID: <code>{g_id}</code> | بالانتظار: <b>{pending_g}</b>")
                    markup.add(types.InlineKeyboardButton(f"✅ قبول الكل الآن في: {title[:20]}", callback_data=f"appnow_{g_id}"))
                except:
                    groups_col.delete_one({"chat_id": g_id})

        markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_main"))
        bot.edit_message_text("\n".join(text_lines), ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup)

    elif data.startswith("appnow_"):
        g_id = int(data.replace("appnow_", ""))
        reqs = list(requests_col.find({"chat_id": g_id}))
        approved = 0
        for r in reqs:
            try:
                bot.approve_chat_join_request(g_id, r["user_id"])
                approved += 1
            except:
                pass
            requests_col.delete_one({"_id": r["_id"]})
        bot.answer_callback_query(call.id, f"✅ تم قبول {approved} طلب فوراً!", show_alert=True)
        send_admin_panel(ADMIN_ID, call.message.message_id)

    # --- تعديل النصوص والفيديو والملصق ---
    elif data == "adm_edit_welcome":
        admin_states[ADMIN_ID] = {"action": "wait_welcome_text"}
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_main"))
        bot.edit_message_text(
            "📝 <b>تعديل نص الترحيب</b>\n\n"
            "النص الحالي:\n"
            f"{cfg['welcome_text']}\n\n"
            "✍️ أرسل النص الجديد الآن منسقاً كما تحب (اقتباس، عريض، روابط... ويمكنك استخدام <code>{name}</code> لاسم المستخدم):",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data == "adm_edit_vip":
        admin_states[ADMIN_ID] = {"action": "wait_vip_text"}
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_main"))
        bot.edit_message_text(
            "👑 <b>تعديل نص رسالة الـ VIP</b>\n\n"
            "النص الحالي:\n"
            f"{cfg['vip_text']}\n\n"
            "✍️ أرسل النص الجديد الآن منسقاً كما تحب (اقتباس، عريض، روابط...):",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data == "adm_edit_video":
        admin_states[ADMIN_ID] = {"action": "wait_video"}
        markup = types.InlineKeyboardMarkup()
        if cfg.get("video_url"):
            markup.add(types.InlineKeyboardButton("🗑️ حذف الفيديو (إبقاء النص فقط)", callback_data="adm_del_video"))
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_main"))
        status_note = "مفعّل حالياً ✅" if cfg.get("video_url") else "محذوف حالياً (نص وأزرار فقط) ❌"
        bot.edit_message_text(
            "🎬 <b>إدارة فيديو الترحيب</b>\n\n"
            f"• <b>الحالة الحالية:</b> {status_note}\n\n"
            "أرسل الآن <b>رابط الفيديو المباشر</b> أو قم <b>برفع ملف الفيديو</b> مباشرة هنا في المحادثة، أو اضغط على زر الحذف لإبقاء النص والأزرار فقط:",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data == "adm_del_video":
        update_config({"video_url": ""})
        bot.answer_callback_query(call.id, "🗑️ تم حذف الفيديو، سيُرسل النص والأزرار فقط", show_alert=True)
        send_admin_panel(ADMIN_ID, call.message.message_id)

    elif data == "adm_edit_sticker":
        admin_states[ADMIN_ID] = {"action": "wait_sticker"}
        markup = types.InlineKeyboardMarkup()
        if cfg.get("welcome_sticker"):
            markup.add(types.InlineKeyboardButton("🗑️ حذف الملصق الحالي", callback_data="adm_del_sticker"))
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_main"))
        status_note = f"<code>{cfg['welcome_sticker']}</code>" if cfg.get("welcome_sticker") else "لا يوجد ملصق حالياً"
        bot.edit_message_text(
            "🎭 <b>إدارة ملصق الترحيب</b>\n\n"
            f"• <b>الحالة الحالية:</b> {status_note}\n\n"
            "✍️ أرسل الآن <b>أي ملصق تيليجرام (Sticker)</b> مباشرة هنا في المحادثة ليتم اعتماده في رسالة الترحيب:",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data == "adm_del_sticker":
        update_config({"welcome_sticker": ""})
        bot.answer_callback_query(call.id, "🗑️ تم حذف ملصق الترحيب", show_alert=True)
        send_admin_panel(ADMIN_ID, call.message.message_id)

    # --- إدارة الأزرار (إضافة، تعديل، حذف) ---
    elif data == "adm_buttons":
        buttons = cfg.get("buttons", [])
        markup = types.InlineKeyboardMarkup()
        for idx, b in enumerate(buttons):
            b_type_ar = "🔗 رابط" if b["type"] == "url" else ("👑 VIP" if b["type"] == "vip" else "💬 تنبيه")
            markup.add(types.InlineKeyboardButton(f"{idx+1}. {b['text']} ({b_type_ar})", callback_data=f"btn_manage_{b['id']}"))
        
        markup.add(types.InlineKeyboardButton("➕ إضافة زر جديد", callback_data="btn_add_new"))
        markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="adm_main"))
        bot.edit_message_text(
            "🔘 <b>إدارة أزرار رسالة الترحيب</b>\n\n"
            "اضغط على أي زر لتعديل اسمه أو رابطه/محتواه أو حذفه، أو أضف زراً جديداً:",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data.startswith("btn_manage_"):
        btn_id = data.replace("btn_manage_", "")
        target_btn = next((b for b in cfg.get("buttons", []) if b["id"] == btn_id), None)
        if not target_btn:
            bot.answer_callback_query(call.id, "الزر غير موجود")
            return
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("✏️ تعديل الاسم", callback_data=f"btn_edit_name_{btn_id}"),
            types.InlineKeyboardButton("🔗 تعديل الرابط/النص", callback_data=f"btn_edit_val_{btn_id}")
        )
        markup.add(types.InlineKeyboardButton("🗑️ حذف الزر نهائياً", callback_data=f"btn_del_{btn_id}"))
        markup.add(types.InlineKeyboardButton("🔙 رجوع للأزرار", callback_data="adm_buttons"))
        bot.edit_message_text(
            f"⚙️ <b>تعديل الزر:</b> {target_btn['text']}\n"
            f"• <b>النوع:</b> {target_btn['type']}\n"
            f"• <b>القيمة الحالية:</b> <code>{target_btn['value']}</code>",
            ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup
        )

    elif data.startswith("btn_del_"):
        btn_id = data.replace("btn_del_", "")
        new_buttons = [b for b in cfg.get("buttons", []) if b["id"] != btn_id]
        update_config({"buttons": new_buttons})
        bot.answer_callback_query(call.id, "🗑️ تم حذف الزر بنجاح", show_alert=True)
        call.data = "adm_buttons"
        handle_callbacks(call)

    elif data.startswith("btn_edit_name_"):
        btn_id = data.replace("btn_edit_name_", "")
        admin_states[ADMIN_ID] = {"action": "wait_btn_name", "btn_id": btn_id}
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_buttons"))
        bot.edit_message_text("✍️ أرسل الاسم الجديد للزر:", ADMIN_ID, call.message.message_id, reply_markup=markup)

    elif data.startswith("btn_edit_val_"):
        btn_id = data.replace("btn_edit_val_", "")
        target_btn = next((b for b in cfg.get("buttons", []) if b["id"] == btn_id), None)
        if target_btn and target_btn["type"] == "vip":
            bot.answer_callback_query(call.id, "هذا الزر مرتبط بقسم VIP. عدّل نص VIP من القائمة الرئيسية.", show_alert=True)
            return
        admin_states[ADMIN_ID] = {"action": "wait_btn_val", "btn_id": btn_id}
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_buttons"))
        prompt = "✍️ أرسل الرابط الجديد (يجب أن يبدأ بـ https://):" if target_btn["type"] == "url" else "✍️ أرسل نص الرسالة المنبثقة الجديد:"
        bot.edit_message_text(prompt, ADMIN_ID, call.message.message_id, reply_markup=markup)

    elif data == "btn_add_new":
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("🔗 زر رابط خارجي / قناة / مشاركة (URL)", callback_data="newbtn_type_url"))
        markup.add(types.InlineKeyboardButton("💬 زر رسالة منبثقة (Alert)", callback_data="newbtn_type_alert"))
        markup.add(types.InlineKeyboardButton("👑 زر فتح رسالة الـ VIP", callback_data="newbtn_type_vip"))
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_buttons"))
        bot.edit_message_text("➕ <b>إضافة زر جديد</b>\n\nاختر نوع الزر الذي تريد إضافته:", ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup)

    elif data.startswith("newbtn_type_"):
        b_type = data.replace("newbtn_type_", "")
        admin_states[ADMIN_ID] = {"action": "wait_new_btn_name", "b_type": b_type}
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_buttons"))
        bot.edit_message_text("✍️ أرسل الآن <b>اسم الزر</b> الذي سيظهر للمستخدمين:", ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup)

    # --- الرد على المستخدمين وتصفير الـ 24 ساعة ---
    elif data.startswith("reply_"):
        target_id = int(data.split("_")[1])
        admin_states[ADMIN_ID] = {"action": "reply_user", "target_id": target_id}
        bot.answer_callback_query(call.id, "✅ أرسل الرد الآن في الشات")
        bot.send_message(ADMIN_ID, f"✍️ اكتب الرد للمستخدم <code>{target_id}</code> (أو أرسل /cancel للإلغاء):", parse_mode="HTML", protect_content=True)

    elif data == "adm_reset_prompt":
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("✅ نعم، تصفير التواريخ", callback_data="confirm_reset"))
        markup.add(types.InlineKeyboardButton("❌ إلغاء", callback_data="adm_main"))
        bot.edit_message_text("⚠️ <b>تنبيه:</b> هل أنت متأكد من تصفير تواريخ الترحيب والـ VIP لجميع المستخدمين؟", ADMIN_ID, call.message.message_id, parse_mode="HTML", reply_markup=markup)

    elif data == "confirm_reset":
        users_col.update_many({}, {"$unset": {"last_welcome": "", "last_vip_click": ""}})
        bot.edit_message_text("✅ تم تصفير جميع التواريخ بنجاح.", ADMIN_ID, call.message.message_id)

    elif data == "cancel_reset":
        bot.edit_message_text("❌ تم إلغاء العملية.", ADMIN_ID, call.message.message_id)

# --- استقبال مدخلات الأدمن (تعديلات أو ردود مع حفظ التنسيق التلقائي) ---
@bot.message_handler(func=lambda message: message.chat.id == ADMIN_ID and ADMIN_ID in admin_states, content_types=["text", "video", "photo", "voice", "document", "sticker"])
def handle_admin_inputs(message):
    state = admin_states.get(ADMIN_ID)
    if not state:
        return

    if message.text == "/cancel":
        admin_states.pop(ADMIN_ID, None)
        bot.reply_to(message, "❌ تم إلغاء العملية.")
        send_admin_panel(ADMIN_ID)
        return

    action = state.get("action")
    cfg = get_config()

    # استخراج النص مع كافة تنسيقات تيليجرام (اقتباس، عريض، مائل، روابط...)
    formatted_text = message.html_text if message.text else None

    # 1. الرد على مستخدم
    if action == "reply_user":
        target_id = state["target_id"]
        try:
            bot.copy_message(chat_id=target_id, from_chat_id=ADMIN_ID, message_id=message.message_id, protect_content=True)
            bot.reply_to(message, f"✅ تم إرسال ردك بنجاح إلى <code>{target_id}</code>.", parse_mode="HTML")
        except Exception as e:
            bot.reply_to(message, f"❌ تعذر إرسال الرد (ربما حظر المستخدم البوت): {e}")
        admin_states.pop(ADMIN_ID, None)
        return

    # 2. وقت قبول مخصص
    elif action == "wait_custom_delay":
        if message.text and message.text.isdigit():
            mins = int(message.text)
            update_config({"approve_delay": mins})
            bot.reply_to(message, f"✅ تم ضبط وقت قبول الطلبات إلى <b>{mins}</b> دقيقة.", parse_mode="HTML")
            send_admin_panel(ADMIN_ID)
        else:
            bot.reply_to(message, "⚠️ يرجى إرسال رقم صحيح فقط (مثلاً: 5 أو 10):")
        return

    # 3. تعديل نص الترحيب (يحفظ التنسيق والاقتباس تلقائياً)
    elif action == "wait_welcome_text":
        if formatted_text:
            update_config({"welcome_text": formatted_text})
            bot.reply_to(message, "✅ تم تحديث نص الترحيب مع كافة التنسيقات بنجاح.")
            send_admin_panel(ADMIN_ID)
        return

    # 4. تعديل نص VIP (يحفظ التنسيق والاقتباس تلقائياً)
    elif action == "wait_vip_text":
        if formatted_text:
            update_config({"vip_text": formatted_text})
            bot.reply_to(message, "✅ تم تحديث نص رسالة الـ VIP مع كافة التنسيقات بنجاح.")
            send_admin_panel(ADMIN_ID)
        return

    # 5. تغيير فيديو الترحيب
    elif action == "wait_video":
        if message.video:
            update_config({"video_url": message.video.file_id})
            bot.reply_to(message, "✅ تم حفظ الفيديو الجديد بنجاح.")
            send_admin_panel(ADMIN_ID)
        elif message.text and message.text.startswith("http"):
            update_config({"video_url": message.text.strip()})
            bot.reply_to(message, "✅ تم تحديث رابط الفيديو بنجاح.")
            send_admin_panel(ADMIN_ID)
        else:
            bot.reply_to(message, "⚠️ يرجى إرسال ملف فيديو مباشر أو رابط يبدأ بـ http:")
        return

    # 5.5 حفظ ملصق الترحيب
    elif action == "wait_sticker":
        if message.sticker:
            update_config({"welcome_sticker": message.sticker.file_id})
            bot.reply_to(message, "✅ تم حفظ ملصق الترحيب بنجاح.")
            send_admin_panel(ADMIN_ID)
        elif message.text:
            update_config({"welcome_sticker": message.text.strip()})
            bot.reply_to(message, "✅ تم حفظ معرف الملصق بنجاح.")
            send_admin_panel(ADMIN_ID)
        else:
            bot.reply_to(message, "⚠️ يرجى إرسال ملصق تيليجرام (Sticker) مباشرة:")
        return

    # 6. تعديل اسم زر موجود
    elif action == "wait_btn_name":
        if message.text:
            buttons = cfg.get("buttons", [])
            for b in buttons:
                if b["id"] == state["btn_id"]:
                    b["text"] = message.text
            update_config({"buttons": buttons})
            bot.reply_to(message, "✅ تم تحديث اسم الزر بنجاح.")
            send_admin_panel(ADMIN_ID)
        return

    # 7. تعديل رابط/قيمة زر موجود
    elif action == "wait_btn_val":
        if message.text:
            buttons = cfg.get("buttons", [])
            for b in buttons:
                if b["id"] == state["btn_id"]:
                    if b["type"] == "url" and not message.text.startswith("http"):
                        bot.reply_to(message, "⚠️ الرابط يجب أن يبدأ بـ https:// أو http://")
                        return
                    b["value"] = message.text.strip()
            update_config({"buttons": buttons})
            bot.reply_to(message, "✅ تم تحديث محتوى الزر بنجاح.")
            send_admin_panel(ADMIN_ID)
        return

    # 8. إضافة زر جديد (الخطوة 1: الاسم)
    elif action == "wait_new_btn_name":
        if message.text:
            b_type = state["b_type"]
            if b_type == "vip":
                buttons = cfg.get("buttons", [])
                buttons.append({
                    "id": f"btn_{uuid.uuid4().hex[:6]}",
                    "text": message.text,
                    "type": "vip",
                    "value": "buy_vip"
                })
                update_config({"buttons": buttons})
                bot.reply_to(message, "✅ تم إضافة زر الـ VIP الجديد بنجاح.")
                send_admin_panel(ADMIN_ID)
            else:
                admin_states[ADMIN_ID] = {
                    "action": "wait_new_btn_val",
                    "b_type": b_type,
                    "b_name": message.text
                }
                prompt = "✍️ أرسل الآن <b>الرابط</b> (يبدأ بـ https://):" if b_type == "url" else "✍️ أرسل الآن <b>نص الرسالة المنبثقة</b> التي ستظهر عند الضغط:"
                bot.reply_to(message, prompt, parse_mode="HTML")
        return

    # 9. إضافة زر جديد (الخطوة 2: الرابط أو النص)
    elif action == "wait_new_btn_val":
        if message.text:
            b_type = state["b_type"]
            if b_type == "url" and not message.text.startswith("http"):
                bot.reply_to(message, "⚠️ الرابط يجب أن يبدأ بـ https:// أو http://")
                return
            buttons = cfg.get("buttons", [])
            buttons.append({
                "id": f"btn_{uuid.uuid4().hex[:6]}",
                "text": state["b_name"],
                "type": b_type,
                "value": message.text.strip()
            })
            update_config({"buttons": buttons})
            bot.reply_to(message, "✅ تم إضافة الزر الجديد بنجاح.")
            send_admin_panel(ADMIN_ID)
        return

# --- توجيه رسائل المستخدمين للأدمن ---
@bot.message_handler(func=lambda message: message.chat.type == "private" and message.chat.id != ADMIN_ID, content_types=["text", "photo", "video", "voice", "document", "sticker", "audio"])
def forward(message):
    try:
        bot.forward_message(ADMIN_ID, message.chat.id, message.message_id)
    except:
        pass

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()
    Thread(target=auto_approve_worker, daemon=True).start()
    bot.infinity_polling(skip_pending=True, allowed_updates=["message", "callback_query", "chat_join_request", "my_chat_member"])
