import unittest
from unittest.mock import patch
import bot

class Shop(unittest.TestCase):
    @patch("bot.api")
    def test_purchase(self, api):
        db = bot.open_store(":memory:")
        def msg(uid, **fields):
            bot.handle(db, {"message":{"chat":{"id":uid,"type":"private"}, **fields}}, 1)
        doc = dict(document={"file_id":"file"}, caption="50 PDF")
        msg(2, **doc)
        self.assertIsNone(bot.product(db,"item:1"))
        db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)", ("PDF",50,"file"))
        p = dict(invoice_payload="item:1", currency="XTR", total_amount=50)
        for price in (10,50):
            bot.handle(db, {"pre_checkout_query":dict(p,id="q",total_amount=price)}, 1)
            self.assertEqual(api.call_args.kwargs["ok"],False)
        api.reset_mock()
        for _ in range(2):
            msg(2, successful_payment=dict(p,telegram_payment_charge_id="abc"))
        api.assert_called_once_with("sendDocument", chat_id=2, document="file", caption="PDF")
        msg(1,text="/hide 1")
        msg(3,text="get:1")
        self.assertEqual(api.call_args.args[0],"sendMessage")
        msg(2,text="get:1")
        self.assertEqual(api.call_args.args[0],"sendDocument")
        msg(2,refunded_payment={"telegram_payment_charge_id":"abc"})
        msg(2,text="get:1")
        self.assertEqual(api.call_args.args[0],"sendMessage")
        db.close()

    @patch("bot.api")
    @patch.dict("os.environ", SUPPORT="@support")
    def test_custom_icons(self, api):
        db = bot.open_store(":memory:")
        for cmd, icon in [("/start", ("🛍", bot.NEWS["🛍"])), ("/paysupport", bot.SUPPORT_ICON)]:
            bot.handle(db, {"message": {"chat": {"id": 2, "type": "private"}, "text": cmd}}, 1)
            data = api.call_args.kwargs
            self.assertTrue(data["text"].startswith(icon[0]))
            self.assertEqual(data["entities"], [{"type": "custom_emoji", "offset": 0,
                             "length": 2, "custom_emoji_id": icon[1]}])
        db.close()

    @patch("bot.api")
    def test_icon_fallback(self, api):
        api.side_effect = [bot.urllib.error.HTTPError("", 400, "", {}, None), True]
        bot.send(2, "Каталог", bot.button("Покупки", "/orders"), icon=bot.CATALOG)
        data = api.call_args.kwargs
        self.assertNotIn("entities", data)
        self.assertEqual(data["text"], "🖥 Каталог")
        self.assertIn("reply_markup", data)

    @patch.dict("os.environ", VIP_CHAT_ID="-123")
    @patch("bot.api")
    def test_vip(self, api):
        db = bot.open_store(":memory:")
        api.side_effect = [{"id": 5}, {"can_invite_users": True}, None,
                           {"invite_link": "https://t.me/+example"}, None, None]
        bot.handle(db, {"message": {"chat": {"id": 1, "type": "private"}, "text": "/vip"}}, 1)
        api.side_effect = None
        api.return_value = {"invite_link":"https://t.me/+example"}
        def msg(uid, text):
            bot.handle(db, {"message":{"chat":{"id":uid,"type":"private"}, "text":text}}, 1)
        msg(1, "/keys TEST1 TEST2 TEST3 TEST1")
        self.assertEqual(bot.available(db), 3)
        for cmd in ("/start", "/catalog", "/oxide", "/access", "qty:1:2", "item:1:2:1:70", "item:1:2:1:70", "/profile", "allow:1"):
            msg(2, cmd)
        self.assertFalse(bot.owns_vip(db, 2))
        self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone()[0],1)
        self.assertNotIn("sendInvoice", [c.args[0] for c in api.call_args_list])
        msg(1, "allow:1")
        self.assertTrue(bot.owns_vip(db, 2))
        self.assertEqual(bot.available(db), 1)
        msg(2, "order:1")
        data = api.call_args.kwargs
        self.assertIn("TEST1\nTEST2", data["text"])
        self.assertEqual(data["reply_markup"]["inline_keyboard"][0][0]["url"], "https://t.me/+example")
        msg(3, "order:1")
        self.assertNotIn("TEST1", api.call_args.kwargs["text"])
        msg(3, "item:1:1:1:70")
        self.assertEqual(bot.available(db), 0)
        msg(1, "deny:2")
        self.assertEqual(bot.available(db), 1)
        api.reset_mock()
        for user in (3, 2):
            bot.handle(db, {"chat_join_request":{"chat":{"id":-123},"from":{"id":user}}}, 1)
        api.assert_called_once_with("approveChatJoinRequest", chat_id=-123, user_id=2)
        db.close()

    @patch("bot.api")
    @patch.dict("os.environ", CHANNEL_URL="https://t.me/+example")
    def test_shop_menu(self, api):
        db = bot.open_store(":memory:")
        bot.handle(db, {"message":{"chat":{"id":2,"type":"private"}, "text":"/start"}}, 1)
        data = api.call_args.kwargs
        self.assertIn("FaustShop", data["text"])
        self.assertEqual([r[0]["callback_data"] for r in data["reply_markup"]["inline_keyboard"]], ["/catalog","/profile"])
        bot.handle(db, {"callback_query":{"id":"a","message":{"message_id":7,"chat":{"id":2,"type":"private"}},"from":{"id":2,"first_name":"Test"},"data":"/profile"}}, 1)
        self.assertEqual(api.call_args.args[0], "editMessageText")
        data = api.call_args.kwargs
        self.assertEqual(data["message_id"], 7)
        self.assertTrue(data["text"].startswith("🥺 FaustShop · Профиль\n\nИмя · Test"))
        self.assertEqual(data["entities"][0]["custom_emoji_id"], "5197545864276495943")
        purchases = data["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(purchases["callback_data"], "/orders")
        self.assertEqual(purchases["icon_custom_emoji_id"], bot.NEWS["🛍"])
        self.assertEqual(data["reply_markup"]["inline_keyboard"][2][0]["url"], "https://t.me/+example")
        db.close()

    @patch.dict("os.environ", VIP_CHAT_ID="-123")
    @patch("bot.api")
    def test_panel(self, api):
        db = bot.open_store(":memory:")
        db.execute("INSERT INTO products(title,file) VALUES('Phantom',?)", (bot.VIP,))
        api.return_value = {"invite_link":"https://t.me/+example"}
        def run(uid, cmd, cb=False):
            m = {"chat":{"type":"private","id":uid},"text":cmd,"message_id":77}
            update = {"callback_query":{"message":m,"from":{"id":uid},"data":cmd,"id":"q"}} if cb else {"message":m}
            bot.handle(db, update, 1)
        run(2, "/start")
        self.assertEqual([c.args[0] for c in api.call_args_list], ["deleteMessage", "sendMessage"])
        run(2,"add:7",True)
        run(2,"TEST")
        self.assertEqual(bot.available(db,7),0)
        run(1,bot.PANEL)
        run(1,"manage:7",True)
        run(1,"add:7",True)
        run(1,"WEEK1 WEEK2")
        self.assertEqual(bot.available(db,1),0)
        self.assertEqual(bot.price(db,7),350)
        run(1,"price:7",True)
        run(1,"3,75")
        run(2,"item:7:1:1:350",True)
        self.assertEqual(bot.available(db,7),2)
        run(2,"item:7:1:1:375",True)
        run(1,"remove:7",True)
        run(1,"WEEK1 WEEK2")
        self.assertEqual(bot.available(db,7),0)
        run(1,"allow:1",True)
        run(1,"remove:7",True)
        run(1,"WEEK1")
        run(2,"order:1",True)
        self.assertIn("7 дней\nWEEK1",api.call_args.kwargs["text"])
        api.reset_mock()
        run(1,"broadcast",True)
        run(1,"Обновление")
        run(1,"publish:77",True)
        run(1,"publish:77",True)
        self.assertEqual([c.kwargs["chat_id"] for c in api.call_args_list if c.args[0]=="forwardMessage"],[1,2])
        db.close()

    @patch("bot.api")
    def test_decision_icons(self, api):
        rows = [bot.button("Да", "allow:5", "success"), bot.button("Нет", "deny:5", "danger")]
        api.side_effect = [bot.urllib.error.HTTPError("", 400, "", {}, None), True]
        bot.send(1, "Заявка", rows)
        first, second = [c.kwargs["reply_markup"]["inline_keyboard"] for c in api.call_args_list]
        self.assertEqual([r[0]["icon_custom_emoji_id"] for r in first],
                         ["5206607081334906820", "5210952531676504517"])
        self.assertEqual([r[0]["text"] for r in second], ["✔️ Да", "❌ Нет"])
        self.assertEqual([r[0]["callback_data"] for r in second], ["allow:5", "deny:5"])
        self.assertEqual(bot.button("Да", "publish:3")[0]["icon_custom_emoji_id"], bot.CHECK[1])

    @patch("bot.api")
    def test_preview(self, api):
        db = bot.open_store(":memory:")
        db.execute("INSERT INTO stock(code) VALUES('TEST')")
        def view(cmd):
            bot.handle(db, {"message":{"chat":{"id":2,"type":"private"},"text":cmd}}, 1)
            return api.call_args.kwargs
        self.assertIn("1 шт.", view("/oxide")["reply_markup"]["inline_keyboard"][0][0]["text"])
        self.assertIn("В наличии · 1", view("qty:1:1")["text"])
        self.assertIn("пока закрыт", view("item:1:1:1:70")["text"])
        db.execute("INSERT INTO products(file,active) VALUES(?,0)", (bot.VIP,))
        self.assertIn("пуст", view("/oxide")["text"])
        db.close()

    @patch("bot.api")
    def test_news_icons(self, api):
        text = "💎 Phantom(Root) · 1 день\n🎮 Oxide Survival Island\n\n💵 Цена\n🟢 Остаток\n🔒 Закрыто"
        bot.send(2, text, [bot.button("Помощь", "/paysupport")])
        data = api.call_args.kwargs
        raw = data["text"].encode("utf-16-le")
        self.assertEqual(len(data["entities"]), 5)
        for entity in data["entities"]:
            start = entity["offset"] * 2
            symbol = raw[start:start+entity["length"]*2].decode("utf-16-le")
            self.assertEqual(bot.NEWS[symbol], entity["custom_emoji_id"])
        self.assertEqual(data["reply_markup"]["inline_keyboard"][0][0]["icon_custom_emoji_id"], bot.NEWS["💬"])
