import telebot
from telebot import types
from PIL import Image, ImageDraw, ImageFont
import os
import uuid
import json
import requests
import threading
import time
from datetime import datetime, timedelta
from io import BytesIO

# ========== НАСТРОЙКИ ==========
BOT_TOKEN = "8846879852:AAHdED3UB2P7S3lu2ifWCRGtxBUDqCiFSkw"
DEEPSEEK_API = "sk-592a9a1fcf69478f80767c6881d5d291"
DONATION_ALERTS_TOKEN = "welVe2Nfnt3bLeon3nxY"
ADMIN_USERNAME = "Af4sFa"
ADMIN_ID = 1943192140

bot = telebot.TeleBot(BOT_TOKEN)

for folder in ["orders", "temp", "cards", "memory", "subscriptions", "reports", "bans", "chats"]:
    os.makedirs(folder, exist_ok=True)

ORDERS_FILE = "orders/orders.json"
MEMORY_FILE = "memory/ai_memory.json"
SUBS_FILE = "subscriptions/subs.json"
BANS_FILE = "bans/bans.json"
VIOLATIONS_FILE = "bans/violations.json"
CHATS_FILE = "chats/chats.json"

def load_json(path, default=None):
    if default is None:
        default = {}
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(path, data):
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except:
        pass

orders_db = load_json(ORDERS_FILE)
ai_memory = load_json(MEMORY_FILE, {"designs": [], "learning": [], "trends": []})
subscriptions_db = load_json(SUBS_FILE)
bans_db = load_json(BANS_FILE, {})
violations_db = load_json(VIOLATIONS_FILE, {})
chats_db = load_json(CHATS_FILE, {})

user_data = {}
chat_mode = {}
bot_active = True

PRICES = {
    "1_card": {"name": "1 карточка", "price": 100, "cards": 1, "type": "once"},
    "5_cards": {"name": "5 карточек", "price": 300, "cards": 5, "type": "pack"},
    "monthly": {"name": "Месяц безлимит", "price": 599, "cards": 999999, "type": "sub", "duration_days": 30},
    "yearly": {"name": "Год безлимит", "price": 1099, "cards": 999999, "type": "sub", "duration_days": 365}
}

# Соответствие сумм донатов и тарифов
DONATION_PLANS = {
    100: "1_card",
    300: "5_cards",
    599: "monthly",
    1099: "yearly"
}

BLOCKED_WORDS = ["18+", "порно", "секс", "эротик", "ню", "голый", "обнажён", "интим", "xxx", "нарко", "оружие", "убий", "насили"]
MAX_VIOLATIONS = 5
BAN_DURATION_HOURS = 2

# ========== DONATIONALERTS ==========
def check_donations():
    """Проверка новых донатов через DonationAlerts API"""
    try:
        headers = {"Authorization": f"Bearer {DONATION_ALERTS_TOKEN}"}
        response = requests.get(
            "https://www.donationalerts.com/api/v1/alerts/donations",
            headers=headers,
            timeout=10
        )
        
        if response.status_code == 200:
            donations = response.json().get("data", [])
            for donation in donations:
                amount = donation.get("amount")
                username = donation.get("username", "аноним")
                message = donation.get("message", "")
                donation_id = str(donation.get("id"))
                
                # Проверяем не обработан ли уже
                if donation_id in ai_memory.get("processed_donations", []):
                    continue
                
                # Находим соответствующий тариф
                plan = None
                for price, plan_name in DONATION_PLANS.items():
                    if amount >= price:
                        plan = plan_name
                
                if plan:
                    # Ищем пользователя по username
                    user_id = None
                    for o in orders_db.values():
                        if o.get("username") == username:
                            user_id = o["user_id"]
                            break
                    
                    if user_id:
                        activate_plan(user_id, plan)
                        
                        try:
                            bot.send_message(user_id,
                                f"✅ *Донат получен!*\n\n"
                                f"💝 Сумма: *{amount} ₽*\n"
                                f"🎉 Активирован: *{PRICES[plan]['name']}*\n\n"
                                f"Спасибо за поддержку! ❤️",
                                parse_mode="Markdown")
                        except:
                            pass
                        
                        # Уведомление админу
                        try:
                            bot.send_message(ADMIN_ID,
                                f"💰 *Новый донат!*\n👤 @{username}\n💵 {amount} ₽\n🎁 {PRICES[plan]['name']}",
                                parse_mode="Markdown")
                        except:
                            pass
                
                # Сохраняем что обработали
                if "processed_donations" not in ai_memory:
                    ai_memory["processed_donations"] = []
                ai_memory["processed_donations"].append(donation_id)
                if len(ai_memory["processed_donations"]) > 100:
                    ai_memory["processed_donations"] = ai_memory["processed_donations"][-100:]
                save_json(MEMORY_FILE, ai_memory)
                
    except Exception as e:
        print(f"Donation check error: {e}")

