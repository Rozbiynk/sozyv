#!/usr/bin/env python3
"""Созыв — Telegram-бот: /созыв отмечает всех участников беседы, как @everyone в Discord.

У каждого участника в беседе свой эмодзи; /эмодзи меняет его на случайный свободный и
присылает новый ответом на команду. Работает, только если бот — администратор беседы.

Bot API не отдаёт список участников. Полный список берётся через MTProto (Telethon, ботам-админам
channels.getParticipants разрешён), если есть ключи приложения в /etc/sozyv/api (api_id и api_hash
по строке, my.telegram.org). Без них бот знает тех, кого видел: авторов сообщений, вошедших,
администраторов беседы.

Токен — systemd credential `token` (или SOZYV_TOKEN_FILE), состояние — $STATE_DIRECTORY/state.json.
"""
import asyncio
import html
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request

STATE_DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/sozyv")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
API_KEYS_FILE = os.environ.get("SOZYV_API_FILE", "/etc/sozyv/api")
API_TIMEOUT = 70
POLL_TIMEOUT = 50
MENTIONS_PER_MESSAGE = 5    # Telegram уведомляет только первых 5 отмеченных в сообщении
CHECK_LIMIT = 150           # больше участников — не проверяем каждого через getChatMember

ADMIN_STATUSES = ("administrator", "creator")
NEED_ADMIN = ("Чтобы созывать всех, сделайте меня администратором беседы — без этого Telegram "
              "не показывает мне участников. Никакие отдельные права давать не нужно.")

# Права, которые Telegram предлагает при добавлении бота: только «управление беседой» — без него не админ
ADMIN_RIGHTS = {k: k == "can_manage_chat" for k in (
    "is_anonymous", "can_manage_chat", "can_delete_messages", "can_manage_video_chats",
    "can_restrict_members", "can_promote_members", "can_change_info", "can_invite_users",
    "can_post_stories", "can_edit_stories", "can_delete_stories")}

SUMMON = {"созыв", "sozyv", "all", "everyone"}
EMOJI = {"эмодзи", "emoji"}
EVERYONE = re.compile(r"(?<![\w@])@(?:everyone|all)\b", re.I)   # как в Discord, без команды
HELP = {"start", "help", "помощь"}

POOL = (
    "🐶 🐱 🐭 🐹 🐰 🦊 🐻 🐼 🐨 🐯 🦁 🐮 🐷 🐸 🐵 🐔 🐧 🐦 🐤 🦆 🦅 🦉 🦇 🐺 🐗 🐴 🦄 🐝 🐛 🦋 "
    "🐌 🐞 🐜 🦗 🦂 🐢 🐍 🦎 🦖 🦕 🐙 🦑 🦐 🦞 🦀 🐡 🐠 🐟 🐬 🐳 🐋 🦈 🐊 🐅 🐆 🦓 🦍 🐘 🦛 🦏 "
    "🐪 🦒 🦘 🐃 🐂 🐄 🐎 🐖 🐏 🐑 🦙 🐐 🦌 🐕 🐩 🐈 🐓 🦃 🦚 🦜 🦢 🦩 🐇 🦝 🦨 🦡 🦦 🦥 🐁 "
    "🐿 🦔 🐉 🌵 🎄 🌲 🌳 🌴 🌱 🌿 🍀 🍁 🍄 🌷 🌹 🌺 🌸 🌼 🌻 🌞 🌝 🌚 🌙 ⭐ 🌟 ⚡ 🔥 🌈 ⛄ "
    "🌊 🍏 🍎 🍐 🍊 🍋 🍌 🍉 🍇 🍓 🍒 🍑 🥭 🍍 🥥 🥝 🍅 🍆 🥑 🥦 🥕 🌽 🥔 🥐 🥖 🧀 🥚 🥞 🥓 "
    "🍗 🌭 🍔 🍟 🍕 🌮 🌯 🥗 🍝 🍜 🍣 🍤 🍩 🍪 🎂 🍰 🧁 🍫 🍬 🍭 🍯 🥛 ☕ 🍵 🧃 🍺 🧊 ⚽ 🏀 🏈 "
    "⚾ 🎾 🏐 🏉 🎱 🏓 🏸 🥊 🎣 🛹 🎿 🏆 🎯 🎲 🧩 🎮 🎸 🎹 🥁 🎺 🎻 🎨 🎬 🎤 🎧 🚀 🛸 🚁 ⛵ 🚂 "
    "🚗 🚕 🚌 🚲 🛴 ⚓ 🗿 🏰 🗼 🎡 🎢 🎪 ⛺ 🌋 🗻 💎 🔮 🧲 💡 🔦 📯 🔔 🎁 🎈 🎉 🪁 🧸 "
    "👑 🎩 🧢 👓 🦷 👻 👽 🤖 🎃 💀 🤡 👾 🧠 💫 💥 🌀 🍿 🧨 🪐 🌍 🧭 ⌛ ⏰ 📦 📚 📌 🔑"
).split()


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def read_token():
    path = os.environ.get("SOZYV_TOKEN_FILE")
    if not path:
        creds = os.environ.get("CREDENTIALS_DIRECTORY")
        path = os.path.join(creds, "token") if creds else "/etc/sozyv/token"
    with open(path) as f:
        return f.read().strip()


