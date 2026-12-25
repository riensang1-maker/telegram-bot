"""Independent HTTPS storefront. Run one worker beside bot.py."""
import json
import os
import secrets
import threading
import time
import urllib.request
from contextlib import closing
from decimal import Decimal
from urllib.parse import urlsplit, urlencode

from flask import Flask, abort, redirect, render_template_string, request, session
import bot

app = Flask(__name__)
app.config.update(SECRET_KEY=secrets.token_hex(32), SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=4096)
DB = "shop.db"
PROVIDERS = {"CryptoBot": ("https://pay.crypt.bot/api/", "Crypto-Pay-API-Token", "CRYPTO_PAY_TOKEN"),
             "xRocket": ("https://pay.api.xrocket.exchange/api/v1/", "Authorization", "XROCKET_TOKEN")}


def call(provider, path, body=None, method=None):
    host, header, env = PROVIDERS[provider]
    credential = ("Bearer " if provider == "xRocket" else "") + os.environ[env]
    req = urllib.request.Request(host+path, None if body is None else json.dumps(body).encode(),
                                 {"User-Agent":"FaustShop-Checkout/1.0", "Accept":"application/json", header:credential, "Content-Type":"application/json"})
    if method:
        req.method = method
    with urllib.request.urlopen(req, timeout=8) as res:
        if method == "DELETE":
            return res.status in (200,204)
        obj = json.load(res)
    if provider == "CryptoBot" and obj.get("ok"):
        return obj["result"]
    if provider == "xRocket":
        return obj
    raise ValueError("Provider error")


def create(provider, token, cents):
    common = dict(description="FaustShop · Ключи", payload=token)
    if provider == "CryptoBot":
        data = call(provider,"createInvoice",dict(common,asset="USDT",amount=f"{cents/100:.2f}",expires_in=900))
        ident, url = data["invoice_id"], data["bot_invoice_url"]
    else:
        data = call(provider,"invoices",dict(description=common["description"], clientInvoiceId=token,
                    priceCurrency="USDT", priceAmount=f"{cents/100:.2f}", payCurrencies=["USDT"],
                    numPayments=1, expiresIn=900000))
        ident, url = data["id"], data["links"]["telegramBotLink"]
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in ("t.me","pay.xrocket.tg","pay.crypt.bot"):
        raise ValueError("Unexpected payment link")
    return str(ident),url