def auto_check_donations():
    """Фоновая проверка донатов каждые 10 секунд"""
    while True:
        check_donations()
        time.sleep(10)

def activate_plan(user_id, plan):
    """Активация тарифа"""
    if plan not in PRICES:
        return
    
    pd = PRICES[plan]
    uid = str(user_id)
    
    if pd["type"] == "sub":
        subscriptions_db[uid] = {
            "type": plan,
            "expiry": (datetime.now() + timedelta(days=pd["duration_days"])).isoformat(),
            "cards_left": pd["cards"],
            "activated_at": datetime.now().isoformat(),
            "source": "donation"
        }
    else:
        old = get_user_sub(user_id)
        cur = old.get("cards_left", 0) if old else 0
        subscriptions_db[uid] = {
            "type": plan,
            "cards_left": cur + pd["cards"],
            "activated_at": datetime.now().isoformat(),
            "source": "donation"
        }
    
    save_json(SUBS_FILE, subscriptions_db)

# ========== ФУНКЦИИ ==========
def is_admin(user_id):
    return user_id == ADMIN_ID

def get_user_sub(user_id):
    return subscriptions_db.get(str(user_id))

def has_subscription(user_id):
    sub = get_user_sub(user_id)
    if not sub:
        return False
    if sub["type"] in ["monthly", "yearly"]:
        if datetime.now() < datetime.fromisoformat(sub.get("expiry", "2000-01-01")):
            return True
        else:
            del subscriptions_db[str(user_id)]
            save_json(SUBS_FILE, subscriptions_db)
            return False
    if sub.get("cards_left", 0) > 0:
        return True
    else:
        del subscriptions_db[str(user_id)]
        save_json(SUBS_FILE, subscriptions_db)
        return False

def use_card(user_id):
    sub = get_user_sub(user_id)
    if sub and sub["type"] in ["monthly", "yearly"]:
        return True
    if sub and sub.get("cards_left", 0) > 0:
        sub["cards_left"] -= 1
        if sub["cards_left"] <= 0:
            del subscriptions_db[str(user_id)]
        else:
            subscriptions_db[str(user_id)] = sub
        save_json(SUBS_FILE, subscriptions_db)
        return True
    return False

def check_ban(user_id):
    uid = str(user_id)
    if uid in bans_db:
        ban_until = datetime.fromisoformat(bans_db[uid])
        if datetime.now() < ban_until:
            remaining = ban_until - datetime.now()
            hours = remaining.seconds // 3600
            minutes = (remaining.seconds % 3600) // 60
            return True, f"🚫 *Заблокированы!*\nРазблокировка через: *{hours}ч {minutes}мин*"
        else:
            del bans_db[uid]
            violations_db[uid] = 0
            save_json(BANS_FILE, bans_db)
            save_json(VIOLATIONS_FILE, violations_db)
    return False, ""

def is_safe_text(text):
    for word in BLOCKED_WORDS:
        if word in text.lower():
            return False
    return True

def log_learning(what, details=""):
    ai_memory["learning"].append({"time": datetime.now().isoformat(), "what": what, "details": details})
    if len(ai_memory["learning"]) > 500:
        ai_memory["learning"] = ai_memory["learning"][-500:]
    save_json(MEMORY_FILE, ai_memory)

