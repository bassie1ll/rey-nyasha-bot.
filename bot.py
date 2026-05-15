from collections import deque, defaultdict
from datetime import datetime, timedelta
import datetime as datetime_module
from telegram.ext import Application, MessageHandler, filters, ChatMemberHandler, CommandHandler
from telegram import ChatPermissions
import asyncio
import re
import json
import os
import random

TOKEN = "8652904050:AAH-7__ZMmisdNnzXqG1vnGuhh072RicN5k"
OWNER_ID = 7851552812

STICKER_LIMIT = 4
raid_active = False
chat_muted = False
bot_id = None

stats_data = {"kicks": 0, "bans": 0, "mutes": 0, "raids": 0, "clears": 0, "last_raid": None}
user_stickers = {}
all_stickers = deque()
message_history = defaultdict(list)
user_join_time = {}

# Активность
user_messages = defaultdict(int)
user_daily = defaultdict(int)
user_weekly = defaultdict(int)
user_monthly = defaultdict(int)

user_rest = {}
bot_promoted = set()

# ========== AI НАСТРОЕНИЕ ==========
sentiment_stats = {"positive": 0, "negative": 0, "neutral": 0}
fight_tracker = {}  # отслеживаем пары ссорящихся
toxic_triggers = [
    "мать сдохла", "мразь", "тупорылая", "тупорылое", "тупорылый",
    "ебанутый", "ебанутая", "ебанутое", "тупая", "тупой", "тупое",
    "батя сдох", "ты сдохнешь", "иди нахуй", "пошел нахуй", "пошла нахуй",
    "шлюха", "проститутка", "чтоб ты сдох", "чтоб ты сдохла"
]

# Простые эмоциональные слова
sad_words = ["грустно", "плохо", "ненавижу", "одиноко", "депрессия", "плачу", "обидно", "тоска", "уныние"]
positive_words = ["радостно", "круто", "отлично", "супер", "класс", "весело", "прекрасно", "хорошо"]

def analyze_sentiment(text):
    """Простой анализ настроения"""
    text_lower = text.lower()
    for word in sad_words:
        if word in text_lower:
            sentiment_stats["negative"] += 1
            return "negative"
    for word in positive_words:
        if word in text_lower:
            sentiment_stats["positive"] += 1
            return "positive"
    sentiment_stats["neutral"] += 1
    return "neutral"

def check_toxicity(text):
    """Проверяет на оскорбления"""
    text_lower = text.lower()
    for trigger in toxic_triggers:
        if trigger in text_lower:
            return True, trigger
    return False, None

def check_sadness(text):
    text_lower = text.lower()
    for word in sad_words:
        if word in text_lower:
            return True, word
    return False, None

async def notify_high_ranks(chat_id, context, message):
    """Уведомляет всех с рангом 3+"""
    admins = await context.bot.get_chat_administrators(chat_id)
    for admin in admins:
        user_id = admin.user.id
        if get_user_rank(user_id) >= 3:
            try:
                await context.bot.send_message(user_id, text=message)
            except:
                pass

# ========== ФАЙЛЫ ==========
JOIN_TIMES_FILE = "join_times.json"
WARNS_FILE = "warns.json"
RANKS_FILE = "ranks.json"
REST_FILE = "rest.json"
PROMOTED_FILE = "promoted.json"

def load_warns():
    if os.path.exists(WARNS_FILE):
        try:
            with open(WARNS_FILE, "r") as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_warns(warns):
    with open(WARNS_FILE, "w") as f:
        json.dump(warns, f)

def load_ranks():
    if os.path.exists(RANKS_FILE):
        try:
            with open(RANKS_FILE, "r") as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_ranks(ranks):
    with open(RANKS_FILE, "w") as f:
        json.dump(ranks, f)

def load_rest():
    if os.path.exists(REST_FILE):
        try:
            with open(REST_FILE, "r") as f:
                data = json.load(f)
                return {int(k): datetime.fromisoformat(v) for k, v in data.items()}
        except:
            return {}
    return {}

def save_rest():
    with open(REST_FILE, "w") as f:
        data = {str(k): v.isoformat() for k, v in user_rest.items()}
        json.dump(data, f)

def load_promoted():
    global bot_promoted
    if os.path.exists(PROMOTED_FILE):
        try:
            with open(PROMOTED_FILE, "r") as f:
                data = json.load(f)
                bot_promoted = set(data)
        except:
            bot_promoted = set()
    else:
        bot_promoted = set()

def save_promoted():
    with open(PROMOTED_FILE, "w") as f:
        json.dump(list(bot_promoted), f)

warns = load_warns()
ranks = load_ranks()
user_rest = load_rest()
load_promoted()

