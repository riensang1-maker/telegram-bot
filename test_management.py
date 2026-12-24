import unittest
from unittest.mock import Mock, patch
import bot
import management as mg
import web


class Management(unittest.TestCase):
    def setUp(self):
        self.db=bot.open_store(':memory:')
        self.addCleanup(self.db.close)

    def run_admin(self, command, callback=True):
        with patch.object(bot,'api') as api:
            message={'chat':{'id':1,'type':'private'},'text':command}
            event={'message':message}
            if callback:
                event={'callback_query':{'message':message,'data':command,'id':'a'}}
            bot.handle(self.db,event,1)
            return api.call_args.kwargs['text']

    def test_catalog(self):
        for key,value in [('m:category:0','Demo'),('m:new:2','Key | 30 дней | 4.99'),('add:8','key1\nkey2')]:
            self.run_admin(key)
            self.run_admin(value,False)
        self.assertEqual(bot.price(self.db,8),499)
        self.assertEqual(bot.available(self.db,8),2)
        self.assertTrue(mg.active(self.db,8))
        self.run_admin('m:toggle:2')
        self.assertFalse(mg.active(self.db,8))
        self.assertEqual(mg.title(self.db,8),'Key · 30 дней')

    def test_block(self):
        web.init(self.db)
        self.run_admin('m:ban:0')
        self.run_admin('12',False)
        self.assertTrue(mg.blocked(self.db,12))
        with self.assertRaises(ValueError):
            web.reserve(self.db,12,'CryptoBot',1,70)
        self.run_admin('m:unban:12')
        self.assertFalse(mg.blocked(self.db,12))

    def test_notice(self):
        self.db.execute("INSERT INTO sales VALUES('x',23,1,1,0)")
        send=Mock()
        for _ in range(2):
            mg.notify(self.db,1,send,bot.button,bot.CHECK)
        send.assert_called_once()
        self.assertIn('ID 23',self.run_admin('m:orders:0'))

    def test_photo(self):
        with patch.object(bot.urllib.request,'urlopen') as call, patch.dict(bot.os.environ,BOT_TOKEN='test'):
            call.return_value.__enter__.return_value.read.return_value=b'{"result":true}'
            bot.send(1,'Добро пожаловать в FaustShop!',icon=bot.CHECK)
            req=call.call_args.args[0]
            self.assertTrue(req.full_url.endswith('/sendPhoto'))
            self.assertIn(b'caption_entities',req.data)
        with patch.object(bot,'api') as api:
            bot.menu_sender({'message':{'photo':[{}],'message_id':3}})(1,'menu')
            self.assertEqual(api.call_args.args[0],'editMessageCaption')