def main_keyboard(user_id):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    if is_admin(user_id):
        kb.row(types.KeyboardButton("👑 Админ-панель"))
    kb.row(types.KeyboardButton("📸 Карточка"), types.KeyboardButton("💝 Донат"))
    kb.row(types.KeyboardButton("📋 Заказы"), types.KeyboardButton("💬 Чат"))
    kb.row(types.KeyboardButton("📊 Статистика"), types.KeyboardButton("📜 Правила"))
    return kb

def back_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("🔙 Назад в меню"))
    return kb

# ========== СТАРТ ==========
@bot.message_handler(commands=['start'])
def start(message):
    user_id = message.from_user.id
    banned, ban_msg = check_ban(user_id)
    if banned:
        bot.send_message(user_id, ban_msg, parse_mode="Markdown")
        return
    
    sub = get_user_sub(user_id)
    if sub and sub["type"] in ["monthly", "yearly"]:
        days = (datetime.fromisoformat(sub["expiry"]) - datetime.now()).days
        info = f"✅ Подписка: *{days}* дн.\n"
    elif sub:
        info = f"✅ Карточек: *{sub.get('cards_left', 0)}*\n"
    else:
        info = "❌ Нет подписки\n"
    
    bot.send_message(user_id,
        f"🧠 *CardForge AI*\n\n{info}\n"
        f"💝 Оплата через *DonationAlerts*\n"
        f"• 100 ₽ — 1 карточка\n"
        f"• 300 ₽ — 5 карточек\n"
        f"• 599 ₽ — месяц безлимит\n"
        f"• 1099 ₽ — год безлимит\n\n"
        f"📸 *Карточка* — создать\n"
        f"💝 *Донат* — оплатить",
        parse_mode="Markdown", reply_markup=main_keyboard(user_id))

# ========== ДОНАТ ==========
@bot.message_handler(func=lambda m: m.text == "💝 Донат")
def donate(message):
    # Ссылка на DonationAlerts
    donate_url = f"https://www.donationalerts.com/r/{ADMIN_USERNAME}"
    
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("💝 Поддержать", url=donate_url))
    kb.add(types.InlineKeyboardButton("🔄 Проверить оплату", callback_data="check_donation"))
    
    bot.send_message(message.chat.id,
        f"💝 *Оплата через DonationAlerts*\n\n"
        f"1️⃣ Перейдите по кнопке ниже\n"
        f"2️⃣ Введите сумму:\n"
        f"   • *100 ₽* — 1 карточка\n"
        f"   • *300 ₽* — 5 карточек\n"
        f"   • *599 ₽* — месяц\n"
        f"   • *1099 ₽* — год\n"
        f"3️⃣ В сообщении укажите ваш *@username*\n"
        f"4️⃣ Нажмите *«Проверить оплату»*\n\n"
        f"💡 Оплата проверяется автоматически каждые 10 секунд!",
        parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data == "check_donation")
def manual_check(call):
    bot.send_message(call.message.chat.id, "🔄 Проверяю донаты...")
    check_donations()
    
    if has_subscription(call.from_user.id):
        sub = get_user_sub(call.from_user.id)
        info = ""
        if sub["type"] in ["monthly", "yearly"]:
            days = (datetime.fromisoformat(sub["expiry"]) - datetime.now()).days
            info = f"✅ Подписка: *{days}* дн."
        else:
            info = f"✅ Карточек: *{sub.get('cards_left', 0)}*"
        bot.send_message(call.message.chat.id, f"✅ *Оплата найдена!*\n{info}\n\nЖмите 📸 *Карточка*", parse_mode="Markdown")
    else:
        bot.send_message(call.message.chat.id,
            "❌ Оплата пока не найдена.\n\n"
            "Убедитесь что:\n"
            "• Вы указали @username в сообщении\n"
            "• Прошло достаточно времени\n"
            "• Сумма соответствует тарифу\n\n"
            "Попробуйте позже — проверка каждые 10 секунд.",
            parse_mode="Markdown")
    
    bot.answer_callback_query(call.id, "✅")

