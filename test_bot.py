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
        msg(1, **doc)
        p = dict(invoice_payload="item:1", currency="XTR", total_amount=50)
        for price in (10,50):
            bot.handle(db, {"pre_checkout_query":dict(p,id="q",total_amount=price)}, 1)
            self.assertEqual(api.call_args.kwargs["ok"],price==50)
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