class ApiError(Exception):
    def __init__(self, code, description):
        super().__init__(f"{code}: {description}")
        self.code = code


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def __call__(self, method, **params):
        data = json.dumps(params).encode()
        for attempt in range(5):
            req = urllib.request.Request(self.base + method, data=data,
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
                    body = json.load(r)
            except urllib.error.HTTPError as e:
                try:
                    body = json.load(e)
                except ValueError:
                    raise ApiError(e.code, "bad response") from None
            except OSError as e:   # обрыв через VPN (SSL EOF, сброс, таймаут) — повторить
                if attempt >= 3 or method == "getUpdates":
                    raise
                log(f"{method}: {e}, повтор")
                time.sleep(1 + attempt)
                continue
            if body.get("ok"):
                return body["result"]
            retry = body.get("parameters", {}).get("retry_after")
            if body.get("error_code") == 429 and retry and attempt < 4:
                time.sleep(retry + 1)
                continue
            raise ApiError(body.get("error_code"), body.get("description"))


class State:
    """{"offset": N, "chats": {chat_id: {user_id: emoji}}} — ключи строками (JSON)."""

    def __init__(self, path=STATE_FILE):
        self.path = path
        try:
            with open(path) as f:
                d = json.load(f)
        except FileNotFoundError:
            d = {}
        self.offset = d.get("offset", 0)
        self.chats = d.get("chats", {})

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"offset": self.offset, "chats": self.chats}, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def members(self, chat_id):
        return self.chats.setdefault(str(chat_id), {})

    def free_emoji(self, chat_id, exclude=()):
        used = set(self.members(chat_id).values()) | set(exclude)
        free = [e for e in POOL if e not in used]
        return random.choice(free or POOL)

    def add(self, chat_id, user):
        """Запомнить участника; True, если он новый."""
        if user.get("is_bot"):
            return False
        m = self.members(chat_id)
        uid = str(user["id"])
        if uid in m:
            return False
        m[uid] = self.free_emoji(chat_id)
        return True

    def remove(self, chat_id, user_id):
        return self.members(chat_id).pop(str(user_id), None) is not None

    def set_emoji(self, chat_id, user, emoji):
        """Свой эмодзи; False, если он уже у другого участника беседы."""
        self.add(chat_id, user)
        m = self.members(chat_id)
        uid = str(user["id"])
        if any(e == emoji and u != uid for u, e in m.items()):
            return False
        m[uid] = emoji
        return True

    def reroll(self, chat_id, user):
        self.add(chat_id, user)
        m = self.members(chat_id)
        uid = str(user["id"])
        m[uid] = self.free_emoji(chat_id, exclude=[m[uid]])
        return m[uid]

    def sync(self, chat_id, users):
        """Состав беседы целиком: добавить новых, убрать отсутствующих; эмодзи остальных не трогать."""
        ids = {str(u["id"]) for u in users if not u.get("is_bot")}
        m = self.members(chat_id)
        for uid in set(m) - ids:
            del m[uid]
        for u in users:
            self.add(chat_id, u)

    def migrate(self, old_id, new_id):
        old = self.chats.pop(str(old_id), {})
        self.members(new_id).update(old)


