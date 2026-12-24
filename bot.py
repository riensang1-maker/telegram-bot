import json
import os
import sqlite3
import time
import urllib.request
import urllib.error


def api(method, **data):
    url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/{method}"
    request = urllib.request.Request(url, json.dumps(data).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)["result"]


def open_store(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY, title TEXT, price INTEGER, file TEXT, active INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS sales(
        charge TEXT PRIMARY KEY, buyer INTEGER, product INTEGER,
        delivered INTEGER DEFAULT 0, refunded INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS cursor_state(id INTEGER PRIMARY KEY, offset INTEGER);
    """)
    return db


CATALOG = ("🖥", "5282843764451195532")
SUPPORT_ICON = ("☺️", "5440739140347907722")


def send(chat, text, buttons=None, *, icon=None):
    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    if icon:
        emoji, custom_id = icon
        text = f"{emoji} {text}"
        entity = {"type": "custom_emoji", "offset": 0,
                  "length": len(emoji.encode("utf-16-le")) // 2,
                  "custom_emoji_id": custom_id}
        try:
            return api("sendMessage", chat_id=chat, text=text, entities=[entity], **extra)
        except urllib.error.HTTPError as error:
            if error.code != 400:
                raise
    return api("sendMessage", chat_id=chat, text=text, **extra)


def button(label, action):
    return [{"text": label, "callback_data": action}]


def product(db, payload):
    return db.execute("SELECT * FROM products WHERE 'item:' || id=?", (payload,)).fetchone()


def valid(item, payment):
    return bool(item and payment["currency"] == "XTR" and payment["total_amount"] == item["price"])


VIP = "vip:phantom"
REFERENCE = "≈ $0.61 / 282 ₸"


def owns_vip(db, uid):
    return db.execute("""SELECT 1 FROM sales JOIN products ON product=id
                         WHERE buyer=? AND file=? AND refunded=0""", (uid, VIP)).fetchone() is not None


def deliver(db, buyer, charge, item):
    if item["file"] == VIP:
        invite = api("createChatInviteLink", chat_id=int(os.environ["VIP_CHAT_ID"]),
                     creates_join_request=True, expire_date=int(time.time()) + 3600)
        send(buyer, "Phantom(root) · Подайте заявку с аккаунта покупателя. Ссылка действует час. Новая ссылка доступна в /orders.",
             [[{"text": "Вступить в VIP-группу", "url": invite["invite_link"]}]])
    else:
        api("sendDocument", chat_id=buyer, document=item["file"], caption=item["title"])
    with db:
        db.execute("UPDATE sales SET delivered=1 WHERE charge=?", (charge,))


def handle(db, update, admin):
    request = update.get("chat_join_request")
    if request:
        group = request["chat"]["id"]
        user = request["from"]["id"]
        if str(group) == os.getenv("VIP_CHAT_ID") and owns_vip(db, user):
            api("approveChatJoinRequest", chat_id=group, user_id=user)
        return
    q = update.get("pre_checkout_query")
    if q:
        item = product(db, q["invoice_payload"])
        ok = valid(item, q) and bool(item["active"])
        if ok and item["file"] == VIP:
            ok = bool(os.getenv("VIP_CHAT_ID")) and not owns_vip(db, q["from"]["id"])
        api("answerPreCheckoutQuery", pre_checkout_query_id=q["id"], ok=ok,
            **({} if ok else {"error_message": "Товар недоступен. Обновите каталог."}))
        return
    cb = update.get("callback_query", {})
    m = update.get("message") or cb.get("message", {})
    if m.get("chat", {}).get("type") != "private":
        return
    uid = m["chat"]["id"]
    p = m.get("successful_payment")
    if p:
        item = product(db, p["invoice_payload"])
        charge = p["telegram_payment_charge_id"]
        if not valid(item, p):
            return send(admin, f"Проверьте платёж {charge} от {uid}")
        with db:
            db.execute("INSERT OR IGNORE INTO sales(charge,buyer,product) VALUES(?,?,?)",
                       (charge, uid, item["id"]))
        sale = db.execute("SELECT * FROM sales WHERE charge=?", (charge,)).fetchone()
        if sale["buyer"] == uid and not sale["delivered"] and not sale["refunded"]:
            deliver(db, uid, charge, item)
        return
    if "refunded_payment" in m:
        with db:
            db.execute("UPDATE sales SET refunded=1 WHERE charge=?",
                       (m["refunded_payment"]["telegram_payment_charge_id"],))
        return
    cmd = m.get("text", "")
    if cb:
        api("answerCallbackQuery", callback_query_id=cb["id"])
        cmd = cb["data"]
    if cmd == "/id":
        return send(uid, str(uid))
    if cmd == "/paysupport":
        return send(uid, "По вопросам оплаты и возврата пишите " + os.environ["SUPPORT"], icon=SUPPORT_ICON)
    if uid == admin and cmd.startswith("/vip "):
        price = cmd[5:].strip()
        group = os.getenv("VIP_CHAT_ID", "")
        if not (group.startswith("-") and group[1:].isdigit() and price.isdecimal()
                and len(price) <= 5 and 1 <= int(price) <= 10000):
            return send(uid, "Задайте VIP_CHAT_ID и отправьте /vip с ценой в Stars.")
        member = api("getChatMember", chat_id=int(group), user_id=api("getMe")["id"])
        if not member.get("can_invite_users"):
            return send(uid, "Дайте боту право приглашать участников в VIP-группу.")
        with db:
            db.execute("UPDATE products SET active=0 WHERE file=?", (VIP,))
            pid = db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)",
                             ("Phantom(root)", int(price), VIP)).lastrowid
        return send(uid, f"Phantom(root) опубликован. Снять с продажи /hide {pid}")
    if uid == admin and "document" in m:
        price, _, title = m.get("caption", "").partition(" ")
        if not (price.isascii() and price.isdigit() and len(price)<=5 and
                1 <= int(price) <= 10000 and 1 <= len(title.strip()) <= 32):
            return send(uid, "Подпишите документ в формате «50 Название» (до 32 символов).")
        with db:
            pid = db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)",
                             (title.strip(), int(price), m["document"]["file_id"])).lastrowid
        return send(uid, f"Опубликовано №{pid}. Снять с продажи /hide {pid}")
    if uid == admin and cmd.startswith("/hide "):
        with db:
            db.execute("UPDATE products SET active=0 WHERE id=?", (cmd[6:],))
        return send(uid, "Каталог обновлён. /start")
    if cmd.startswith("item:"):
        item = product(db, cmd)
        if not item or not item["active"]:
            return send(uid, "Товар снят с продажи. /start")
        description = "После оплаты бот пришлёт файл в этот чат. Поддержка /paysupport"
        if item["file"] == VIP:
            if owns_vip(db, uid):
                return send(uid, "Доступ уже куплен. Получить ссылку /orders")
            description = f"VIP-группа · Разовый платёж. Ориентир {REFERENCE}. Оплата в Stars. После оплаты подайте заявку по ссылке. /paysupport"
        return api("sendInvoice", chat_id=uid, title=item["title"],
                   description=description,
                   payload=cmd, provider_token="", currency="XTR", start_parameter="shop",
                   prices=[{"label": item["title"], "amount": item["price"]}])
    if cmd.startswith("get:"):
        sale = db.execute("SELECT * FROM sales WHERE buyer=? AND product=? AND refunded=0",
                          (uid, cmd[4:])).fetchone()
        if sale:
            return deliver(db, uid, sale["charge"], product(db, "item:"+cmd[4:]))
        return send(uid, "Покупка не найдена. /paysupport")
    if cmd == "/orders":
        rows = db.execute("""SELECT DISTINCT id,title FROM products JOIN sales ON product=id
                             WHERE buyer=? AND refunded=0""", (uid,))
        buttons = [button(r["title"], f"get:{r['id']}") for r in rows]
        return send(uid, "Получить покупку" if buttons else "Покупок пока нет.", buttons+[button("Каталог","/start")])
    buttons = [button(f"{r['title']} · {r['price']} ⭐", f"item:{r['id']}")
               for r in db.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC")]
    intro = "Выберите товар" if buttons else "Витрина пока пуста"
    if db.execute("SELECT 1 FROM products WHERE active=1 AND file=?", (VIP,)).fetchone():
        intro += f"\nPhantom(root) · VIP-группа · {REFERENCE}\nОплата в Stars по цене на кнопке."
    if uid == admin:
        intro += "\nДля публикации отправьте файл с подписью «50 Название»."
    send(uid, intro, buttons+[button("Мои покупки","/orders"),button("Поддержка","/paysupport")], icon=CATALOG)


if __name__ == "__main__":
    admin = int(os.environ["ADMIN_ID"])
    if not os.getenv("BOT_TOKEN") or not os.getenv("SUPPORT"):
        raise SystemExit("Задайте BOT_TOKEN и SUPPORT")
    db = open_store("shop.db")
    offset = (db.execute("SELECT offset FROM cursor_state").fetchone() or [0])[0]
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=25,
                          allowed_updates=["message","callback_query","pre_checkout_query","chat_join_request"])
            for update in updates:
                try:
                    handle(db, update, admin)
                except urllib.error.HTTPError as e:
                    if e.code not in (400,403):
                        raise
                    print("Ошибка Telegram", e.code, update["update_id"], flush=True)
                offset = update["update_id"] + 1
                with db:
                    db.execute("INSERT OR REPLACE INTO cursor_state VALUES(1,?)", (offset,))
        except (OSError, ValueError) as e:
            print(type(e).__name__, getattr(e,"code",""), flush=True)
            time.sleep(3)
