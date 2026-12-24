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
