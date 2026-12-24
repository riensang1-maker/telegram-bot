from pathlib import Path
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
    CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY AUTOINCREMENT, buyer INTEGER UNIQUE, product INTEGER);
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


def button(label, action, style="primary"):
    return [{"text": label, "callback_data": action, "style": style}]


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
        api("answerPreCheckoutQuery", pre_checkout_query_id=q["id"], ok=False,
            error_message="Приём платежей отключён.")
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
    back = button("← Главное меню", "/start")
    if cmd == "/paysupport":
        return send(uid, "Помощь\n\nВыберите Phantom(root) в каталоге и оставьте заявку. После одобрения откройте ссылку с этого аккаунта.\n\nПоддержка " + os.environ["SUPPORT"], [back], icon=SUPPORT_ICON)
    if cmd == "/profile":
        name = (cb or m).get("from", {}).get("first_name", "Гость")
        status = "активен" if owns_vip(db, uid) else "нет доступа"
        if db.execute("SELECT 1 FROM requests WHERE buyer=?", (uid,)).fetchone():
            status = "заявка на рассмотрении"
        return send(uid, f"FaustShop · Профиль\n\nИмя · {name}\nTelegram ID · {uid}\nVIP · {status}",
                    [button("🎁 Мои покупки", "/orders"), back], icon=SUPPORT_ICON)
    if uid == admin and cmd == "/vip":
        group = os.getenv("VIP_CHAT_ID", "")
        if not (group.startswith("-") and group[1:].isdigit()):
            return send(uid, "Задайте VIP_CHAT_ID.")
        member = api("getChatMember", chat_id=int(group), user_id=api("getMe")["id"])
        if not member.get("can_invite_users"):
            return send(uid, "Дайте боту право приглашать участников.")
        with db:
            db.execute("UPDATE products SET active=0 WHERE file=?", (VIP,))
            pid = db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)",
                             ("Phantom(root)", 0, VIP)).lastrowid
        return send(uid, f"Phantom(root) опубликован. Скрыть /hide {pid}")
    if uid == admin and cmd.startswith("/hide "):
        with db:
            db.execute("UPDATE products SET active=0 WHERE id=?", (cmd[6:],))
        return send(uid, "Каталог обновлён.", [back])
    if uid == admin and cmd.startswith(("allow:", "deny:")):
        action, rid = cmd.split(":", 1)
        row = db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if not row:
            return send(uid, "Заявка уже обработана.")
        buyer = row["buyer"]
        charge = f"manual:{row['id']}"
        with db:
            db.execute("DELETE FROM requests WHERE id=?", (rid,))
            if action == "allow":
                db.execute("INSERT INTO sales(charge,buyer,product) VALUES(?,?,?)",
                           (charge, buyer, row["product"]))
        if action == "allow":
            deliver(db, buyer, charge, product(db, f"item:{row['product']}"))
        else:
            send(buyer, "Заявка на VIP-доступ отклонена.", [back])
        return send(uid, "Заявка обработана.")
    if cmd.startswith("item:") or cmd == "/access":
        if owns_vip(db, uid):
            return send(uid, "VIP-доступ активен.", [button("🔑 Получить ссылку", "/orders", "success"), back])
        item = db.execute("SELECT * FROM products WHERE file=? AND active=1", (VIP,)).fetchone()
        if not item:
            return send(uid, "Приём заявок пока закрыт.", [back])
        if cmd == "/access":
            return send(uid, f"Phantom(root) · VIP-группа\n{REFERENCE}\n\nЗаявку проверяет администратор. Бот не принимает оплату.",
                        [button("Оставить заявку", f"item:{item['id']}", "success"), back])
        if cmd != f"item:{item['id']}":
            return send(uid, "Обновите каталог.", [back])
        if db.execute("SELECT 1 FROM requests WHERE buyer=?", (uid,)).fetchone():
            return send(uid, "Заявка уже на рассмотрении.", [back])
        with db:
            rid = db.execute("INSERT INTO requests(buyer,product) VALUES(?,?)", (uid,item["id"])).lastrowid
            send(admin, f"Phantom(root) · заявка №{rid}\nTelegram ID · {uid}",
                 [button("Выдать доступ", f"allow:{rid}", "success"), button("Отклонить", f"deny:{rid}", "danger")])
        return send(uid, "Заявка отправлена. Решение придёт в этот чат.", [back])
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
        return send(uid, "Получить покупку" if buttons else "Покупок пока нет.", buttons+[button("Каталог","/catalog")])
    if cmd == "/catalog":
        active = db.execute("SELECT 1 FROM products WHERE active=1 AND file=?", (VIP,)).fetchone()
        rows = [button(f"Phantom(root) · {REFERENCE}", "/access", "success")] if active else []
        return send(uid, "FaustShop · Каталог" if active else "FaustShop · Каталог пока пуст.", rows + [back], icon=CATALOG)
    rows = [button("🔑 Получить VIP-доступ", "/access", "success"),
            button("🖥 Каталог", "/catalog"),
            button("☺️ Профиль", "/profile", "success"), button("💬 Помощь", "/paysupport")]
    channel = os.getenv("CHANNEL_URL")
    if channel is None:
        path = Path(__file__).with_name(".env.channel")
        channel = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    if channel.startswith("https://t.me/"):
        rows.append([{"text": "📢 Наш канал", "url": channel, "style": "primary"}])
    intro = "Добро пожаловать в FaustShop!\n\nPhantom(root) · Закрытая VIP-группа\n\nЗдесь можно оставить заявку и проверить её статус в профиле."
    if uid == admin:
        intro += "\n\nОпубликовать товар /vip"
    send(uid, intro, rows, icon=CATALOG)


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
