"""Тесты бота без сети: python3 -m unittest test_sozyv"""
import os
import tempfile
import unittest

import sozyv

GROUP = {"id": -100500, "type": "supergroup"}
ALICE = {"id": 1, "is_bot": False, "first_name": "A"}
BOB = {"id": 2, "is_bot": False, "first_name": "B"}
BOT = {"id": 9, "is_bot": True, "first_name": "X"}


class FakeApi:
    def __init__(self):
        self.sent = []
        self.statuses = {}
        self.admins = []
        self.bot_status = "administrator"

    def __call__(self, method, **p):
        if method == "getMe":
            return {"id": 777, "username": "sozyv_test_bot"}
        if method == "sendMessage":
            self.sent.append(p)
            return {"message_id": 1000 + len(self.sent)}
        if method == "getChatAdministrators":
            return [{"user": u, "status": "administrator"} for u in self.admins]
        if method == "getChatMember":
            if p["user_id"] == 777:
                return {"status": self.bot_status}
            st = self.statuses.get(p["user_id"], "member")
            if st == "gone":
                raise sozyv.ApiError(400, "user not found")
            return {"status": st}
        raise AssertionError(method)


class FakeRoster:
    def __init__(self, users=None, fail=False):
        self.users, self.fail = users or [], fail

    def fetch(self, chat_id):
        if self.fail:
            raise ConnectionError("no route")
        return self.users


def my_status(old, new, chat_id=GROUP["id"]):
    return {"my_chat_member": {"chat": {**GROUP, "id": chat_id},
                               "old_chat_member": {"status": old, "user": {"id": 777}},
                               "new_chat_member": {"status": new, "user": {"id": 777}}}}


def msg(user, text, mid=10, **kw):
    return {"message": {"message_id": mid, "chat": GROUP, "from": user, "text": text, **kw}}