def load_join_times():
    global user_join_time
    if os.path.exists(JOIN_TIMES_FILE):
        try:
            with open(JOIN_TIMES_FILE, "r") as f:
                data = json.load(f)
                user_join_time = {int(k): datetime.fromisoformat(v) for k, v in data.items()}
        except:
            user_join_time = {}
    else:
        user_join_time = {}

def save_join_times():
    with open(JOIN_TIMES_FILE, "w") as f:
        data = {str(k): v.isoformat() for k, v in user_join_time.items()}
        json.dump(data, f)

def get_user_rank(user_id):
    if user_id == bot_id:
        return 5
    return ranks.get(str(user_id), 0)

def set_user_rank(user_id, rank):
    ranks[str(user_id)] = rank
    save_ranks(ranks)

def check_rank(user_id, required_rank):
    return get_user_rank(user_id) >= required_rank

def can_mute(user_id): return check_rank(user_id, 3)
def can_ban(user_id): return check_rank(user_id, 4)
def can_mute_chat(user_id): return check_rank(user_id, 5)
def can_warn(user_id): return check_rank(user_id, 4)
def can_clear(user_id): return check_rank(user_id, 2)
def can_view_status(user_id): return check_rank(user_id, 1)

def is_on_rest(user_id):
    if user_id in user_rest:
        if datetime.now() < user_rest[user_id]:
            return True
        else:
            del user_rest[user_id]
            save_rest()
    return False

async def add_warn(chat_id, user_id, reason, context):
    key = f"{chat_id}_{user_id}"
    warns[key] = warns.get(key, 0) + 1
    save_warns(warns)
    if warns[key] >= 3:
        await context.bot.ban_chat_member(chat_id, user_id)
        await context.bot.send_message(chat_id, text=f"🔨 Пользователь забанен за 3 варна.\nПричина: {reason}")
        return True
    return False

async def remove_bot_admin(chat_id, user_id, context):
    if user_id in bot_promoted:
        try:
            await context.bot.promote_chat_member(
                chat_id, user_id,
                can_change_info=False,
                can_post_messages=False,
                can_edit_messages=False,
                can_delete_messages=False,
                can_invite_users=False,
                can_restrict_members=False,
                can_pin_messages=False,
                can_promote_members=False,
                can_manage_chat=False,
                can_manage_video_chats=False
            )
            bot_promoted.discard(user_id)
            save_promoted()
            return True
        except:
            pass
    return False

async def kick_recent_users(chat_id, context, minutes_ago=10):
    kicked_count = 0
    now = datetime.now()
    try:
        admins = await context.bot.get_chat_administrators(chat_id)
        admin_ids = [admin.user.id for admin in admins]
        for user_id, join_time in list(user_join_time.items()):
            if user_id in admin_ids:
                continue
            seconds_ago = (now - join_time).total_seconds()
            if seconds_ago < minutes_ago * 60:
                try:
                    await context.bot.ban_chat_member(chat_id, user_id)
                    await context.bot.unban_chat_member(chat_id, user_id)
                    kicked_count += 1
                    stats_data["kicks"] += 1
                    await asyncio.sleep(0.3)
                except:
                    pass
    except Exception as e:
        print(f"Ошибка при удалении: {e}")
    return kicked_count

async def clear_chat_messages(chat_id, context):
    deleted_count = 0
    for msg_id in list(message_history.get(chat_id, [])):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
            deleted_count += 1
            await asyncio.sleep(0.05)
        except:
            pass
    message_history[chat_id].clear()
    return deleted_count