# ========== КАРТОЧКА ==========
@bot.message_handler(func=lambda m: m.text == "📸 Карточка")
def create_card_start(message):
    user_id = message.from_user.id
    banned, ban_msg = check_ban(user_id)
    if banned:
        bot.send_message(user_id, ban_msg, parse_mode="Markdown")
        return
    
    if not has_subscription(user_id):
        bot.send_message(user_id,
            "❌ *Нет подписки!*\n\n"
            "Оплатите через *💝 Донат*\n"
            "• 100 ₽ — 1 карточка\n"
            "• 300 ₽ — 5 карточек\n"
            "• 599 ₽ — месяц\n"
            "• 1099 ₽ — год",
            parse_mode="Markdown")
        return
    
    user_data[user_id] = {"photos": [], "prompt": "", "edits": 0, "last_design": None}
    
    msg = bot.send_message(user_id,
        "📸 *Шаг 1/2*\nОтправьте фото (до 5).\nНажмите *«✅ Готово»*.",
        parse_mode="Markdown",
        reply_markup=types.ReplyKeyboardMarkup(resize_keyboard=True).add(
            types.KeyboardButton("✅ Готово"), types.KeyboardButton("🔙 Назад")))
    bot.register_next_step_handler(msg, collect_photos)

def collect_photos(message):
    user_id = message.from_user.id
    
    if message.text in ["🔙 Назад", "🔙 Назад в меню"]:
        del user_data[user_id]
        bot.send_message(user_id, "↩️ Меню", reply_markup=main_keyboard(user_id))
        return
    
    if message.text == "✅ Готово":
        if len(user_data[user_id]["photos"]) == 0:
            msg = bot.send_message(user_id, "❌ Отправьте фото!")
            bot.register_next_step_handler(msg, collect_photos)
            return
        bot.send_message(user_id, "📝 Опишите дизайн:\nНапример: «Белый фон, цена 2990 ₽ снизу»", reply_markup=back_keyboard())
        bot.register_next_step_handler(message, get_prompt)
        return
    
    if message.photo:
        file_id = message.photo[-1].file_id
        file_info = bot.get_file(file_id)
        downloaded = bot.download_file(file_info.file_path)
        num = len(user_data[user_id]["photos"]) + 1
        path = f"temp/{user_id}_{num}.jpg"
        with open(path, 'wb') as f:
            f.write(downloaded)
        user_data[user_id]["photos"].append(path)
        
        if num >= 5:
            bot.send_message(user_id, "📸 5 фото. Опишите дизайн:", reply_markup=back_keyboard())
            bot.register_next_step_handler(message, get_prompt)
        else:
            msg = bot.send_message(user_id, f"📸 *{num}/5*\nЕщё или *«✅ Готово»*", parse_mode="Markdown",
                reply_markup=types.ReplyKeyboardMarkup(resize_keyboard=True).add(
                    types.KeyboardButton("✅ Готово"), types.KeyboardButton("🔙 Назад")))
            bot.register_next_step_handler(msg, collect_photos)

def get_prompt(message):
    user_id = message.from_user.id
    
    if message.text == "🔙 Назад в меню":
        del user_data[user_id]
        bot.send_message(user_id, "↩️ Меню", reply_markup=main_keyboard(user_id))
        return
    
    prompt = message.text
    
    if not is_safe_text(prompt):
        bot.send_message(user_id, "⚠️ Запрещённый контент.", reply_markup=main_keyboard(user_id))
        return
    
    if not use_card(user_id):
        bot.send_message(user_id, "❌ Закончились карточки! 💝 *Донат* чтобы продлить.")
        return
    
    user_data[user_id]["prompt"] = prompt
    generate_and_send_card(message, user_id, prompt, is_new=True)