def status(row):
    provider, ident = row["provider"], row["external"]
    if provider == "CryptoBot":
        data = call(provider,"getInvoices",{"invoice_ids":ident})["items"][0]
        ref, currency = data["invoice_id"], data["asset"]
    else:
        data = call(provider,"invoice?"+urlencode({"invoiceId":ident}))
        ref, currency = data["id"],data["priceCurrency"]
        data = dict(data, payload=data.get("clientInvoiceId"), amount=data["priceAmount"])
    if (str(ref)!=ident or currency!="USDT" or data.get("payload")!=row["payload"]
            or Decimal(str(data["amount"]))*100 != row["amount"]):
        raise ValueError("Invoice mismatch")
    return data["status"]


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS web_orders(
        id INTEGER PRIMARY KEY, provider TEXT, external TEXT, link TEXT, state TEXT,
        UNIQUE(provider, external))""")


def reserve(db, buyer, provider, days, cents, qty=1):
    if not 1 <= qty <= 10 or provider not in PROVIDERS:
        raise ValueError('Invalid order')
    token = "web:" + secrets.token_hex(16)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if (bot.mg.blocked(db,buyer) or not bot.mg.active(db,days) or bot.price(db,days)!=cents or bot.available(db,days)<qty
            or not db.execute("SELECT 1 FROM products WHERE file=? AND active=1",(bot.VIP,)).fetchone()
            or db.execute("""SELECT 1 FROM web_orders JOIN invoices USING(id)
                             WHERE buyer=? AND state='pending'""",(buyer,)).fetchone()):
            raise ValueError("Unavailable")
        oid = db.execute("""INSERT INTO invoices(payload,buyer,days,qty,amount,vip,expires,checkout)
            VALUES(?,?,?,?,?,?,?,?)""",(token,buyer,days,qty,cents*qty,bool(bot.vip_chat(db)),32503680000,token)).lastrowid
        db.execute("UPDATE stock SET request=? WHERE rowid IN (SELECT rowid FROM stock WHERE days=? AND request IS NULL LIMIT ?)",(-oid,days,qty))
    try:
        ident,url = create(provider,token,cents*qty)
    except Exception:
        with db:
            db.execute("UPDATE stock SET request=NULL WHERE request=?",(-oid,))
            db.execute("DELETE FROM invoices WHERE id=?",(oid,))
        raise
    with db:
        db.execute("INSERT INTO web_orders VALUES(?,?,?,?,'pending')",(oid,provider,ident,url))
    return url


def cancel_pending(db, row):
    # A payment can arrive during cancellation. Never release on an ambiguous response.
    current = status(row)
    if current != "active":
        if current in ("expired","cancelled"):
            settle(db,row)
        return False
    if row["provider"] == "CryptoBot":
        done = call("CryptoBot","deleteInvoice",{"invoice_id":int(row["external"])})
    else:
        path = "invoice?" + urlencode({"invoiceId":row["external"]})
        done = call("xRocket",path,method="DELETE")
    if done is not True:
        return False
    with db:
        updated = db.execute("""UPDATE web_orders SET state='cancelled'
                                WHERE id=? AND state='pending'""",(row["id"],))
        if not updated.rowcount:
            return False
        db.execute("UPDATE stock SET request=NULL WHERE request=?",(-row["id"],))
    return True


def settle(db,row):
    oid = row["id"]
    state = status(row)
    if state not in ("paid","expired","cancelled"):
        return
    with db:
        if not db.execute("UPDATE web_orders SET state=? WHERE id=? AND state='pending'",(state,oid)).rowcount:
            return
        if state in ("expired","cancelled"):
            db.execute("UPDATE stock SET request=NULL WHERE request=?",(-oid,))
            return
        if not bot.reserved_for_invoice(db, row):
            raise ValueError("Paid invoice is missing its reserved keys")
        charge = "web:"+row["provider"]+":"+row["external"]
        pid = db.execute("SELECT id FROM products WHERE file=? ORDER BY id DESC LIMIT 1",(bot.VIP,)).fetchone()[0]
        db.execute("UPDATE invoices SET charge=? WHERE id=?",(charge,oid))
        db.execute("INSERT INTO sales(charge,buyer,product) VALUES(?,?,?)",(charge,row["buyer"],pid))
    bot.deliver(db,row["buyer"],charge,bot.product(db,f"item:{pid}"))


def poll():
    with closing(bot.open_store(DB)) as db:
        while True:
            for row in db.execute("SELECT * FROM web_orders JOIN invoices USING(id) WHERE state='pending'").fetchall():
                try:
                    settle(db,row)
                except Exception as error:
                    print("Check order",row["id"],type(error).__name__,flush=True)
            time.sleep(10)


PAGE = """<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>FaustShop · Ключи</title>
<style>body{background:#101523;color:#eef3ff;font:17px/1.5 system-ui;margin:8vh auto;max-width:480px;padding:20px}h1{letter-spacing:-2px}article{background:#202940;border-radius:18px;padding:20px;margin:16px 0}button,input,a{font:inherit;border:0;border-radius:10px;padding:10px;margin:5px;color:white;background:#3758bd}input{background:#111827;width:85%}small{color:#acbddb}</style>
<h1>FaustShop</h1><h2>Каталог</h2>
{% if not buyer %}<article>Введите одноразовый код из команды /login в @FaustShop_agent.
<form method=post><input name=code required autocomplete=off><button>Войти</button></form></article>
{% elif pending %}<article>Счёт на {{pending.amount/100}} USDT · {{pending.provider}}<p><a href="{{pending.link}}" target=_blank rel=noreferrer>Оплатить</a> <a href="/">Обновить</a></p>После оплаты проверьте /orders в боте.</article>
{% else %}<small>Telegram ID {{buyer}} · {{detail}} · Автовыдача в /orders</small>
{% for days,label,amount,n,reserved in rates %}<article><b>{{label}} · {{'%.2f'|format(amount/100)}} USDT</b><p>Остаток · {{n + reserved}}{% if reserved %} · в резерве {{reserved}}{% endif %}</p>
{% if n %}<form method=post><input type=hidden name=csrf value="{{csrf}}"><input type=hidden name=days value="{{days}}"><input type=hidden name=amount value="{{amount}}">
{% for name in providers %}<button name=provider value="{{name}}">{{name}}</button>{% endfor %}</form>{% endif %}</article>{% endfor %}{% endif %}
{% if buyer %}<form method=post><input type=hidden name=csrf value="{{csrf}}"><button name=logout>Выйти</button></form>{% endif %}</html>"""


@app.route("/", methods=["GET","POST"])
def home():
    with closing(bot.open_store(DB)) as db:
        buyer = session.get("buyer")
        if request.method=="POST":
            if request.headers.get("Origin")!=os.environ["SHOP_ORIGIN"]:
                abort(403)
            if not buyer:
                with db:
                    row = db.execute("DELETE FROM web_login WHERE code=? AND expires>? RETURNING buyer",
                                     (request.form.get("code","").strip(),time.time())).fetchone()
                if not row:
                    abort(403)
                session.update(buyer=row[0],csrf=secrets.token_hex(16))
            elif request.form.get("csrf")!=session["csrf"]:
                abort(403)
            elif "logout" in request.form:
                session.clear()
            else:
                provider=request.form.get("provider")
                if provider not in PROVIDERS or not bot.mg.active(db,request.form.get("days")):
                    abort(400)
                try:
                    reserve(db,buyer,provider,int(request.form["days"]),int(request.form["amount"]))
                except Exception:
                    return "Счёт недоступен. Обновите страницу и проверьте остаток.",409
            return redirect("/",303)
        pending=db.execute("SELECT * FROM web_orders JOIN invoices USING(id) WHERE buyer=? AND state='pending'",(buyer,)).fetchone()
        active=db.execute("SELECT 1 FROM products WHERE active=1 AND file=?",(bot.VIP,)).fetchone()
        rates=[(d,label,bot.price(db,d),bot.available(db,d) if active else 0,bot.held(db,d) if active else 0) for d,label in db.execute("SELECT id,title||' · '||name||' · '||term FROM catalog")]
        return render_template_string(PAGE,buyer=buyer,pending=pending,rates=rates,providers=PROVIDERS,
             csrf=session.get("csrf"),detail="Ключ и VIP" if bot.vip_chat(db) else "Только ключ"),200,{"Cache-Control":"no-store","X-Frame-Options":"DENY"}


if __name__=="__main__":
    from waitress import serve
    if not all(os.getenv(k) for k in ("BOT_TOKEN","SHOP_ORIGIN","CRYPTO_PAY_TOKEN","XROCKET_TOKEN")):
        raise SystemExit("Configure hosting secrets and SHOP_ORIGIN")
    with closing(bot.open_store(DB)) as db:
        init(db)
    threading.Thread(target=poll,daemon=True).start()
    serve(app,host="127.0.0.1",port=8181)