# ========== КОМАНДЫ ==========
async def chat_mood(update, context):
    """Няша, настроение чата"""
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    
    if not can_view_status(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий.")
        return
    
    total = sum(sentiment_stats.values())
    if total == 0:
        await update.message.reply_text("🌸 Пока недостаточно данных для анализа настроения чата.")
        return
    
    positive_pct = sentiment_stats["positive"] / total * 100
    negative_pct = sentiment_stats["negative"] / total * 100
    neutral_pct = sentiment_stats["neutral"] / total * 100
    
    mood_text = ""
    if negative_pct > 50:
        mood_text = "😟 В чате напряжённая атмосфера. Давайте будем добрее друг к другу!"
    elif positive_pct > 50:
        mood_text = "😊 В чате отличное настроение! Так держать!"
    else:
        mood_text = "😐 В чате спокойно."
    
    await update.message.reply_text(
        f"🌸 **Настроение чата** 🌸\n\n"
        f"😊 Позитивные: {positive_pct:.1f}%\n"
        f"😠 Негативные: {negative_pct:.1f}%\n"
        f"😐 Нейтральные: {neutral_pct:.1f}%\n\n"
        f"📊 Всего сообщений проанализировано: {total}\n\n"
        f"{mood_text}",
        parse_mode="Markdown"
    )

async def get_user_info(update, context):
    chat_id = update.effective_chat.id
    user = update.effective_user
    user_id = user.id
    rank = get_user_rank(user_id)
    warn_count = warns.get(f"{chat_id}_{user_id}", 0)
    join_time = user_join_time.get(user_id)
    if join_time:
        days_in_chat = (datetime.now() - join_time).days
        join_str = join_time.strftime("%d.%m.%Y")
        duration = f"{days_in_chat} дн" if days_in_chat > 0 else "сегодня"
    else:
        join_str = "неизвестно"
        duration = "неизвестно"
    total_msgs = user_messages.get(user_id, 0)
    day_msgs = user_daily.get(user_id, 0)
    week_msgs = user_weekly.get(user_id, 0)
    month_msgs = user_monthly.get(user_id, 0)
    rest_text = ""
    if is_on_rest(user_id):
        until = user_rest[user_id]
        days_left = (until - datetime.now()).days
        rest_text = f"\n😴 **Отдых:** до {until.strftime('%d.%m.%Y')} ({days_left} дн)"
    text = f"🐱 **Это котенок** @{user.username or user.first_name}\n"
    text += f"🟢 Состоит в чате\n"
    text += f"⚜️ **Ранг:** {rank} / 5\n"
    text += f"❕ **Предупреждения:** {warn_count} / 3\n"
    text += f"🏠 **Гражданство беседы:** {join_str} ({duration})\n"
    text += f"📊 **Актив (день|неделя|месяц|весь):** {day_msgs} | {week_msgs} | {month_msgs} | {total_msgs}"
    if rest_text:
        text += rest_text
    await update.message.reply_text(text, parse_mode="Markdown")

async def chat_status(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_view_status(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    history_count = len(message_history.get(chat_id, []))
    recent_users = 0
    for uid, join_time in user_join_time.items():
        if datetime.now() - join_time < timedelta(minutes=10):
            recent_users += 1
    await update.message.reply_text(
        f"🌸 **Статус чата** 🌸\n\n"
        f"🔒 Режим ЧС: **{'АКТИВЕН' if chat_muted else 'НЕТ'}**\n"
        f"🥾 Свежих участников (<10 мин): {recent_users}\n"
        f"📜 Сообщений в истории: {history_count}\n\n"
        f"📊 **Статистика:**\n"
        f"🔨 Банов: {stats_data['bans']}\n"
        f"🔇 Мутов: {stats_data['mutes']}\n"
        f"🥾 Киков: {stats_data['kicks']}\n"
        f"🚫 Рейдов: {stats_data['raids']}\n"
        f"🧹 Очисток: {stats_data['clears']}",
        parse_mode="Markdown"
    )

async def set_rank(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    creator = await context.bot.get_chat_administrators(chat_id)
    is_creator = False
    for admin in creator:
        if admin.user.id == user_id and admin.status == "creator":
            is_creator = True
            break
    if not is_creator:
        await update.message.reply_text("❌ Только владелец группы может выдавать ранги.")
        return
    try:
        text = update.message.text
        match = re.search(r'Няша, ранг @(\S+)\s+(\d+)', text)
        if not match:
            await update.message.reply_text("❌ Использование: `Няша, ранг @user 3`")
            return
        username = match.group(1)
        new_rank = int(match.group(2))
        if new_rank < 0 or new_rank > 5:
            await update.message.reply_text("❌ Ранг должен быть от 0 до 5.")
            return
        target_id = None
        async for member in context.bot.get_chat_administrators(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
        if not target_id:
            async for member in context.bot.get_chat_members(chat_id):
                if member.user.username == username:
                    target_id = member.user.id
                    break
        if not target_id:
            await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
            return
        set_user_rank(target_id, new_rank)
        await update.message.reply_text(f"✅ Пользователю @{username} выдан ранг {new_rank}.")
    except:
        await update.message.reply_text("❌ Ошибка. Использование: `Няша, ранг @user 3`")

async def nanya_promote(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    creator = await context.bot.get_chat_administrators(chat_id)
    is_creator = False
    for admin in creator:
        if admin.user.id == user_id and admin.status == "creator":
            is_creator = True
            break
    if not is_creator:
        await update.message.reply_text("❌ Только владелец может подписывать участников.")
        return
    text = update.message.text
    match = re.search(r'Няша, подписать @(\S+)\s+(.+)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, подписать @user Роль`")
        return
    username = match.group(1)
    role = match.group(2)
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    try:
        await context.bot.promote_chat_member(
            chat_id, target_id,
            can_change_info=False,
            can_post_messages=False,
            can_edit_messages=False,
            can_delete_messages=False,
            can_invite_users=False,
            can_restrict_members=False,
            can_pin_messages=False,
            can_promote_members=False,
            can_manage_chat=False,
            can_manage_video_chats=False
        )
        bot_promoted.add(target_id)
        save_promoted()
        await context.bot.set_chat_administrator_custom_title(chat_id, target_id, role)
        await update.message.reply_text(f"✅ Пользователь @{username} подписан как «{role}»")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")

async def nanya_demote(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    creator = await context.bot.get_chat_administrators(chat_id)
    is_creator = False
    for admin in creator:
        if admin.user.id == user_id and admin.status == "creator":
            is_creator = True
            break
    if not is_creator:
        await update.message.reply_text("❌ Только владелец может снимать подпись.")
        return
    text = update.message.text
    match = re.search(r'Няша, снять подпись @(\S+)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, снять подпись @user`")
        return
    username = match.group(1)
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    await remove_bot_admin(chat_id, target_id, context)
    await update.message.reply_text(f"✅ Снята подпись с @{username}")

async def nanya_rest(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute_chat(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'Няша, рест @(\S+)\s+([\d\.]+)([мчдн]?)\s*(.*)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, рест @user 30д`")
        return
    username = match.group(1)
    value = float(match.group(2))
    unit = match.group(3)
    reason = match.group(4) if match.group(4) else "Отдых"
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    if unit == "м":
        minutes = int(value)
    elif unit == "ч":
        minutes = int(value * 60)
    elif unit == "д":
        minutes = int(value * 60 * 24)
    elif unit == "н":
        minutes = int(value * 60 * 24 * 7)
    else:
        minutes = int(value)
    if minutes > 525600:
        await update.message.reply_text("❌ Слишком большой срок! Максимум 365 дней.")
        return
    until_date = datetime.now() + timedelta(minutes=minutes)
    user_rest[target_id] = until_date
    save_rest()
    await update.message.reply_text(f"😴 Пользователь @{username} отправлен на отдых до {until_date.strftime('%d.%m.%Y %H:%M')}\nПричина: {reason}")

async def nanya_unrest(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute_chat(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'Няша, анрест @(\S+)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, анрест @user`")
        return
    username = match.group(1)
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    if target_id in user_rest:
        del user_rest[target_id]
        save_rest()
        await update.message.reply_text(f"✅ Снят отдых с @{username}")
    else:
        await update.message.reply_text(f"❌ У @{username} нет активного отдыха")

async def warn_user(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_warn(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'Няша, варн @(\S+)\s*(.*)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, варн @user причина`")
        return
    username = match.group(1)
    reason = match.group(2) if match.group(2) else "Нарушение правил"
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    banned = await add_warn(chat_id, target_id, reason, context)
    warn_count = warns.get(f"{chat_id}_{target_id}", 0)
    if banned:
        stats_data["bans"] += 1
        await update.message.reply_text(f"🔨 Пользователь @{username} получил 3 варна и был забанен.\nПричина: {reason}")
    else:
        await update.message.reply_text(f"⚠️ Пользователь @{username} получил варн. Всего: {warn_count}/3.\nПричина: {reason}")

async def remove_warn(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_warn(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'Няша, снять варн @(\S+)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, снять варн @user`")
        return
    username = match.group(1)
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    key = f"{chat_id}_{target_id}"
    warns[key] = max(0, warns.get(key, 0) - 1)
    save_warns(warns)
    await update.message.reply_text(f"✅ Снят варн с @{username}. Теперь: {warns[key]}/3")

async def nanya_ban(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_ban(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    if update.message.reply_to_message:
        target_id = update.message.reply_to_message.from_user.id
        reason = text.replace("Няша, удали", "").strip() if "Няша, удали" in text else "Нарушение правил"
    else:
        match = re.search(r'Няша, удали @(\S+)\s*(.*)', text)
        if not match:
            await update.message.reply_text("❌ Использование: `Няша, удали @user` или ответ на сообщение")
            return
        username = match.group(1)
        reason = match.group(2) if match.group(2) else "Нарушение правил"
        target_id = None
        async for member in context.bot.get_chat_administrators(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
        if not target_id:
            async for member in context.bot.get_chat_members(chat_id):
                if member.user.username == username:
                    target_id = member.user.id
                    break
        if not target_id:
            await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
            return
    await remove_bot_admin(chat_id, target_id, context)
    await context.bot.ban_chat_member(chat_id, target_id)
    stats_data["bans"] += 1
    await update.message.reply_text(f"🔨 Пользователь забанен.\n📝 Причина: {reason}")

async def nanya_unmute(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'Няша, верни @(\S+)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `Няша, верни @user`")
        return
    username = match.group(1)
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    await context.bot.restrict_chat_member(chat_id, target_id, ChatPermissions(
        can_send_messages=True,
        can_send_media_messages=True,
        can_send_other_messages=True,
        can_send_polls=True,
        can_add_web_page_previews=True
    ))
    await update.message.reply_text(f"✅ Снят мут с пользователя @{username}")

async def nanya_mute(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    text = update.message.text
    match = re.search(r'в угол @(\S+)\s+([\d\.]+)([мчд]?)\s*(.*)', text)
    if not match:
        await update.message.reply_text("❌ Использование: `в угол @user 10м причина`")
        return
    username = match.group(1)
    value = float(match.group(2))
    unit = match.group(3)
    reason = match.group(4) if match.group(4) else "Нарушение правил"
    target_id = None
    async for member in context.bot.get_chat_administrators(chat_id):
        if member.user.username == username:
            target_id = member.user.id
            break
    if not target_id:
        async for member in context.bot.get_chat_members(chat_id):
            if member.user.username == username:
                target_id = member.user.id
                break
    if not target_id:
        await update.message.reply_text(f"❌ Пользователь @{username} не найден.")
        return
    if unit == "м":
        minutes = int(value)
    elif unit == "ч":
        minutes = int(value * 60)
    elif unit == "д":
        minutes = int(value * 60 * 24)
    else:
        minutes = int(value)
    if minutes > 525600:
        await update.message.reply_text("❌ Слишком большой срок! Максимум 365 дней.")
        return
    if minutes < 1:
        await update.message.reply_text("❌ Время должно быть больше 0.")
        return
    until_date = datetime.now() + timedelta(minutes=minutes)
    await context.bot.restrict_chat_member(chat_id, target_id, ChatPermissions(can_send_messages=False), until_date=until_date)
    stats_data["mutes"] += 1
    if minutes >= 1440:
        await update.message.reply_text(f"🔇 Мут на {minutes/1440:.1f} дней.\n📝 Причина: {reason}")
    elif minutes >= 60:
        await update.message.reply_text(f"🔇 Мут на {minutes/60:.1f} часов.\n📝 Причина: {reason}")
    else:
        await update.message.reply_text(f"🔇 Мут на {minutes} минут.\n📝 Причина: {reason}")

async def nanya_clear(update, context):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_clear(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    await update.message.reply_text("🧹 Очищаю чат...")
    deleted = await clear_chat_messages(chat_id, context)
    stats_data["clears"] += 1
    await update.message.reply_text(f"✅ Удалено {deleted} сообщений.")

async def mute_chat_command(update, context):
    global chat_muted
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute_chat(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    if chat_muted:
        await update.message.reply_text("❌ Чат уже заморожен.")
        return
    chat_muted = True
    stats_data["raids"] += 1
    stats_data["last_raid"] = datetime.now()
    try:
        await context.bot.set_chat_permissions(chat_id, ChatPermissions(
            can_send_messages=False,
            can_send_media_messages=True,
            can_send_other_messages=True,
            can_send_polls=True,
            can_add_web_page_previews=True
        ))
        await context.bot.send_message(chat_id, text="🔴 **ЧАТ ЗАМОРОЖЕН!** (только текст)\nДля разморозки: `Няша, верни чат`", parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")
        chat_muted = False

async def unmute_chat_command(update, context):
    global chat_muted, raid_active
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    if not can_mute_chat(user_id):
        await update.message.reply_text("❌ Твой ранг слишком низкий для этой команды.")
        return
    if not chat_muted:
        await update.message.reply_text("❌ Чат не заморожен.")
        return
    chat_muted = False
    raid_active = False
    try:
        await context.bot.set_chat_permissions(chat_id, ChatPermissions(
            can_send_messages=True,
            can_send_media_messages=True,
            can_send_other_messages=True,
            can_send_polls=True,
            can_add_web_page_previews=True
        ))
        await context.bot.send_message(chat_id, text="✅ **Чат разморожен!**", parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")

async def ai_handle_fight(update, context, toxic_word):
    """Обработчик ссор"""
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    user = update.effective_user
    now = datetime.now()
    
    # Ищем последнюю активную ссору
    for pair_key, data in list(fight_tracker.items()):
        if user_id in pair_key:
            other_id = pair_key[0] if pair_key[1] == user_id else pair_key[1]
            time_diff = (now - data["time"]).total_seconds()
            
            if time_diff < 300:  # 5 минут
                if not data["muted"]:
                    # Первый раз: мут обоим на 10 минут
                    data["muted"] = True
                    data["time"] = now
                    
                    # Мутим обоих
                    until_date = now + timedelta(minutes=10)
                    await context.bot.restrict_chat_member(chat_id, user_id, ChatPermissions(can_send_messages=False), until_date=until_date)
                    await context.bot.restrict_chat_member(chat_id, other_id, ChatPermissions(can_send_messages=False), until_date=until_date)
                    
                    # Уведомление в чат
                    await context.bot.send_message(
                        chat_id,
                        text=f"⚠️ {user.first_name}, пожалуйста, прекратите ссору!\n"
                             f"Обоим участникам выдан мут на 10 минут.\n"
                             f"Прошу, идите в ЛС, чтобы не устраивать срач тут."
                    )
                    
                    # Пинг админов (ранг 3+)
                    admins = await context.bot.get_chat_administrators(chat_id)
                    for admin in admins:
                        admin_rank = get_user_rank(admin.user.id)
                        if admin_rank >= 3:
                            try:
                                await context.bot.send_message(
                                    admin.user.id,
                                    text=f"🚨 В чате ссора между @{user.username} и @{data['username']}\n"
                                         f"Выдан мут на 10 минут. Если продолжится — будут варны."
                                )
                            except:
                                pass
                    return True
                    
                elif not data["warned"]:
                    # Второй раз: варн обоим
                    data["warned"] = True
                    
                    await add_warn(chat_id, user_id, f"Продолжение ссоры (слово: {toxic_word})", context)
                    await add_warn(chat_id, other_id, f"Продолжение ссоры (слово: {toxic_word})", context)
                    
                    await context.bot.send_message(
                        chat_id,
                        text=f"⚠️ Ссора продолжается! Обоим участникам выдан ВАРН.\n"
                             f"Ещё одно нарушение — бан."
                    )
                    
                    # Повторный пинг админов
                    admins = await context.bot.get_chat_administrators(chat_id)
                    for admin in admins:
                        admin_rank = get_user_rank(admin.user.id)
                        if admin_rank >= 3:
                            try:
                                await context.bot.send_message(
                                    admin.user.id,
                                    text=f"🚨🚨 СРОЧНО! Ссора в чате между @{user.username} и @{data['username']} продолжается!\n"
                                         f"Выданы варны. Требуется вмешательство."
                                )
                            except:
                                pass
                    return True
    
    # Начинаем новую ссору
    # Найдём предыдущее сообщение (ответил ли пользователь кому-то)
    if update.message.reply_to_message:
        other_id = update.message.reply_to_message.from_user.id
        other_name = update.message.reply_to_message.from_user.username or update.message.reply_to_message.from_user.first_name
        fight_tracker[(user_id, other_id)] = {
            "time": now,
            "muted": False,
            "warned": False,
            "username": other_name
        }
    
    return False

async def nanya_chat(update, context):
    if not update.message or not update.message.text:
        return
    
    # Подсчёт активности
    user_id = update.effective_user.id
    now_hour = datetime.now().hour
    chat_id = update.effective_chat.id
    
    user_messages[user_id] += 1
    user_weekly[user_id] += 1
    user_monthly[user_id] += 1
    if 6 <= now_hour < 18:
        user_daily[user_id] += 1
    
    # ========== AI АНАЛИЗ ==========
    text = update.message.text
    user = update.effective_user
    
    # 1. Анализ настроения для статистики
    analyze_sentiment(text)
    
    # 2. Проверка на оскорбления (твои триггеры)
    is_toxic, toxic_word = check_toxicity(text)
    if is_toxic:
        # Проверяем, есть ли активная ссора
        handled = await ai_handle_fight(update, context, toxic_word)
        if not handled:
            # Если это просто оскорбление без ответа
            warn_count = warns.get(f"{chat_id}_{user_id}", 0) + 1
            if warn_count >= 2:
                await context.bot.ban_chat_member(chat_id, user_id)
                await context.bot.send_message(chat_id, text=f"🔨 {user.first_name} забанен за повторные оскорбления (слово: {toxic_word})")
            else:
                warns[f"{chat_id}_{user_id}"] = warn_count
                save_warns(warns)
                await context.bot.send_message(chat_id, text=f"⚠️ {user.first_name}, пожалуйста, не используй оскорбления! Это предупреждение {warn_count}/2.")
        return
    
    # 3. Поддержка грустных участников
    is_sad, sad_word = check_sadness(text)
    if is_sad and random.random() < 0.3:
        await context.bot.send_message(chat_id, text=f"🌸 {user.first_name}, я с тобой! Если хочешь поговорить — я здесь. Обнимаю! 🤗")
        return
    
    # ========== РАЗГОВОРНЫЕ КОМАНДЫ ==========
    lower_text = text.lower().strip()
    if not lower_text.startswith("няша"):
        return
    
    rest = lower_text[5:].strip()
    if rest.startswith(","):
        rest = rest[1:].strip()
    if rest.startswith("."):
        rest = rest[1:].strip()
    
    if "люблю тебя" in rest or "люблю" in rest:
        await update.message.reply_text("🌸 Я тебя тоже, кисенок! 🌸")
    elif "как дела" in rest:
        await update.message.reply_text("✨ Всё отлично! А ты как? ✨")
    elif "глючишь" in rest or "глючит" in rest:
        await update.message.reply_text("😳 Ой, я правда глючу? Сообщи об этом владельцу. Я уверена, она исправит баги!")
    elif "обниму" in rest or "обнять" in rest:
        await update.message.reply_text("🤗 Конечно можно, котенок! 🤗")
    elif "делаешь" in rest or "делаешь?" in rest:
        await update.message.reply_text("🐟 Сижу и ем рыбку. А ты? 🐟")
    elif "привет" in rest:
        await update.message.reply_text("👋 Привет-привет! Как настроение?")
    elif "пока" in rest:
        await update.message.reply_text("👋 Пока-пока! Заходи ещё!")
    elif "спасибо" in rest:
        await update.message.reply_text("🌸 Пожалуйста! Всегда рада помочь! 🌸")
    elif "ты кто" in rest or "кто ты" in rest:
        await update.message.reply_text("🌸 Я — Рэй Няша. Создана помогать группам, и поддерживать участников! 🌸")
    elif "твой любимый напиток" in rest or "любимый напиток" in rest:
        await update.message.reply_text("🍑 Фанта! Особенно персиковая.. ОБОЖАЮ ЕЁ!! 🍑")
    elif "твоя любимая еда" in rest or "любимая еда" in rest:
        await update.message.reply_text("🐟 Рыба во всех видах! Особенно шпроты.. Почему она такая вкусная? 🐟")
    elif "умная" in rest or "молодец" in rest:
        await update.message.reply_text("😊 Спасибо! Я стараюсь! 😊")

async def help_command(update, context):
    await update.message.reply_text(
        "🌸 **Рэй Няша — Команды** 🌸\n\n"
        "**Модерация (ранг 3+):**\n"
        "`Няша, удали @user` - забанить\n"
        "`Няша, удали` (ответ на сообщение) - забанить\n"
        "`в угол @user 10м` - мут\n"
        "`Няша, верни @user` - снять мут\n"
        "`Няша, убери` - очистить чат (ранг 2+)\n\n"
        "**Варны и ранги (ранг 4+):**\n"
        "`Няша, варн @user причина` - выдать варн\n"
        "`Няша, снять варн @user` - снять варн\n\n"
        "**Отдых (ранг 5):**\n"
        "`Няша, рест @user 30д` - отправить на отдых\n"
        "`Няша, анрест @user` - снять отдых\n\n"
        "**Только для владельца:**\n"
        "`Няша, ранг @user 0-5` - выдать ранг\n"
        "`Няша, подписать @user роль` - выдать админку без прав\n"
        "`Няша, снять подпись @user` - снять админку\n\n"
        "**Управление чатом (ранг 5):**\n"
        "`Няша, чат` - закрыть чат\n"
        "`Няша, верни чат` - открыть чат\n\n"
        "**Информация:**\n"
        "`Няша, кто я` - информация о себе\n"
        "`Няша, статус чата` - статистика\n"
        "`Няша, настроение чата` - анализ настроения\n"
        "`список команд` - помощь\n\n"
        "💬 **Просто напиши:**\n"
        "`Няша, я люблю тебя`\n"
        "`Няша, как дела?`\n"
        "И я отвечу! 🥰",
        parse_mode="Markdown"
    )

async def anti_raid(update, context):
    global raid_active, all_stickers, message_history, chat_muted
    
    if not update.message:
        return
    
    chat_id = update.effective_chat.id
    now = datetime.now()
    
    # Сохраняем стикеры и гифки
    if update.message.sticker or update.message.animation:
        message_history[chat_id].append(update.message.message_id)
        if len(message_history[chat_id]) > 200:
            message_history[chat_id] = message_history[chat_id][-200:]
    
    # Реагируем только на стикеры
    if not update.message.sticker:
        return
    
    # Проверяем права бота
    bot_member = await context.bot.get_chat_member(chat_id, context.bot.id)
    if bot_member.status != "administrator":
        print("❌ Бот не админ в чате", chat_id)
        return
    
    user_id = update.effective_user.id
    
    # Личный спам (кик за 2 стикера за 1 секунду)
    if user_id not in user_stickers:
        user_stickers[user_id] = deque()
    
    while user_stickers[user_id] and now - user_stickers[user_id][0] > timedelta(seconds=1):
        user_stickers[user_id].popleft()
    
    user_stickers[user_id].append(now)
    
    if len(user_stickers[user_id]) >= 2:
        try:
            await context.bot.ban_chat_member(chat_id, user_id)
            await context.bot.unban_chat_member(chat_id, user_id)
            await context.bot.send_message(chat_id, text=f"🥾 {update.effective_user.first_name} кикнут за спам стикерами")
            stats_data["kicks"] += 1
            user_stickers[user_id].clear()
            return
        except Exception as e:
            print(f"Ошибка кика: {e}")
    
    # Рейд (4+ стикера за 2 секунды)
    all_stickers.append(now)
    while all_stickers and now - all_stickers[0] > timedelta(seconds=2):
        all_stickers.popleft()
    
    print(f"📊 Стикеров за 2 сек: {len(all_stickers)} (лимит: {STICKER_LIMIT})")
    
    if len(all_stickers) >= STICKER_LIMIT and not chat_muted:
        chat_muted = True
        raid_active = True
        stats_data["raids"] += 1
        stats_data["last_raid"] = datetime.now()
        
        print("🚨 РЕЙД ОБНАРУЖЕН!")
        
        try:
            await context.bot.set_chat_permissions(chat_id, ChatPermissions(
                can_send_messages=False,
                can_send_media_messages=True,
                can_send_other_messages=True,
                can_send_polls=True,
                can_add_web_page_previews=True
            ))
            
            kicked_recent = await kick_recent_users(chat_id, context, minutes_ago=10)
            deleted = await clear_chat_messages(chat_id, context)
            
            result_text = f"✅ **РЕЙД ОСТАНОВЛЕН!**\n\n"
            result_text += f"🔒 Чат заморожен\n"
            result_text += f"🥾 Удалено участников: {kicked_recent}\n"
            result_text += f"🧹 Очищено сообщений: {deleted}\n"
            result_text += f"Для разморозки: `Няша, верни чат`"
            
            await context.bot.send_message(chat_id, text=result_text, parse_mode="Markdown")
            
        except Exception as e:
            print(f"Ошибка при рейде: {e}")
            chat_muted = False
        
        all_stickers.clear()
    
    # Если чат закрыт — продолжаем удалять свежих участников
    if chat_muted:
        await kick_recent_users(chat_id, context, minutes_ago=10)

async def track_join(update, context):
    for member in update.chat_member.new_chat_members:
        if member.id != context.bot.id:
            user_join_time[member.id] = datetime.now()
            save_join_times()

async def greet_new_group(update, context):
    global bot_id
    for member in update.chat_member.new_chat_members:
        if member.id == context.bot.id:
            bot_id = context.bot.id
            chat_id = update.chat_member.chat.id
            bot_member = await context.bot.get_chat_member(chat_id, context.bot.id)
            
            # Даём ранг 5 владельцу по ID
            if OWNER_ID:
                set_user_rank(OWNER_ID, 5)
                print(f"👑 Владельцу (ID: {OWNER_ID}) выдан ранг 5")
            
            # Также даём ранг 5 создателю группы (на всякий случай)
            admins = await context.bot.get_chat_administrators(chat_id)
            for admin in admins:
                if admin.status == "creator":
                    set_user_rank(admin.user.id, 5)
                    print(f"👑 Создателю группы {admin.user.first_name} выдан ранг 5")
            
            if bot_member.status == "administrator":
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="🌸 **Рэй Няша готова!** 🌸\n\n"
                         "Напишите `список команд` для управления мной.\n"
                         "⚡ Автозащита от рейдов активирована!\n"
                         "🧠 AI-детектор ссор активирован!\n"
                         "📊 Анализ настроения чата включён!\n\n"
                         "💬 Просто напишите **Няша, ...** и я отвечу!\n"
                         "👑 Владельцу автоматически выдан ранг 5!"
                )
            else:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="👋 Дайте мне права администратора и напишите `Няша, статус чата`"
                )
            return

app = Application.builder().token(TOKEN).build()

app.add_handler(MessageHandler(filters.Regex(r'^список команд$'), help_command))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, кто я$'), get_user_info))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, статус чата$'), chat_status))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, настроение чата$'), chat_mood))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, ранг @'), set_rank))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, подписать @'), nanya_promote))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, снять подпись @'), nanya_demote))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, рест @'), nanya_rest))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, анрест @'), nanya_unrest))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, варн @'), warn_user))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, снять варн @'), remove_warn))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, убери$'), nanya_clear))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, чат$'), mute_chat_command))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, верни чат$'), unmute_chat_command))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, удали'), nanya_ban))
app.add_handler(MessageHandler(filters.Regex(r'^Няша, верни @'), nanya_unmute))
app.add_handler(MessageHandler(filters.Regex(r'^в угол @'), nanya_mute))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, nanya_chat))
app.add_handler(ChatMemberHandler(greet_new_group, ChatMemberHandler.CHAT_MEMBER))
app.add_handler(ChatMemberHandler(track_join, ChatMemberHandler.CHAT_MEMBER))
app.add_handler(MessageHandler(filters.ALL, anti_raid))

load_join_times()
print("🌸 Рэй Няша запущена!")
print("👑 Владелец группы автоматически получает ранг 5")
print("🧠 AI-детектор ссор активирован!")
print("📊 Анализ настроения чата включён!")
print("📋 Команды: список команд, Няша, статус чата, Няша, настроение чата")
app.run_polling()