def mtproto_peer(chat_id):
    """Bot API id беседы → (тип, id) в MTProto: -100XXXXXXXXXX — супергруппа, -N — обычная группа."""
    if chat_id < -10**12:
        return "channel", -chat_id - 10**12
    return "chat", -chat_id


class Roster:
    """Полный список участников через MTProto под тем же ботом (Telethon из venv)."""

    def __init__(self, token, api_id, api_hash, session):
        self.token, self.api_id, self.api_hash, self.session = token, api_id, api_hash, session

    @classmethod
    def load(cls, token):
        try:
            with open(API_KEYS_FILE) as f:
                api_id, api_hash = f.read().split()[:2]
        except (OSError, ValueError):
            return None
        return cls(token, int(api_id), api_hash, os.path.join(STATE_DIR, "mtproto"))

    def fetch(self, chat_id):
        return asyncio.run(asyncio.wait_for(self._fetch(chat_id), 90))

    async def _fetch(self, chat_id):
        from telethon import TelegramClient
        from telethon.tl.types import PeerChannel, PeerChat
        kind, pid = mtproto_peer(chat_id)
        peer = PeerChannel(pid) if kind == "channel" else PeerChat(pid)
        client = TelegramClient(self.session, self.api_id, self.api_hash)
        await client.start(bot_token=self.token)
        try:
            users = await client.get_participants(peer)
        finally:
            await client.disconnect()
        return [{"id": u.id, "is_bot": bool(u.bot)} for u in users if not u.deleted]


BARE = re.compile(r"(созыв|эмодзи)(?!\w)\s*(.*)", re.I | re.S)   # русские команды без слэша


def parse_command(text, bot_username):
    """'/созыв@bot текст' или 'Созыв текст' → ('созыв', 'текст'); иначе (None, '').

    Без слэша — только русские команды и только первым словом сообщения."""
    m = BARE.match(text or "")
    if m:
        return m[1].lower(), m[2].strip()
    m = re.match(r"/(\S+)\s*(.*)", text or "", re.S)
    if not m:
        return None, ""
    name, _, target = m[1].partition("@")
    if target and target.lower() != bot_username.lower():
        return None, ""
    return name.lower(), m[2].strip()


def is_emoji(s):
    """Ровно один эмодзи, включая составные: 👍🏽, 👨‍👩‍👧, 🇷🇺, 1️⃣, ❤️."""
    if not s or len(s) > 16:
        return False
    bases = joins = flags = 0
    for i, ch in enumerate(s):
        c = ord(ch)
        if c == 0x200D:
            joins += 1
        elif c in (0xFE0F, 0x20E3) or 0x1F3FB <= c <= 0x1F3FF or 0xE0020 <= c <= 0xE007F:
            continue                                     # селектор, keycap, цвет кожи, теги флагов
        elif 0x1F1E6 <= c <= 0x1F1FF:
            flags += 1
        elif ch in "#*0123456789":
            if "\u20e3" not in s[i:i + 3]:
                return False
            bases += 1
        elif (0x1F000 <= c <= 0x1FAFF or 0x2600 <= c <= 0x27BF or 0x2300 <= c <= 0x23FF
              or 0x2B00 <= c <= 0x2BFF or 0x2190 <= c <= 0x21FF or 0x2900 <= c <= 0x297F
              or c in (0xA9, 0xAE, 0x2122, 0x2139, 0x203C, 0x2049, 0x3030, 0x303D, 0x3297, 0x3299)):
            bases += 1
        else:
            return False
    if flags:
        return flags == 2 and bases == 0
    return bases >= 1 and bases - joins == 1


def mention(uid, emoji):
    return f'<a href="tg://user?id={uid}">{emoji}</a>'