def generate_and_send_card(message, user_id, prompt, is_new=False):
    status_msg = bot.send_message(user_id, "🎨 Создаю дизайн...")
    
    ai_json = {"title": prompt[:30], "texts": [prompt], "colors": {"bg": "#FFFFFF", "accent": "#6C2BD9", "text": "#000000"}, "style": "стандартный"}
    
    if DEEPSEEK_API and "ТВОЙ" not in DEEPSEEK_API:
        try:
            resp = requests.post("https://api.deepseek.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {DEEPSEEK_API}", "Content-Type": "application/json"},
                json={"model": "deepseek-chat", "messages": [
                    {"role": "system", "content": "Создай дизайн карточки. Только JSON: {\"title\": \"\", \"texts\": [], \"colors\": {\"bg\": \"\", \"accent\": \"\", \"text\": \"\"}, \"style\": \"\"}"},
                    {"role": "user", "content": prompt}
                ], "max_tokens": 300}, timeout=10)
            if resp.status_code == 200:
                ai_json = json.loads(resp.json()["choices"][0]["message"]["content"].replace("```json","").replace("```","").strip())
        except:
            pass
    
    user_data[user_id]["last_design"] = ai_json
    order_id = str(uuid.uuid4())[:8]
    
    photo_paths = []
    for i, path in enumerate(user_data[user_id]["photos"]):
        new_path = f"temp/{order_id}_{i}.jpg"
        try:
            os.rename(path, new_path)
        except:
            new_path = path
        photo_paths.append(new_path)
    
    orders_db[order_id] = {
        "order_id": order_id, "user_id": user_id,
        "username": message.from_user.username or "нет",
        "type": "card", "photo_paths": photo_paths,
        "prompt": prompt, "ai_design": ai_json,
        "status": "done", "created_at": datetime.now().isoformat(),
        "edits": user_data[user_id].get("edits", 0)
    }
    save_json(ORDERS_FILE, orders_db)
    
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("🔄 Переделать", callback_data=f"redo_{order_id}"),
        types.InlineKeyboardButton("✅ Нравится", callback_data=f"like_{order_id}")
    )
    
    for i, path in enumerate(photo_paths):
        try:
            card_path = generate_card(path, ai_json, i+1, len(photo_paths))
            with open(card_path, 'rb') as f:
                sub = get_user_sub(user_id)
                info = ""
                if sub and sub["type"] in ["monthly", "yearly"]:
                    days = (datetime.fromisoformat(sub["expiry"]) - datetime.now()).days
                    info = f"\n📅 Подписка: *{days}* дн."
                elif sub:
                    info = f"\n🎫 Осталось: *{sub.get('cards_left', 0)}*"
                
                if i == 0:
                    bot.send_photo(user_id, f,
                        caption=f"✅ *Готово! #{order_id}*\n🎨 {ai_json.get('title', '')}{info}\n\n"
                                f"🔄 *Переделать* | ✅ *Нравится*",
                        parse_mode="Markdown", reply_markup=kb)
                else:
                    bot.send_photo(user_id, f)
            os.remove(card_path)
        except:
            pass
    
    try:
        bot.delete_message(user_id, status_msg.message_id)
    except:
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("redo_"))
def redo_card(call):
    user_id = call.from_user.id
    order_id = call.data.replace("redo_", "")
    
    if order_id not in orders_db:
        bot.answer_callback_query(call.id, "❌")
        return
    
    order = orders_db[order_id]
    user_data[user_id] = {
        "photos": order.get("photo_paths", []),
        "prompt": order.get("prompt", ""),
        "edits": order.get("edits", 0) + 1,
        "last_design": order.get("ai_design", {})
    }
    
    bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    
    msg = bot.send_message(user_id,
        f"🔄 *Переделываем #{order_id}*\n\n✏️ Что изменить?\nНапример: «Сделай рамку красной»",
        parse_mode="Markdown", reply_markup=back_keyboard())
    bot.register_next_step_handler(msg, get_redo_prompt)
    bot.answer_callback_query(call.id, "🔄")

def get_redo_prompt(message):
    user_id = message.from_user.id
    
    if message.text == "🔙 Назад в меню":
        del user_data[user_id]
        bot.send_message(user_id, "↩️ Меню", reply_markup=main_keyboard(user_id))
        return
    
    old = user_data[user_id].get("prompt", "")
    combined = f"ИСХОДНЫЙ: {old}\nИЗМЕНИТЬ: {message.text}"
  