class Test(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.api = FakeApi()
        self.state = sozyv.State(os.path.join(self.dir.name, "state.json"))
        self.bot = sozyv.Bot(self.api, self.state)

    def tearDown(self):
        self.dir.cleanup()

    def test_parse(self):
        p = sozyv.parse_command
        self.assertEqual(p("/созыв", "sozyv_test_bot"), ("созыв", ""))
        self.assertEqual(p("/Созыв@Sozyv_Test_Bot на игру", "sozyv_test_bot"), ("созыв", "на игру"))
        self.assertEqual(p("/созыв\nстрока", "sozyv_test_bot"), ("созыв", "строка"))
        self.assertEqual(p("/созыв@other_bot", "sozyv_test_bot"), (None, ""))
        self.assertEqual(p("привет", "sozyv_test_bot"), (None, ""))
        self.assertEqual(p(None, "sozyv_test_bot"), (None, ""))
        self.assertEqual(p("Созыв на игру", "sozyv_test_bot"), ("созыв", "на игру"))
        self.assertEqual(p("эмодзи 🐸", "sozyv_test_bot"), ("эмодзи", "🐸"))
        self.assertEqual(p("Эмодзи", "sozyv_test_bot"), ("эмодзи", ""))
        self.assertEqual(p("созыв!", "sozyv_test_bot"), ("созыв", "!"))
        for t in ("поменяй эмодзи", "эмодзишки", "созывать", "emoji 🐸", "sozyv"):
            self.assertEqual(p(t, "sozyv_test_bot"), (None, ""), t)

    def test_is_emoji(self):
        for e in ("🐸", "❤️", "👍🏽", "👨‍👩‍👧", "🇷🇺", "1️⃣", "🏳️‍🌈", "⚡", "🏴󠁧󠁢󠁳󠁣󠁴󠁿"):
            self.assertTrue(sozyv.is_emoji(e), e)
        for e in ("", "a", "🐸🐸", "🐸 ", "1", "🇷", "🇷🇺🇺🇦", "x🐸", "<b>"):
            self.assertFalse(sozyv.is_emoji(e), e)

    def test_summon_mentions_everyone_seen(self):
        self.bot.handle(msg(ALICE, "привет"))
        self.bot.handle(msg(BOT, "я бот"))
        self.bot.handle({"message": {"message_id": 11, "chat": GROUP, "from": ALICE,
                                     "new_chat_members": [BOB]}})
        self.bot.handle(msg(ALICE, "/созыв <b>на игру</b>", mid=12))
        self.assertEqual(len(self.api.sent), 1)
        text = self.api.sent[0]["text"]
        m = self.state.members(GROUP["id"])
        self.assertIn(f'<a href="tg://user?id=1">{m["1"]}</a>', text)
        self.assertIn(f'<a href="tg://user?id=2">{m["2"]}</a>', text)
        self.assertNotIn("id=9", text)
        self.assertIn("&lt;b&gt;на игру&lt;/b&gt;", text)
        self.assertEqual(self.api.sent[0]["reply_parameters"]["message_id"], 12)
        self.assertNotEqual(m["1"], m["2"])

    def test_summon_reply_targets_original_and_topic(self):
        self.bot.handle(msg(ALICE, "/sozyv", mid=20, reply_to_message={"message_id": 5},
                            is_topic_message=True, message_thread_id=3))
        sent = self.api.sent[0]
        self.assertEqual(sent["reply_parameters"]["message_id"], 5)
        self.assertEqual(sent["message_thread_id"], 3)

    def test_summon_adds_admins_and_drops_left(self):
        self.api.admins = [BOB, BOT]
        self.bot.handle(msg(ALICE, "hi"))
        self.state.members(GROUP["id"])["3"] = "🐶"
        self.state.members(GROUP["id"])["4"] = "🐱"
        self.api.statuses = {3: "left", 4: "gone"}
        self.bot.handle(msg(ALICE, "/созыв"))
        self.assertEqual(set(self.state.members(GROUP["id"])), {"1", "2"})

    def test_summon_split(self):
        for i in range(60):
            self.state.members(GROUP["id"])[str(100 + i)] = sozyv.POOL[i]
        self.bot.handle(msg(ALICE, "/созыв"))
        self.assertEqual(len(self.api.sent), 13)
        total = sum(s["text"].count("tg://user") for s in self.api.sent)
        self.assertEqual(total, 61)
        self.assertTrue(all(m["text"].startswith("📣") for m in self.api.sent))

    def test_text_repeated_in_every_part(self):
        for i in range(8):
            self.state.members(GROUP["id"])[str(100 + i)] = sozyv.POOL[i]
        self.bot.handle(msg(ALICE, "/созыв на игру в 20:00"))
        self.assertEqual(len(self.api.sent), 2)
        self.assertTrue(all("на игру в 20:00" in m["text"] for m in self.api.sent))

    def test_everyone_in_text(self):
        self.bot.handle(msg(ALICE, "го играть @everyone  через час", mid=40))
        self.assertEqual(len(self.api.sent), 1)
        self.assertIn("го играть через час", self.api.sent[0]["text"])
        self.assertNotIn("@everyone", self.api.sent[0]["text"])
        self.assertEqual(self.api.sent[0]["reply_parameters"]["message_id"], 40)
        for t in ("пишите на mail@everyone.ru", "@everyone_fan привет", "@@everyone"):
            self.bot.handle(msg(ALICE, t))
        self.assertEqual(len(self.api.sent), 1)
        self.bot.handle(msg(ALICE, "@All"))
        self.assertEqual(len(self.api.sent), 2)

    def test_everyone_needs_admin(self):
        self.api.bot_status = "member"
        self.bot.handle(msg(ALICE, "@everyone"))
        self.assertEqual(self.api.sent[-1]["text"], sozyv.NEED_ADMIN)

    def test_emoji_reroll(self):
        self.bot.handle(msg(ALICE, "hi"))
        before = self.state.members(GROUP["id"])["1"]
        self.bot.handle(msg(ALICE, "/эмодзи", mid=30))
        after = self.state.members(GROUP["id"])["1"]
        self.assertNotEqual(before, after)
        self.assertEqual(self.api.sent[-1]["text"], after)
        self.assertEqual(self.api.sent[-1]["reply_parameters"]["message_id"], 30)

    def test_custom_emoji(self):
        self.api.bot_status = "member"                    # и без прав админа
        self.bot.handle(msg(ALICE, "эмодзи 🐸", mid=50))
        self.assertEqual(self.state.members(GROUP["id"])["1"], "🐸")
        self.assertEqual(self.api.sent[-1]["text"], "🐸")
        self.assertEqual(self.api.sent[-1]["reply_parameters"]["message_id"], 50)
        self.bot.handle(msg(BOB, "/emoji 🐸"))
        self.assertIn("уже у другого", self.api.sent[-1]["text"])
        self.assertNotEqual(self.state.members(GROUP["id"])["2"], "🐸")
        self.bot.handle(msg(BOB, "Эмодзи котик"))
        self.assertIn("Это не эмодзи", self.api.sent[-1]["text"])
        self.bot.handle(msg(ALICE, "эмодзи 🐸"))                # свой же — можно
        self.assertEqual(self.api.sent[-1]["text"], "🐸")

    def test_bare_summon(self):
        self.bot.handle(msg(ALICE, "Созыв на игру"))
        self.assertIn("на игру", self.api.sent[-1]["text"])
        self.bot.handle(msg(ALICE, "ну что, созыв?"))
        self.assertEqual(len(self.api.sent), 1)

    def test_emoji_unique_until_pool_exhausted(self):
        for i in range(len(sozyv.POOL) - 2):
            self.state.add(GROUP["id"], {"id": 1000 + i})
        self.bot.handle(msg(ALICE, "/emoji"))
        values = list(self.state.members(GROUP["id"]).values())
        self.assertEqual(len(values), len(set(values)))

    def test_leave_and_migrate_and_kick_bot(self):
        self.bot.handle(msg(ALICE, "hi"))
        self.bot.handle(msg(BOB, "hi"))
        self.bot.handle({"message": {"message_id": 1, "chat": GROUP, "from": BOB,
                                     "left_chat_member": BOB}})
        self.assertEqual(set(self.state.members(GROUP["id"])), {"1"})
        self.bot.handle({"message": {"message_id": 2, "chat": GROUP, "from": ALICE,
                                     "migrate_to_chat_id": -100600}})
        self.assertEqual(set(self.state.members(-100600)), {"1"})
        self.assertNotIn(str(GROUP["id"]), self.state.chats)
        self.bot.handle(my_status("administrator", "kicked", chat_id=-100600))
        self.assertNotIn("-100600", self.state.chats)

    def test_private_help(self):
        self.bot.handle({"message": {"message_id": 1, "chat": {"id": 1, "type": "private"},
                                     "from": ALICE, "text": "/start"}})
        self.assertIn("Созыв", self.api.sent[0]["text"])
        button = self.api.sent[0]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["url"], "https://t.me/sozyv_test_bot?startgroup=sozyv&admin=manage_chat")
        self.assertEqual(self.state.chats, {})

    def test_group_start_from_link_is_silent(self):
        self.bot.handle(msg(ALICE, "/start@sozyv_test_bot sozyv"))
        self.bot.handle(msg(ALICE, "/help"))
        self.assertEqual(len(self.api.sent), 1)

    def test_commands_need_admin(self):
        self.api.bot_status = "member"
        self.bot.handle(msg(ALICE, "/созыв"))
        self.bot.handle(msg(ALICE, "/эмодзи"))
        self.assertEqual(self.api.sent[0]["text"], sozyv.NEED_ADMIN)
        self.assertEqual(self.api.sent[1]["text"], self.state.members(GROUP["id"])["1"])   # эмодзи — без админа
        self.assertEqual(set(self.state.members(GROUP["id"])), {"1"})   # запомнен, но без созыва

    def test_my_status_messages(self):
        self.bot.handle(my_status("left", "member"))
        self.assertEqual(self.api.sent[-1]["text"], sozyv.NEED_ADMIN)
        self.bot.handle(my_status("member", "administrator"))
        self.assertIn("Готово", self.api.sent[-1]["text"])
        self.bot.handle(my_status("administrator", "member"))
        self.assertEqual(self.api.sent[-1]["text"], sozyv.NEED_ADMIN)
        self.assertEqual(len(self.api.sent), 3)

    def test_roster_full_list(self):
        self.bot.roster = FakeRoster([ALICE, BOB, BOT, {"id": 5, "is_bot": False}])
        self.state.members(GROUP["id"])["3"] = "🐶"          # ушёл, пока бот не видел
        self.bot.handle(msg(ALICE, "hi"))
        keep = self.state.members(GROUP["id"])["1"]
        self.bot.handle(msg(ALICE, "/созыв"))
        self.assertEqual(set(self.state.members(GROUP["id"])), {"1", "2", "5"})
        self.assertEqual(self.state.members(GROUP["id"])["1"], keep)
        self.assertEqual(self.api.sent[-1]["text"].count("tg://user"), 3)

    def test_roster_failure_falls_back(self):
        self.bot.roster = FakeRoster(fail=True)
        self.api.admins = [BOB]
        self.bot.handle(msg(ALICE, "/созыв"))
        self.assertEqual(self.api.sent[-1]["text"].count("tg://user"), 2)

    def test_mtproto_peer(self):
        self.assertEqual(sozyv.mtproto_peer(-1003649205100), ("channel", 3649205100))
        self.assertEqual(sozyv.mtproto_peer(-4012345678), ("chat", 4012345678))

    def test_api_retries_network_errors(self):
        import io, json, urllib.error
        from unittest import mock
        calls = []

        def urlopen(req, timeout):
            calls.append(1)
            if len(calls) < 3:
                raise urllib.error.URLError("EOF occurred in violation of protocol")
            return io.BytesIO(json.dumps({"ok": True, "result": 1}).encode())

        with mock.patch("urllib.request.urlopen", urlopen), mock.patch("time.sleep"):
            self.assertEqual(sozyv.Telegram("t")("sendMessage", text="x"), 1)
            self.assertEqual(len(calls), 3)
            calls.clear()
            with self.assertRaises(OSError):   # getUpdates повторяет главный цикл
                sozyv.Telegram("t")("getUpdates")
            self.assertEqual(len(calls), 1)

    def test_state_roundtrip(self):
        self.state.add(GROUP["id"], ALICE)
        self.state.offset = 42
        self.state.save()
        again = sozyv.State(self.state.path)
        self.assertEqual(again.offset, 42)
        self.assertEqual(again.chats, self.state.chats)


if __name__ == "__main__":
    unittest.main()
