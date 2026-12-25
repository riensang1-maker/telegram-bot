import os
import tempfile
import time
import unittest
from unittest.mock import patch
import web
import bot

class Checkout(unittest.TestCase):
    @patch("bot.deliver")
    @patch("web.call")
    def test_orders(self, call, deliver):
        for name in web.PROVIDERS:
            db=bot.open_store(":memory:")
            web.init(db)
            with db:
                db.execute("INSERT INTO products(title,file) VALUES('Phantom',?)",(bot.VIP,))
                db.execute("INSERT INTO stock(code) VALUES('TEST')")
            call.return_value={"id":7,"invoice_id":7,"bot_invoice_url":"https://t.me/example","links":{"telegramBotLink":"https://t.me/example"}}
            web.reserve(db,42,name,1,70)
            self.assertEqual(bot.available(db),0)
            row=db.execute("SELECT * FROM web_orders JOIN invoices USING(id)").fetchone()
            data=dict(priceCurrency="USDT",priceAmount="0.69",clientInvoiceId=row["payload"],id=7,invoice_id=7,payload=row["payload"],amount="0.69",status="paid",currency="USDT",asset="USDT")
            call.return_value={"items":[data]} if name=="CryptoBot" else data
            with self.assertRaises(ValueError):
                web.settle(db,row)
            data["priceAmount"]=data["amount"]="0.70"
            web.settle(db,row)
            web.settle(db,row)
            deliver.assert_called_once()
            self.assertEqual(db.execute("SELECT buyer FROM sales").fetchone()[0],42)
            deliver.reset_mock()
            db.close()

    @patch("bot.deliver")
    @patch("web.status",return_value="paid")
    @patch("web.create",return_value=("7","https://t.me/example"))
    def test_paid_crypto_with_wrong_reserved_variant(self, create, status, deliver):
        with tempfile.TemporaryDirectory() as temp:
            db = bot.open_store(temp+"/test.db")
            self.addCleanup(db.close)
            web.init(db)
            with db:
                db.execute("INSERT INTO products(file) VALUES(?)", (bot.VIP,))
                db.execute("INSERT INTO stock(code) VALUES('TEST')")
            web.reserve(db,42,"CryptoBot",1,70)
            row = db.execute("SELECT * FROM web_orders JOIN invoices USING(id)").fetchone()
            with db:
                db.execute("UPDATE stock SET days=7")
            with self.assertRaises(ValueError):
                web.settle(db,row)
            deliver.assert_not_called()
            self.assertEqual(db.execute("SELECT state FROM web_orders").fetchone()[0], "pending")
            self.assertFalse(db.execute("SELECT 1 FROM sales").fetchone())

    @patch.dict(os.environ,SHOP_ORIGIN="https://example.org")
    def test_login(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(web,"DB",temp+"/test.db"):
            db=bot.open_store(web.DB)
            web.init(db)
            with db:
                db.execute("INSERT INTO web_login VALUES('test',42,?)",(time.time()+100,))
            client=web.app.test_client()
            r=client.post("/",base_url="https://example.org",headers={"Origin":"https://example.org"},data={"code":"test"})
            self.assertEqual(r.status_code,303)
            self.assertIn(b'Telegram ID 42',client.get("/",base_url="https://example.org").data)
            self.assertIsNone(db.execute("SELECT * FROM web_login").fetchone())
            db.close()

    @patch("web.call")
    def test_expiry(self,call):
        db=bot.open_store(":memory:")
        web.init(db)
        with db:
            db.execute("INSERT INTO products(title,file) VALUES('Phantom',?)",(bot.VIP,))
            db.execute("INSERT INTO stock(code) VALUES('TEST')")
        call.return_value={"id":3,"links":{"telegramBotLink":"https://t.me/example"}}
        web.reserve(db,42,"xRocket",1,70)
        row=db.execute("SELECT * FROM web_orders JOIN invoices USING(id)").fetchone()
        call.return_value=dict(id=3,priceCurrency="USDT",clientInvoiceId=row["payload"],priceAmount="0.70",status="expired")
        web.settle(db,row)
        self.assertEqual(bot.available(db),1)
        db.close()

    @patch("web.call")
    def test_current_xrocket(self,call):
        call.return_value={"id":"inv-A","links":{"telegramBotLink":"https://t.me/xRocket?start=inv_A"}}
        ident,_ = web.create("xRocket","web:abc",70)
        self.assertEqual(ident,"inv-A")
        _,endpoint,body = call.call_args.args
        self.assertEqual(endpoint,"invoices")
        self.assertEqual(body["expiresIn"],900000)
        self.assertEqual(body["priceAmount"],"0.70")
        self.assertEqual(body["clientInvoiceId"],"web:abc")

    @patch.dict(os.environ,CRYPTO_PAY_TOKEN="test",XROCKET_TOKEN="test",VIP_CHAT_ID="-42")
    @patch("web.create")
    @patch("bot.api")
    def test_telegram_crypto(self, api, create):
        for provider in web.PROVIDERS:
            db=bot.open_store(":memory:")
            db.executemany("INSERT INTO stock(code) VALUES(?)",[("A",),("B",)])
            api.return_value="https://t.me/$stars"
            def msg(cmd):
                bot.handle(db,{"message":{"chat":{"id":42,"type":"private"},"text":cmd}},1)
                return api.call_args.kwargs
            rows=msg("qty:1:2")["reply_markup"]["inline_keyboard"]
            self.assertEqual([r[0]["text"] for r in rows[1:4]],["Telegram Stars","CryptoBot","xRocket"])
            self.assertEqual(rows[1][0]["icon_custom_emoji_id"], bot.NEWS["⭐"])
            self.assertIn("url", rows[1][0])
            self.assertFalse(create.called)
            cmd=next(r[0]["callback_data"] for r in rows if r[0]["text"].startswith(provider))
            create.side_effect=ValueError("failed")
            msg(cmd)
            self.assertEqual(bot.available(db),2)
            create.reset_mock()
            create.side_effect=None
            create.return_value=("abc","https://t.me/example")
            window=msg(cmd)
            self.assertIn("К оплате · 1.40 USDT",window["text"])
            self.assertEqual(window["reply_markup"]["inline_keyboard"][0][0]["url"],"https://t.me/example")
            msg(cmd)
            self.assertEqual(create.call_count,1)
            self.assertEqual(create.call_args.args[2],140)
            self.assertEqual(bot.available(db),0)
            row=db.execute("SELECT * FROM web_orders JOIN invoices USING(id)").fetchone()
            with patch("web.status",return_value="paid"),patch("bot.deliver") as delivery:
                web.settle(db,row)
                web.settle(db,row)
                delivery.assert_called_once()
            create.reset_mock()
            self.assertTrue(bot.owns_vip(db,42))
            db.close()

    @patch.dict(os.environ,CRYPTO_PAY_TOKEN="test")
    @patch("bot.api")
    @patch("web.create",return_value=("abc","https://t.me/example"))
    def test_all_reserved(self, create, api):
        db=bot.open_store(":memory:")
        web.init(db)
        with db:
            db.execute("INSERT INTO products(title,file) VALUES('Phantom',?)",(bot.VIP,))
            db.execute("INSERT INTO stock(code) VALUES('TEST')")
        web.reserve(db,42,"CryptoBot",1,70)
        for user in (42,43):
            bot.handle(db,{"message":{"chat":{"id":user,"type":"private"},"text":"qty:1:1"}},1)
            self.assertIn("Остаток · 1 шт.",api.call_args.kwargs["text"])
            self.assertEqual(bot.stock_label(db,1),"1 шт.")
            self.assertEqual("crypto:pending" in str(api.call_args.kwargs["reply_markup"]),user==42)
        row=db.execute("SELECT * FROM web_orders JOIN invoices USING(id)").fetchone()
        with patch("web.status",return_value="expired"):
            web.settle(db,row)
        self.assertEqual(bot.stock_label(db,1),"1 шт.")
        db.close()

    @patch.dict(os.environ,CRYPTO_PAY_TOKEN="test",XROCKET_TOKEN="test")
    @patch("web.create",return_value=("123","https://t.me/test"))
    @patch("bot.api")
    @patch("web.call")
    @patch("web.status")
    def test_cancel(self,status,call,api,create):
        for provider in web.PROVIDERS:
            db=bot.open_store(":memory:")
            web.init(db)
            with db:
                db.execute("INSERT INTO products(title,file) VALUES('Phantom',?)",(bot.VIP,))
                db.execute("INSERT INTO stock(code) VALUES('TEST')")
            web.reserve(db,42,provider,1,70)
            def run(uid,cmd):
                bot.handle(db,{"callback_query":{"id":"a","from":{"id":uid},"data":cmd,
                       "message":{"chat":{"id":uid,"type":"private"},"message_id":7}}},1)
                return api.call_args.kwargs["text"]
            call.reset_mock()
            run(43,"confirm_cancel:1")
            run(42,"cancel:1")
            status.return_value="paid"
            run(42,"confirm_cancel:1")
            status.return_value="partially_paid"
            run(42,"confirm_cancel:1")
            call.assert_not_called()
            status.return_value="active"
            call.side_effect=TimeoutError()
            run(42,"confirm_cancel:1")
            self.assertEqual(bot.available(db),0)
            call.side_effect=None
            call.return_value=True
            self.assertIn("закрыт",run(42,"confirm_cancel:1"))
            self.assertEqual(bot.available(db),1)
            self.assertEqual(db.execute("select state from web_orders").fetchone()[0],"cancelled")
            self.assertIn("не найден",run(42,"confirm_cancel:1"))
            self.assertEqual(call.call_count,2)
            db.close()