class Bot:
    def __init__(self, api, state, roster=None):
        self.api = api
        self.state = state
        self.roster = roster
        self.me = api("getMe")

    def add_link(self):
        """Ссылка «добавить в беседу» — Telegram сразу просит выдать права администратора."""
        return f"https://t.me/{self.me['username']}?startgroup=sozyv&admin=manage_chat"

    def reply(self, msg, text, reply_to=None, **extra):
        params = dict(**extra,chat_id=msg["chat"]["id"], text=text, parse_mode="HTML",
                      link_preview_options={"is_disabled": True},
                      reply_parameters={"message_id": reply_to or msg["message_id"],
                                        "allow_sending_without_reply": True})
        if msg.get("is_topic_message"):
            params["message_thread_id"] = msg["message_thread_id"]
        return self.api("sendMessage", **params)

    def handle(self, upd):
        if "message" in upd:
            self.on_message(upd["message"])
        elif "chat_member" in upd:
            cm = upd["chat_member"]
            user = cm["new_chat_member"]["user"]
            if cm["new_chat_member"]["status"] in ("left", "kicked"):
                self.state.remove(cm["chat"]["id"], user["id"])
            elif cm["new_chat_member"]["status"] in ("member", "administrator", "creator", "restricted"):
                self.state.add(cm["chat"]["id"], user)
        elif "my_chat_member" in upd:
            self.on_my_status(upd["my_chat_member"])

    def on_my_status(self, cm):
        chat = cm["chat"]
        if chat["type"] not in ("group", "supergroup"):
            return
        old, new = cm["old_chat_member"]["status"], cm["new_chat_member"]["status"]
        if new in ("left", "kicked"):
            self.state.chats.pop(str(chat["id"]), None)
        elif new in ADMIN_STATUSES and old not in ADMIN_STATUSES:
            self.api("sendMessage", chat_id=chat["id"],
                     text="Готово, я администратор. /созыв — позвать всех, /эмодзи — сменить свой эмодзи.")
        elif new == "member" and old in ADMIN_STATUSES + ("left", "kicked"):
            self.api("sendMessage", chat_id=chat["id"], text=NEED_ADMIN)

    def on_message(self, msg):
        chat = msg["chat"]
        group = chat["type"] in ("group", "supergroup")
        if "migrate_to_chat_id" in msg:
            self.state.migrate(chat["id"], msg["migrate_to_chat_id"])
            return
        if group:
            if msg.get("from") and not msg.get("sender_chat"):
                self.state.add(chat["id"], msg["from"])
            for u in msg.get("new_chat_members", []):
                self.state.add(chat["id"], u)
            if "left_chat_member" in msg:
                self.state.remove(chat["id"], msg["left_chat_member"]["id"])

        text = msg.get("text") or msg.get("caption")
        cmd, arg = parse_command(text, self.me["username"])
        if cmd is None and group and text and EVERYONE.search(text):
            cmd, arg = "созыв", re.sub(r"[ \t]{2,}", " ", EVERYONE.sub("", text)).strip()
        if cmd is None:
            return
        if not group:
            if cmd in HELP | SUMMON | EMOJI:
                self.reply(msg, self.help_text(), reply_markup={"inline_keyboard": [[
                    {"text": "➕ Добавить в беседу", "url": self.add_link()}]]})
            return
        if cmd in SUMMON and not self.is_admin(chat["id"]):
            self.reply(msg, NEED_ADMIN)
            return
        if cmd in SUMMON:
            self.summon(msg, arg)
        elif cmd in EMOJI:
            if msg.get("sender_chat"):
                return
            if not arg:
                self.reply(msg, self.state.reroll(chat["id"], msg["from"]))
            elif not is_emoji(arg):
                self.reply(msg, "Это не эмодзи. Пример: <code>эмодзи 🐸</code> — свой, "
                                "просто <code>эмодзи</code> — случайный.")
            elif self.state.set_emoji(chat["id"], msg["from"], arg):
                self.reply(msg, arg)
            else:
                self.reply(msg, f"{arg} уже у другого участника — выберите другой.")
        elif cmd in HELP - {"start"}:   # /start приходит сам при добавлении по ссылке — там ответит on_my_status
            self.reply(msg, self.help_text())

    def help_text(self):
        return ("<b>Созыв</b> — отмечает всех участников беседы, как @everyone в Discord.\n\n"
                "/созыв <i>[текст]</i> или @everyone в сообщении — позвать всех "
                "(ответом на сообщение — позвать к нему)\n"
                "/эмодзи — сменить свой эмодзи на случайный, /эмодзи 🐸 — поставить свой\n"
                "Русские команды можно и без слэша, первым словом: «созыв на игру», «эмодзи 🐸».\n\n"
                "Добавьте меня кнопкой ниже — Telegram сразу предложит сделать меня администратором. "
                "Без этого он не показывает мне участников; отдельные права не нужны.")

    def is_admin(self, chat_id):
        return self.api("getChatMember", chat_id=chat_id,
                        user_id=self.me["id"])["status"] in ADMIN_STATUSES

    def refresh(self, chat_id):
        """Полный состав через MTProto; не вышло — добавить администраторов и убрать вышедших."""
        if self.roster:
            try:
                self.state.sync(chat_id, self.roster.fetch(chat_id))
                return
            except Exception as e:
                log("mtproto:", type(e).__name__, e)
        try:
            for a in self.api("getChatAdministrators", chat_id=chat_id):
                self.state.add(chat_id, a["user"])
        except ApiError as e:
            log("getChatAdministrators:", e)
        members = self.state.members(chat_id)
        if len(members) > CHECK_LIMIT:
            return
        for uid in list(members):
            try:
                st = self.api("getChatMember", chat_id=chat_id, user_id=int(uid))["status"]
            except ApiError as e:
                if e.code == 400:   # пользователь удалён или не найден
                    members.pop(uid, None)
                continue
            if st in ("left", "kicked"):
                members.pop(uid, None)

    def summon(self, msg, text):
        chat_id = msg["chat"]["id"]
        self.refresh(chat_id)
        members = list(self.state.members(chat_id).items())
        if not members:
            self.reply(msg, "Я пока никого здесь не знаю — пусть кто-нибудь напишет /эмодзи.")
            return
        target = msg.get("reply_to_message", {}).get("message_id") or msg["message_id"]
        head = "📣 <b>Созыв!</b>"
        if text:
            head += "\n" + html.escape(text)[:2500]
        for i in range(0, len(members), MENTIONS_PER_MESSAGE):   # текст — в каждом сообщении
            part = " ".join(mention(uid, e) for uid, e in members[i:i + MENTIONS_PER_MESSAGE])
            self.reply(msg, f"{head}\n\n{part}", reply_to=target)


