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
        msg(2,"pay:1:2:55:1")
        self.pay(db, api, 110)
        self.assertTrue(bot.owns_vip(db, 2))
        self.assertEqual(bot.available(db), 1)
        msg(2, "order:1")
        data = api.call_args.kwargs
        self.assertIn("TEST1\nTEST2", data["text"])
        self.assertEqual(data["reply_markup"]["inline_keyboard"][-2][0]["url"], "https://t.me/+example")
        msg(3, "order:1")
        self.assertNotIn("TEST1", api.call_args.kwargs["text"])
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
        self.assertEqual(api.call_args.args[0],"editMessageText")
        data = api.call_args.kwargs
        self.assertEqual(data["message_id"],7)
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
        self.assertEqual([c.args[0] for c in api.call_args_list], ["sendMessage"])
        run(2,"add:7",True)
        run(2,"TEST")
        self.assertEqual(bot.available(db,7),0)
        run(1,bot.PANEL)
        run(1,"manage:7",True)
        run(1,"add:7",True)
        run(1,"WEEK1\nWEEK2")
        self.assertEqual(bot.available(db,1),0)
        self.assertEqual(bot.price(db,7),350)
        run(1,"price:7",True)
        run(1,"3,75")
        run(2,"item:7:1:1:350",True)
        self.assertEqual(bot.available(db,7),2)
        run(2,"pay:7:1:295:1",True)
        self.pay(db, api, 295)
        run(1,"remove:7",True)
        pick = api.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        run(1,pick,True)
        confirm = api.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.assertEqual(bot.available(db,7),1)
        run(2,confirm,True)
        self.assertEqual(bot.available(db,7),1)
        run(1,confirm,True)
        self.assertEqual(bot.available(db,7),0)

        run(1,"remove:7",True)
        run(1,"WEEK1")
        run(2,"order:1",True)
        self.assertIn("7 дней",api.call_args.kwargs["text"])
        self.assertIn("Ключ активации\nWEEK1",api.call_args.kwargs["text"])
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
        menu = view("/oxide")
        self.assertEqual(menu["text"], "🎮 Oxide Survival Island · Выберите товар")
        self.assertEqual(menu["entities"], [{"type":"custom_emoji", "offset":0, "length":2, "custom_emoji_id":bot.NEWS["🎮"]}])
        rows = menu["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["text"] for r in rows[:2]], ["Phantom(Root) · 1 день · 1 шт.", "Phantom(Root) · 7 дней · 0 шт."])
        self.assertTrue(all(r[0]["icon_custom_emoji_id"] == bot.NEWS["💎"] for r in rows[:2]))
        self.assertIn("В наличии · 1", view("qty:1:1")["text"])
        self.assertIn("Обновите", view("item:1:1:1:70")["text"])
        db.execute("UPDATE products SET active=0 WHERE file=?", (bot.VIP,))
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

    def pay(self, db, api, amount):
        data = next(c.kwargs for c in reversed(api.call_args_list) if c.args[0]=="createInvoiceLink")
        self.assertEqual(data["currency"], "XTR")
        self.assertEqual(data["prices"][0]["amount"], amount)
        p = dict(invoice_payload=data["payload"], total_amount=amount, currency="XTR")
        bot.handle(db, {"pre_checkout_query":dict(p,id="q",**{"from":{"id":2}})}, 1)
        self.assertTrue(api.call_args.kwargs["ok"])
        bot.handle(db, {"message":{"chat":{"id":2,"type":"private"},
                    "successful_payment":dict(p,telegram_payment_charge_id="charge")}},1)

    @patch("bot.api")
    def test_stars(self, api):
        db = bot.open_store(":memory:")
        db.execute("INSERT INTO stock(code) VALUES('KEY1')")
        def bill(uid):
            bot.handle(db,{"message":{"chat":{"id":uid,"type":"private"},"text":"pay:1:1:55:0"}},1)
            return api.call_args_list[-2].kwargs["payload"]
        first, second = bill(2), bill(3)
        def checkout(uid, token, amount=55):
            bot.handle(db, {"pre_checkout_query":{"id":str(uid),"from":{"id":uid},
                "invoice_payload":token,"currency":"XTR","total_amount":amount}},1)
            return api.call_args.kwargs["ok"]
        self.assertFalse(checkout(3,first))
        self.assertFalse(checkout(2,first,1))
        self.assertTrue(checkout(2,first))
        self.assertFalse(checkout(3,second))
        payment = {"message":{"chat":{"id":2,"type":"private"},"successful_payment":{
            "invoice_payload":first,"currency":"XTR","total_amount":55,"telegram_payment_charge_id":"abc"}}}
        api.reset_mock()
        bot.handle(db,payment,1)
        bot.handle(db,payment,1)
        self.assertEqual(api.call_count,1)
        self.assertIn("KEY1",api.call_args.kwargs["text"])
        self.assertFalse(bot.owns_vip(db,2))
        self.assertEqual(bot.available(db),0)
        db.close()

    @patch("bot.api")
    def test_preserve_delivery(self,api):
        db = bot.open_store(":memory:")
        for text in ("🔑 Phantom(Root) · 1 день\nTEST", "Повторная выдача в /orders."):
            bot.handle(db,{"callback_query":{"id":"c","from":{"id":2},"data":"/catalog",
                "message":{"chat":{"type":"private","id":2},"message_id":9,"text":text}}},1)
        self.assertNotIn("deleteMessage",[c.args[0] for c in api.call_args_list])
        db.close()

    @patch("bot.api")
    def test_expired_hold(self, api):
        db = bot.open_store(":memory:")
        db.execute("INSERT INTO stock(code) VALUES('EXAMPLE')")
        bot.handle(db,{"message":{"chat":{"id":2,"type":"private"},"text":"pay:1:1:55:0"}},1)
        data = dict(invoice_payload=api.call_args_list[-2].kwargs["payload"],currency="XTR",total_amount=55)
        bot.handle(db,{"pre_checkout_query":{**data,"from":{"id":2},"id":"q"}},1)
        self.assertEqual(bot.available(db),0)
        db.execute("UPDATE invoices SET expires=0")
        bot.expire_holds(db)
        self.assertEqual(bot.available(db),1)
        bot.handle(db,{"message":{"chat":{"id":2,"type":"private"},
            "successful_payment":dict(data,telegram_payment_charge_id="late")}},1)
        api.assert_any_call("refundStarPayment", user_id=2, telegram_payment_charge_id="late")
        db.close()

    @patch.dict("os.environ", VIP_CHAT_ID="")
    @patch("bot.api")
    def test_bind_vip(self, api):
        db = bot.open_store(":memory:")
        def bind(user, group=-42):
            bot.handle(db, {"message":{"chat":{"type":"supergroup","id":group},
                       "from":{"id":user},"text":"/bindvip@FaustShop_agent"}}, 1)
        bind(2)
        api.assert_not_called()
        api.side_effect = [{"status":"creator"},{"id":5},{"status":"member"},None,
                           {"status":"administrator"},{"id":5},
                           {"status":"administrator","can_invite_users":True},None,None]
        bind(1)
        self.assertFalse(bot.vip_chat(db))
        bind(1)
        self.assertEqual(bot.vip_chat(db), "-42")
        bind(1,-55)
        self.assertEqual(bot.vip_chat(db), "-42")
        db.close()

    @patch("bot.api")
    def test_payment_popup(self, api):
        db = bot.open_store(":memory:")
        db.execute("INSERT INTO stock(code) VALUES('EXAMPLE')")
        api.return_value = "https://t.me/$invoice"
        bot.handle(db,{"message":{"chat":{"id":2,"type":"private"},"text":"qty:1:1"}},1)
        self.assertEqual([c.args[0] for c in api.call_args_list], ["createInvoiceLink","sendMessage"])
        self.assertEqual(api.call_args.kwargs["reply_markup"]["inline_keyboard"][1][0]["url"],api.return_value)
        db.close()

    @patch("bot.api")
    def test_inline_quantity(self, api):
        db=bot.open_store(":memory:")
        db.executemany("INSERT INTO stock(code) VALUES(?)", [("a",),("b",),("c",)])
        api.return_value="https://t.me/$invoice"
        msg={"chat":{"id":20,"type":"private"},"message_id":123,"text":"qty:1:1"}
        bot.handle(db,{"message":msg},1)
        msg["reply_markup"]=api.call_args.kwargs["reply_markup"]
        controls=msg["reply_markup"]["inline_keyboard"][0]
        for i,qty in [(2,2),(2,3),(0,2)]:
            api.reset_mock()
            bot.handle(db,{"callback_query":{"id":"c","from":{"id":20},"message":msg,
                          "data":controls[i]["callback_data"]}},1)
            self.assertEqual([c.args[0] for c in api.call_args_list],
                             ["answerCallbackQuery","createInvoiceLink","editMessageText"])
            self.assertEqual(api.call_args.kwargs["message_id"],123)
            self.assertIn(f"Итого · {qty*55} ⭐",api.call_args.kwargs["text"])
            self.assertEqual(api.call_args_list[1].kwargs["prices"][0]["amount"],qty*55)
        db.close()

    @patch.dict("os.environ", SUPPORT="@test")
    @patch("bot.api")
    def test_menu_edits(self,api):
        db=bot.open_store(":memory:")
        for route in ["/catalog","/oxide","/start","/profile","/paysupport","/orders","/admin","manage:7"]:
            api.reset_mock()
            bot.handle(db,{"callback_query":{"id":"cb","from":{"id":1},"data":route,
                "message":{"chat":{"type":"private","id":1},"message_id":77,"text":"Меню"}}},1)
            self.assertEqual([c.args[0] for c in api.call_args_list],["answerCallbackQuery","editMessageText"])
            self.assertEqual(api.call_args.kwargs["message_id"],77)
        db.close()

    @patch("bot.api")
    def test_stock_alerts(self,api):
        db=bot.open_store(":memory:")
        def watch(uid,cmd):
            bot.handle(db,{"message":{"chat":{"id":uid,"type":"private"},"text":cmd}},1)
        watch(2,"watch:7")
        watch(2,"watch:7")
        watch(3,"watch:7")
        watch(3,"unwatch:7")
        api.reset_mock()
        db.execute("INSERT INTO stock(code,days) VALUES('a',1)")
        bot.notify_stock(db)
        api.assert_not_called()
        db.execute("INSERT INTO stock(code,days) VALUES('b',7)")
        bot.notify_stock(db)
        bot.notify_stock(db)
        self.assertEqual(api.call_count,1)
        self.assertEqual(api.call_args.kwargs["chat_id"],2)
        db.close()

    @patch("bot.api")
    def test_stats(self,api):
        db=bot.open_store(":memory:")
        for charge,amount in [("fs:1",110),("web:2",70),("fs:3",999)]:
            db.execute("INSERT INTO invoices(payload,charge,qty,amount) VALUES(?,?,?,?)",
                       (charge,charge,2 if amount==110 else 1,amount))
            db.execute("INSERT INTO sales(charge,refunded) VALUES(?,?)",(charge,amount==999))
        db.execute("UPDATE sale_times SET paid_at=paid_at-172800 WHERE charge='web:2'")
        today=bot.sales_summary(db,"1")[0]
        self.assertIn("110 Stars",today)
        self.assertIn("0.00 USDT",today)
        week=bot.sales_summary(db,"7")[0]
        self.assertIn("0.70 USDT",week)
        self.assertIn("Ключей · 3",week)
        bot.handle(db,{"message":{"chat":{"id":2,"type":"private"},"text":"stats:7"}},1)
        self.assertNotIn("Продажи",api.call_args.kwargs["text"])
        db.close()

    @patch.dict("os.environ", BOT_TOKEN="test")
    @patch("bot.urllib.request.urlopen")
    @patch("bot.api")
    def test_multiline_stock(self,api,download):
        db=bot.open_store(":memory:")
        def run(text,callback=False,**fields):
            m={"chat":{"id":1,"type":"private"},"text":text,**fields}
            update={"callback_query":{"message":m,"from":{"id":1},"data":text,"id":"q"}} if callback else {"message":m}
            bot.handle(db,update,1)
        run("add:1",True)
        run("  FIRST KEY  \r\nSECOND\n\nSECOND\n")
        self.assertIn("Дубли · 1",api.call_args.kwargs["text"])
        run("THIRD")
        self.assertEqual(bot.available(db),3)
        self.assertTrue(db.execute("SELECT 1 FROM stock WHERE code='FIRST KEY'").fetchone())
        run("add:7",True)
        api.return_value={"file_path":"documents/test.txt"}
        download.return_value.__enter__.return_value.read.return_value=b"\xef\xbb\xbfFOUR\nFIVE\nSECOND"
        run("",document={"file_name":"week.txt","file_id":"a"})
        self.assertEqual(bot.available(db,7),2)
        run("manage:7",True)
        run("SIX")
        self.assertEqual(bot.available(db,7),2)
        db.close()

    @patch("bot.api")
    def test_delivery_requires_matching_unrefunded_sale(self, api):
        db = bot.open_store(":memory:")
        self.addCleanup(db.close)
        with db:
            db.execute("INSERT INTO products(file) VALUES(?)", (bot.VIP,))
            db.execute("INSERT INTO sales(charge,buyer,product,refunded) VALUES('refunded',2,1,1),('other',3,1,0)")
        item = bot.product(db,"item:1")
        for charge in ("unknown","refunded","other"):
            bot.deliver(db,2,charge,item)
        api.assert_not_called()

    @patch.dict("os.environ", VIP_CHAT_ID="-123")
    @patch("bot.api")
    def test_receipt(self, api):
        db=bot.open_store(":memory:")
        with db:
            db.execute("INSERT INTO products(file) VALUES(?)",(bot.VIP,))
            db.execute("INSERT INTO sales(charge,buyer,product) VALUES('ok',2,1)")
            db.execute("INSERT INTO invoices(payload,buyer,days,qty,amount,vip,charge) VALUES('fs:x',2,1,1,55,1,'ok')")
            db.execute("INSERT INTO stock(code,request) VALUES('ABC<🔑>123',-1)")
        api.return_value={"invite_link":"https://t.me/+test"}
        bot.deliver(db,2,"ok",bot.product(db,"item:1"))
        data=api.call_args.kwargs
        self.assertIn("Оплачено · 55 ⭐",data["text"])
        self.assertTrue(data["text"].startswith("✔️ Заказ №1 · готов"))
        raw=data["text"].encode("utf-16-le")
        spans=[raw[e["offset"]*2:(e["offset"]+e["length"])*2].decode("utf-16-le") for e in data["entities"]]
        self.assertIn("ABC<🔑>123",spans)
        self.assertIn("VIP-канал",spans)
        self.assertEqual([e["custom_emoji_id"] for e in data["entities"] if e["type"]=="custom_emoji"],
                         [bot.CHECK[1],bot.NEWS["💎"],bot.NEWS["🔒"],bot.NEWS["⭐"]])
        rows=data["reply_markup"]["inline_keyboard"]
        self.assertEqual(rows[0][0]["copy_text"]["text"],"ABC<🔑>123")
        self.assertEqual(rows[-1][0]["icon_custom_emoji_id"],bot.CATALOG[1])
        self.assertIs(bot.menu_sender({"message":data}), bot.send)
        db.close()
