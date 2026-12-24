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
    CREATE TABLE IF NOT EXISTS stock(code TEXT PRIMARY KEY, request INTEGER);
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


def available(db):
    return db.execute("SELECT count(*) FROM stock WHERE request IS NULL").fetchone()[0]


def total(qty):
    return f"${70 * qty / 100:.2f} / {323 * qty} ₸"


def owns_vip(db, uid):
    return db.execute("""SELECT 1 FROM sales JOIN products ON product=id
                         WHERE buyer=? AND file=? AND refunded=0""", (uid, VIP)).fetchone() is not None


def deliver(db, buyer, charge, item):
    if item["file"] == VIP:
        invite = api("createChatInviteLink", chat_id=int(os.environ["VIP_CHAT_ID"]),
                     creates_join_request=True, expire_date=int(time.time()) + 3600)
        codes = []
        if charge.startswith("manual:"):
            codes = [r[0] for r in db.execute("SELECT code FROM stock WHERE request=?", (charge[7:],))]
        title = "🔑 Phantom(Root) · 1 день\n" + "\n".join(codes) if codes else "Phantom(Root) · VIP"
        send(buyer, title + "\n\nВступите с этого аккаунта. Ссылка действует час. Повторная выдача в /orders.",
             [[{"text": "Вступить в VIP-группу", "url": invite["invite_link"], "style": "success"}],
              button("Выбрать направление", "/catalog")])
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
            if action == "deny":
                db.execute("UPDATE stock SET request=NULL WHERE request=?", (rid,))
            db.execute("DELETE FROM requests WHERE id=?", (rid,))
            if action == "allow":
                db.execute("INSERT INTO sales(charge,buyer,product) VALUES(?,?,?)",
                           (charge, buyer, row["product"]))
        if action == "allow":
            deliver(db, buyer, charge, product(db, f"item:{row['product']}"))
        else:
            send(buyer, "Заявка на VIP-доступ отклонена.", [back])
        return send(uid, "Заявка обработана.")
    if uid == admin and cmd.startswith("/keys "):
        keys = cmd[6:].split()
        if not keys or any(len(k) > 128 for k in keys):
            return send(uid, "Укажите ключи через пробел, до 128 символов каждый.")
        with db:
            added = db.executemany("INSERT OR IGNORE INTO stock(code) VALUES(?)",
                                   [(k,) for k in keys]).rowcount
        return send(uid, f"Добавлено ключей · {added}\nДоступно · {available(db)}",
                    [button("Открыть каталог", "/catalog")])
    if cmd == "/catalog":
        return send(uid, "FaustShop · Выберите направление",
                    [button("🎮 Oxide Survival Island", "/oxide"), back], icon=CATALOG)
    if cmd in ("/oxide", "/access") or cmd.startswith(("qty:", "item:")):
        item = db.execute("SELECT * FROM products WHERE file=? AND active=1", (VIP,)).fetchone()
        stock = available(db) if item else 0
        previous = button("← Назад", "/catalog")
        if cmd == "/oxide":
            return send(uid, "Oxide Survival Island · Выберите товар",
                        [button(f"🔑 Phantom(Root) · 1 дн. · $0.70 · {stock} шт.", "/access"), previous])
        if not stock:
            return send(uid, "Phantom(Root) · Ключи закончились.",
                        [button("Обновить", "/access"), button("← Назад", "/oxide")])
        if not cmd.startswith("item:"):
            qty = int(cmd[4:]) if cmd.startswith("qty:") and cmd[4:].isascii() and cmd[4:].isdigit() else 1
            qty = max(1, min(qty, stock, 10))
            controls = [button(label, f"qty:{n}")[0] for label,n in
                        (("−",qty-1),(f"{qty} шт.",qty),("+",qty+1))]
            return send(uid, f"🔑 Phantom(Root) · 1 день\nOxide Survival Island\n\nЗа ключ · $0.70 / 323 ₸\nВ наличии · {stock} шт.\n\nИтого · {total(qty)}\nКлючи и вход в VIP-группу после одобрения. Оплата в боте отключена.",
                        [controls, button("Оставить заявку", f"item:{item['id']}:{qty}", "success"),
                         button("← Назад", "/oxide")])
        parts = cmd.split(":")
        if len(parts) != 3 or parts[1] != str(item["id"]) or parts[2] not in map(str,range(1,11)):
            return send(uid, "Обновите карточку товара.", [button("Обновить", "/access")])
        qty = int(parts[2])
        if db.execute("SELECT 1 FROM requests WHERE buyer=?", (uid,)).fetchone():
            return send(uid, "Заявка уже на рассмотрении.", [back])
        with db:
            rid = db.execute("INSERT INTO requests(buyer,product) VALUES(?,?)", (uid,item["id"])).lastrowid
            reserved = db.execute("""UPDATE stock SET request=? WHERE rowid IN
                (SELECT rowid FROM stock WHERE request IS NULL LIMIT ?)""", (rid, qty)).rowcount
            if reserved != qty:
                db.rollback()
                return send(uid, "Недостаточно ключей.", [button("Обновить", "/access")])
            send(admin, f"Phantom(Root) · 1 день · заявка №{rid}\nTelegram ID · {uid}\n{qty} шт. · {total(qty)}",
                 [button("Выдать ключи и VIP", f"allow:{rid}", "success"), button("Отклонить", f"deny:{rid}", "danger")])
        return send(uid, f"Заявка №{rid} отправлена · {qty} шт. · {total(qty)}", [back])
    if cmd.startswith("order:"):
        sale = db.execute("SELECT * FROM sales WHERE buyer=? AND rowid=? AND refunded=0",
                          (uid, cmd[6:])).fetchone()
        if sale:
            return deliver(db, uid, sale["charge"], product(db, f"item:{sale['product']}"))
        return send(uid, "Покупка не найдена.", [back])
    if cmd.startswith("get:"):
        sale = db.execute("SELECT * FROM sales WHERE buyer=? AND product=? AND refunded=0",
                          (uid, cmd[4:])).fetchone()
        if sale:
            return deliver(db, uid, sale["charge"], product(db, "item:"+cmd[4:]))
        return send(uid, "Покупка не найдена. /paysupport")
    if cmd == "/orders":
        rows = db.execute("""SELECT sales.rowid AS num,title FROM products JOIN sales ON product=id
                             WHERE buyer=? AND refunded=0 ORDER BY num DESC""", (uid,))
        buttons = [button(f"№{r['num']} · {r['title']}", f"order:{r['num']}") for r in rows]
        return send(uid, "Мои покупки" if buttons else "Покупок пока нет.", buttons+[back])
    rows = [button("🔑 Получить ключ", "/orders", "success"),
            button("🖥 Выбрать направление", "/catalog"),
            button("☺️ Профиль", "/profile", "success"), button("💬 Помощь", "/paysupport")]
    channel = os.getenv("CHANNEL_URL")
    if channel is None:
        path = Path(__file__).with_name(".env.channel")
        channel = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    if channel.startswith("https://t.me/"):
        rows.append([{"text": "📢 Наш канал", "url": channel, "style": "primary"}])
    intro = "Добро пожаловать в FaustShop!\n\nPhantom(Root) · Ключ на сутки и VIP-группа\n\nЗдесь можно оставить заявку и проверить её статус в профиле."
    if uid == admin:
        intro += "\n\nОпубликовать товар /vip\nДобавить ключи /keys КЛЮЧ1 КЛЮЧ2"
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