def setup(api):
    api("setMyCommands", commands=[
        {"command": "sozyv", "description": "Созыв — отметить всех (то же, что /созыв)"},
        {"command": "emoji", "description": "Сменить свой эмодзи (то же, что /эмодзи)"},
        {"command": "help", "description": "Что я умею"},
    ])
    api("setMyDefaultAdministratorRights", rights=ADMIN_RIGHTS)
    api("setMyDescription", description=(
        "Отмечаю всех участников беседы по команде /созыв — как @everyone в Discord. "
        "У каждого свой эмодзи, сменить — /эмодзи. Добавьте меня в группу и сделайте администратором."))
    api("setMyShortDescription", short_description="/созыв — отметить всех в беседе, как @everyone")


def main():
    token = read_token()
    api = Telegram(token)
    state = State()
    roster = Roster.load(token)
    while True:
        try:
            bot = Bot(api, state, roster)
            setup(api)
            break
        except (ApiError, OSError) as e:
            log("start:", e)
            time.sleep(10)
    log(f"started as @{bot.me['username']}, chats: {len(state.chats)}, "
        f"members list: {'mtproto' if roster else 'seen only'}")
    while True:
        try:
            updates = api("getUpdates", offset=state.offset, timeout=POLL_TIMEOUT,
                          allowed_updates=["message", "chat_member", "my_chat_member"])
        except (ApiError, OSError) as e:
            log("getUpdates:", e)
            time.sleep(5)
            continue
        for upd in updates:
            state.offset = upd["update_id"] + 1
            try:
                bot.handle(upd)
            except (ApiError, OSError) as e:
                log("update", upd["update_id"], "failed:", e)
            except Exception as e:  # не падать из-за одного странного обновления
                log("update", upd["update_id"], "crashed:", type(e).__name__, e)
        if updates:
            state.save()


if __name__ == "__main__":
    main()
