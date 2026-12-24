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

    @patch("bot.api")
    @patch.dict("os.environ", SUPPORT="@support")
    def test_custom_icons(self, api):
        db = bot.open_store(":memory:")
        for cmd, icon in [("/start", bot.CATALOG), ("/paysupport", bot.SUPPORT_ICON)]:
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
