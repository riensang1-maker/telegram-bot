from functools import partial
import secrets
from hashlib import sha256
import management as mg
import re
from decimal import Decimal
from pathlib import Path
import json
import os
import sqlite3
import time
import urllib.request
import urllib.error


def welcome(data):
    boundary = secrets.token_hex(20)
    fields = dict(data)
    fields["caption"] = fields.pop("text")
    if "entities" in fields:
        fields["caption_entities"] = fields.pop("entities")
    fields = {k:json.dumps(v) if isinstance(v,(dict,list)) else v for k,v in fields.items()}
    url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendPhoto"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k,v in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="banner.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
    parts.append(Path(__file__).with_name("banner.png").read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(url,b"".join(parts),{"Content-Type":f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req,timeout=25) as response:
        return json.load(response)["result"]


def api(method, **data):
    if method=="sendMessage" and "Добро пожаловать в FaustShop!" in data.get("text","")[:40]:
        try:
            result=welcome(data)
            if result:
                return result
        except (OSError,ImportError,ValueError):
            pass
    url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/{method}"
    request = urllib.request.Request(url, json.dumps(data).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)["result"]


def open_store(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY AUTOINCREMENT,
        payload TEXT UNIQUE, buyer INTEGER, days INTEGER, qty INTEGER, amount INTEGER,
        vip INTEGER, expires REAL, checkout TEXT, charge TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS vip_group(id INTEGER PRIMARY KEY CHECK(id=1), chat INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS web_login(code TEXT PRIMARY KEY, buyer INTEGER UNIQUE, expires REAL);
    CREATE TABLE IF NOT EXISTS flow(owner INTEGER PRIMARY KEY, step TEXT);
    CREATE TABLE IF NOT EXISTS rates(days INTEGER PRIMARY KEY, cents INTEGER);
    INSERT OR IGNORE INTO rates VALUES(1,70),(7,350);
    CREATE TABLE IF NOT EXISTS stock(code TEXT PRIMARY KEY, request INTEGER);
    CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY AUTOINCREMENT, buyer INTEGER UNIQUE, product INTEGER);
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY, title TEXT, price INTEGER, file TEXT, active INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS sales(
        charge TEXT PRIMARY KEY, buyer INTEGER, product INTEGER,
        delivered INTEGER DEFAULT 0, refunded INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS sale_times(charge TEXT PRIMARY KEY, paid_at INTEGER NOT NULL);
    CREATE TRIGGER IF NOT EXISTS record_paid_time AFTER INSERT ON sales
    BEGIN
        INSERT OR IGNORE INTO sale_times VALUES(NEW.charge, cast(strftime('%s','now') as integer));
    END;
    CREATE TABLE IF NOT EXISTS watchers(buyer INTEGER, days INTEGER, PRIMARY KEY(buyer,days));
    CREATE TABLE IF NOT EXISTS cursor_state(id INTEGER PRIMARY KEY, offset INTEGER);
    """)
    if "days" not in {r["name"] for r in db.execute("PRAGMA table_info(stock)")}:
        db.execute("ALTER TABLE stock ADD COLUMN days INTEGER NOT NULL DEFAULT 1")
    mg.init(db)
    return db


CATALOG = ("🖥", "5282843764451195532")
NAME_ICON = ("🥺", "5197545864276495943")
CHECK = ("✔️", "5206607081334906820")
CROSS = ("❌", "5210952531676504517")
SUPPORT_ICON = ("☺️", "5440739140347907722")


# Selected from Telegram's NewsEmoji sticker set.
NEWS = {
    "⭐": "5438496463044752972",
    "🛍": "5229064374403998351",
    "🎮": "5361741454685256344",
    "💵": "5409048419211682843",
    "🟢": "5416081784641168838",
    "🔒": "5296369303661067030",
    "💎": "5427168083074628963",
    "📣": "5424818078833715060",
    "⚙️": "5341715473882955310",
    "💬": "5443038326535759644",
    "🔄": "5375338737028841420",
    "📊": "5231200819986047254",
    "🔴": "5411225014148014586",
    "🏠": "5416041192905265756"
}
FALLBACK = {value: key for key, value in NEWS.items()}
FALLBACK.update({value: key for key, value in (CHECK, CROSS, CATALOG, SUPPORT_ICON, NAME_ICON)})


def line_icons(text):
    offset = 0
    for line in text.splitlines(keepends=True):
        emoji = line.partition(" ")[0]
        if emoji in NEWS:
            yield {"type": "custom_emoji", "offset": offset,
                   "length": len(emoji.encode("utf-16-le")) // 2,
                   "custom_emoji_id": NEWS[emoji]}
        offset += len(line.encode("utf-16-le")) // 2


def send(chat, text, buttons=None, *, icon=None, edit_id=None, entities=None, photo=False):
    def display(**options):
        if edit_id:
            try:
                if photo and len(text.encode("utf-16-le")) <= 2048:
                    if "entities" in options:
                        options["caption_entities"]=options.pop("entities")
                    return api("editMessageCaption",chat_id=chat,message_id=edit_id,caption=text,**options)
                if photo:
                    return api("sendMessage",chat_id=chat,text=text,**options)
                return api("editMessageText", chat_id=chat, message_id=edit_id, text=text, **options)
            except urllib.error.HTTPError as error:
                if error.code != 400:
                    raise
                detail = error.read().lower()
                if b"message is not modified" in detail:
                    return
                if b"message to edit not found" not in detail and b"message can't be edited" not in detail:
                    raise
        return api("sendMessage", chat_id=chat, text=text, **options)

    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    if entities:
        extra["entities"] = list(entities)
    elif icon:
        emoji, custom_id = icon
        text = f"{emoji} {text}"
        entity = {"type": "custom_emoji", "offset": 0,
                  "length": len(emoji.encode("utf-16-le")) // 2,
                  "custom_emoji_id": custom_id}
        extra["entities"] = [entity]
    elif text.startswith("💎 "):
        extra["entities"] = list(line_icons(text))
    for match in re.finditer("⭐", text):
        offset = len(text[:match.start()].encode("utf-16-le")) // 2
        spans = extra.setdefault("entities", [])
        if any(e["type"] in ("code", "pre", "custom_emoji") and
               e["offset"] <= offset < e["offset"] + e["length"] for e in spans):
            continue
        spans.append(dict(type="custom_emoji", offset=offset, length=1,
                          custom_emoji_id=NEWS["⭐"]))
    styled = any("icon_custom_emoji_id" in key for row in buttons or [] for key in row)
    try:
        return display(**extra)
    except urllib.error.HTTPError as error:
        if error.code != 400 or not ("entities" in extra or styled):
            raise
    extra.pop("entities", None)
    if entities:
        extra["entities"] = [e for e in entities if e["type"] != "custom_emoji"]
    if styled:
        plain = [[key.copy() for key in row] for row in buttons]
        for row in plain:
            for key in row:
                custom = key.pop("icon_custom_emoji_id", None)
                if custom:
                    emoji = FALLBACK.get(custom, "•")
                    key["text"] = f"{emoji} {key['text']}"
        extra["reply_markup"] = {"inline_keyboard": plain}
    try:
        return display(**extra)
    except urllib.error.HTTPError as error:
        if error.code != 400 or not entities:
            raise
        # Delivery must still work if Telegram rejects the keyboard.
        return display()


def button(label, action, style="primary"):
    key = {"text": label, "callback_data": action, "style": style}
    if action.startswith(("allow:", "publish:")):
        key["icon_custom_emoji_id"] = CHECK[1]
    elif action.startswith("deny:"):
        key["icon_custom_emoji_id"] = CROSS[1]
    elif label.startswith(("🛍 ", "🖥 ", "☺️ ", "🎮 ", "💬 ", "⚙️ ", "🔑 ", "📣 ")):
        prefix, _, key["text"] = label.partition(" ")
        key["icon_custom_emoji_id"] = {"🖥": CATALOG[1], "☺️": NAME_ICON[1],
                                       "🔑": NEWS["💎"]}.get(prefix) or NEWS[prefix]
    elif label in ("Помощь", "Обновить", "← Главное меню", "Каталог"):
        symbol = {"Помощь": "💬", "Обновить": "🔄", "← Главное меню": "🏠", "Каталог": "🛍"}[label]
        key["icon_custom_emoji_id"] = NEWS[symbol]
    return [key]


def product(db, payload):
    return db.execute("SELECT * FROM products WHERE 'item:' || id=?", (payload,)).fetchone()


def valid(item, payment):
    return bool(item and payment["currency"] == "XTR" and payment["total_amount"] == item["price"])


VIP = "vip:phantom"


DIRECTION = "🧭 Выбрать направление"
PANEL = "⚙️ Админ-панель"
TERMS = {1: "1 день", 7: "7 дней"}


def available(db, days=1):
    return db.execute("SELECT count(*) FROM stock WHERE request IS NULL AND days=?", (days,)).fetchone()[0]


def held(db, days):
    return db.execute("""SELECT count(*) FROM stock s
        WHERE s.days=? AND (EXISTS (SELECT 1 FROM invoices i WHERE i.id=-s.request AND i.charge IS NULL)
        OR EXISTS (SELECT 1 FROM requests r WHERE r.id=s.request))""", (days,)).fetchone()[0]


def stock_label(db, days):
    reserved = held(db, days)
    total = available(db, days) + reserved
    return f"{total} шт."


def price(db, days):
    return db.execute("SELECT cents FROM rates WHERE days=?", (days,)).fetchone()[0]


def total(cents, qty=1):
    return f"{stars(cents)*qty} ⭐ · ${cents * qty / 100:.2f} / {((cents * 462 + 50) // 100) * qty} ₸"


def sales_summary(db, period):
    spans = {"1": "24 часа", "7": "7 дней", "30": "30 дней", "all": "Всё время"}
    since = int(time.time()) - int(period)*86400 if period != "all" else 0
    rows = db.execute("""SELECT i.payload, i.qty, i.amount, s.delivered
        FROM sales s JOIN invoices i ON i.charge=s.charge
        LEFT JOIN sale_times t ON s.charge=t.charge
        WHERE s.refunded=0 AND coalesce(t.paid_at,0)>=?""", (since,)).fetchall()
    stars_total = sum(r["amount"] for r in rows if r["payload"].startswith("fs:"))
    usdt = sum(r["amount"] for r in rows if r["payload"].startswith("web:"))
    summary = (f"📊 Продажи · {spans[period]}\n\nОплачено заказов · {len(rows)}"
               f"\nКлючей · {sum(r['qty'] for r in rows)}"
               f"\nОжидают выдачи · {sum(not r['delivered'] for r in rows)}"
               f"\n\nСумма до комиссий\n⭐ {stars_total} Stars\n💵 {usdt/100:.2f} USDT")
    options = [button(label, "stats:"+key)[0] for key,label in spans.items()]
    return summary, [options[:2],options[2:],button("← В панель","/admin")]


def notify_stock(db):
    if db.execute("SELECT 1 FROM products WHERE file=?", (VIP,)).fetchone() and not db.execute(
            "SELECT 1 FROM products WHERE file=? AND active=1",(VIP,)).fetchone():
        return
    for uid,days in db.execute("SELECT buyer,days FROM watchers").fetchall():
        if not mg.active(db,days) or mg.blocked(db,uid) or not available(db,days):
            continue
        try:
            send(uid, f"{mg.title(db,days)} снова в наличии.",
                 [button("Открыть товар",f"qty:{days}:1","success")], icon=CHECK)
        except urllib.error.HTTPError as exc:
            if exc.code != 403:
                continue
        except OSError:
            continue
        with db:
            db.execute("DELETE FROM watchers WHERE buyer=? AND days=?", (uid,days))
        time.sleep(.06)


def stock_worker(admin):
    db = open_store("shop.db")
    while True:
        try:
            expire_holds(db)
            mg.notify(db,admin,send,button,CHECK)
            notify_stock(db)
        except sqlite3.Error:
            print("Не удалось проверить остатки", flush=True)
        time.sleep(10)


def add_controls(days):
    other = 7 if days == 1 else 1
    return [button("✔️ Готово", f"manage:{days}", "success"),
            button(f"Перейти на {TERMS[other]}", f"add:{other}"),
            button("← В панель", "/admin")]


def batch_text(message):
    doc = message.get("document")
    if not doc:
        return message.get("text","")
    limit = 1024 * 1024
    if not doc.get("file_name","").lower().endswith(".txt") or doc.get("file_size",0)>limit:
        raise ValueError("Нужен файл .txt до 1 МБ в UTF-8.")
    path = api("getFile",file_id=doc["file_id"])["file_path"]
    url = f"https://api.telegram.org/file/bot{os.environ['BOT_TOKEN']}/{path}"
    with urllib.request.urlopen(url,timeout=8) as response:
        raw = response.read(limit+1)
    if len(raw)>limit:
        raise ValueError("Файл слишком большой.")
    return raw.decode("utf-8-sig")


def add_batch(db, admin, days, message, show):
    rows = add_controls(days)
    try:
        lines = batch_text(message).splitlines()
    except (OSError,ValueError,KeyError):
        return show(admin,"Не удалось прочитать файл. Отправьте .txt в UTF-8 до 1 МБ.",rows)
    keys = [line.strip() for line in lines if line.strip()]
    if not keys or any(len(key)>128 or not key.isprintable() for key in keys):
        return show(admin,"Партия не добавлена. Каждый ключ должен занимать одну строку до 128 печатных символов.",rows)
    with db:
        added = db.executemany("INSERT OR IGNORE INTO stock(code,days) VALUES(?,?)",
                               [(key,days) for key in keys]).rowcount
    return show(admin, f"{mg.title(db,days)}\nДобавлено · {added}\nДубли · {len(keys)-added}"
                f"\nСвободно · {available(db,days)}\n\nПришлите ещё ключи по одному на строку или нажмите «Готово».",rows)


def panel(db, admin, cmd, message, callback, show):
    back = [button("← В панель", "/admin")]
    def state(value):
        with db:
            db.execute("REPLACE INTO flow VALUES(?,?)", (admin, value))

    pending = db.execute("SELECT step FROM flow WHERE owner=?", (admin,)).fetchone()
    step = pending[0] if pending else ""
    if not cmd.startswith("/") and mg.route(db,admin,cmd,step,callback,state,show,button):
        return True
    if cmd in ("stats:1", "stats:7", "stats:30", "stats:all"):
        state("")
        return show(admin, *sales_summary(db,cmd.split(":")[1]))
    if cmd in ("/admin", PANEL):
        state("")
        rows = []
        for days, label in TERMS.items():
            rows.append(button(f"{label} · {total(price(db,days))} · {available(db,days)} шт.", f"manage:{days}"))
        rows += [button("🖥 Управление каталогом","m:all:0"),button("🛍 Все заказы","m:orders:0"),button("Чёрный список","m:list:0"),button("📊 Статистика","stats:1"),button("📣 Переслать клиентам", "broadcast"), button("Опубликовать товар", "/vip"),
                 button("Главное меню", "/start")]
        return show(admin, "FaustShop · Управление\nВыберите срок для управления ключами и ценой.", rows)
    if cmd == "broadcast":
        state("broadcast")
        return show(admin, "Пришлите одно сообщение для предпросмотра. Получатели — покупатели магазина.", back)
    if cmd.startswith("publish:"):
        if cmd != step:
            return show(admin, "Предпросмотр устарел.", back)
        state("")
        sent = failed = 0
        buyers = db.execute("SELECT DISTINCT buyer FROM sales WHERE refunded=0 AND buyer<>? AND buyer NOT IN (SELECT uid FROM blocked)", (admin,))
        for buyer, in buyers:
            try:
                api("forwardMessage", chat_id=buyer, from_chat_id=admin, message_id=int(cmd.split(":")[1]))
                sent += 1
            except OSError:
                failed += 1
            time.sleep(.06)
        return show(admin, f"Отправлено · {sent}\nОшибок · {failed}", back)
    if cmd in ("/start", DIRECTION) or cmd.startswith("/"):
        state("")
        return False
    if callback and cmd.startswith(("manage:", "add:", "remove:", "pickkey:", "delkey:", "price:")):
        action, value, *page = cmd.split(":")
        if not value.isdigit() or not mg.variant(db,value):
            return show(admin, "Неверный срок.", back)
        days = int(value)
        if action == "manage":
            state("")
            return show(admin, f"{mg.title(db,days)}\nЦена · {total(price(db,days))}\nСвободно · {available(db,days)}",
                        [button("➕ Пополнить ключи", f"add:{days}", "success"),
                         button("Удалить ключи", f"remove:{days}", "danger"),
                         button("Изменить цену", f"price:{days}"),
                         button("Название и срок",f"m:edit:{days}"),
                         button("Скрыть товар" if mg.variant(db,days)["visible"] else "Показать товар",f"m:hide:{days}"),
                         button("← Категория",f"m:cat:{mg.variant(db,days)['category']}")] + back)
        if action in ("remove", "pickkey", "delkey"):
            state("")
            result = ""
            if action != "remove":
                if len(page) != 2 or not re.fullmatch(r"[0-9]{1,18}", page[0]):
                    return show(admin, "Выбор устарел.", [button("К списку", f"remove:{days}")])
                key = db.execute(
                    "SELECT code FROM stock WHERE rowid=? AND days=? AND request IS NULL",
                    (page[0], days),
                ).fetchone()
                if key and sha256(key["code"].encode()).hexdigest()[:16] == page[1]:
                    if action == "pickkey":
                        return show(admin, f"Удалить этот ключ?\n\n{key['code']}", [
                            button("Подтвердить удаление", f"delkey:{days}:{page[0]}:{page[1]}", "danger"),
                            button("← Отмена", f"remove:{days}"),
                        ])
                    with db:
                        deleted = db.execute(
                            "DELETE FROM stock WHERE rowid=? AND days=? AND code=? AND request IS NULL",
                            (page[0], days, key["code"]),
                        ).rowcount
                    result = "Ключ удалён.\n\n" if deleted else ""
                if not result:
                    result = "Ключ уже недоступен.\n\n"
            offset = int(page[0]) if action == "remove" and page and re.fullmatch(r"[0-9]{1,10}", page[0]) else 0
            keys = db.execute(
                "SELECT rowid,code FROM stock WHERE days=? AND request IS NULL ORDER BY rowid LIMIT 4 OFFSET ?",
                (days, offset),
            ).fetchall()
            rows = []
            for key in keys[:3]:
                code = key["code"]
                digest = sha256(code.encode()).hexdigest()[:16]
                label = code if len(code) <= 26 else code[:12] + "…" + code[-10:]
                rows.append(button(label, f"pickkey:{days}:{key['rowid']}:{digest}"))
            if offset:
                rows.append(button("← Предыдущие", f"remove:{days}:{max(0, offset-3)}"))
            if len(keys) > 3:
                rows.append(button("Следующие →", f"remove:{days}:{offset+3}"))
            hint = "Выбери ключ для удаления." if keys else "На этой странице нет свободных ключей."
            text = f"{result}{mg.title(db, days)}\n\n{hint}"
            return show(admin, text, rows + [button("← К товару", f"manage:{days}")] + back)
        state(cmd)
        if action == "add":
            return show(admin, f"Пополнение · {mg.title(db,days)}\n\nОдна строка — один ключ. Отправьте список или .txt в UTF-8."
                        "\nМожно отправлять несколько сообщений подряд. Для завершения нажмите «Готово».",add_controls(days))
        prompts = {
                   "price":"Введите цену в USD, например 3.50. Тенге пересчитываются автоматически."}
        return show(admin, mg.title(db,days) + "\n" + prompts[action], back)
    if callback and step.startswith("add:"):
        state("")
    if callback or not step or step.startswith("publish:"):
        return False
    if step == "broadcast":
        mid = message["message_id"]
        state("")
        api("forwardMessage", chat_id=admin, from_chat_id=admin, message_id=mid)
        state(f"publish:{mid}")
        count = db.execute("SELECT count(DISTINCT buyer) FROM sales WHERE refunded=0 AND buyer<>? AND buyer NOT IN (SELECT uid FROM blocked)", (admin,)).fetchone()[0]
        return show(admin, f"Переслать покупателям? Получателей · {count}. Пересылка может показать автора.",
                    [button("Подтвердить отправку", f"publish:{mid}", "success")] + back)
    action, days = step.split(":")
    days = int(days)
    if action == "add":
        return add_batch(db,admin,days,message,show)
    if action == "price":
        value = cmd.strip().replace(",", ".")
        if not re.fullmatch(r"[0-9]{1,5}(?:[.][0-9]{1,2})?", value) or not Decimal(value):
            return show(admin, "Нужна положительная цена с точностью до цента.", back)
        cents = int(Decimal(value)*100)
        with db:
            db.execute("UPDATE rates SET cents=? WHERE days=?", (cents,days))
        result = "Цена · " + total(cents)
    else:
        keys = [k.strip() for k in cmd.splitlines() if k.strip()]
        if not keys or any(len(k)>128 for k in keys):
            return show(admin, "Введите ключи до 128 символов каждый.", back)
        with db:
            changed = db.executemany("DELETE FROM stock WHERE code=? AND days=? AND request IS NULL",
                                     [(k,days) for k in keys]).rowcount
        result = f"Удалено · {changed}"
    state("")
    return show(admin, f"{mg.title(db,days)} · {result}\nСвободно · {available(db,days)}", back)


def stars(cents):
    # Preserve the owner's 55 Stars per $0.70 price ratio.
    return max(1, (cents * 55 + 35) // 70)


def expire_holds(db):
    with db:
        db.execute("""UPDATE stock SET request=NULL WHERE request IN
            (SELECT -id FROM invoices WHERE charge IS NULL AND expires<=?)""", (time.time(),))
        db.execute("DELETE FROM invoices WHERE charge IS NULL AND expires<=?", (time.time(),))


def invoice(db, uid, days, qty, amount, vip):
    payload = "fs:" + secrets.token_hex(16)
    with db:
        db.execute("""INSERT INTO invoices(payload,buyer,days,qty,amount,vip,expires)
                      VALUES(?,?,?,?,?,?,?)""", (payload, uid, days, qty, amount, vip, time.time()+900))
    detail = "Ключи и приглашение в VIP-группу" if vip else "Только ключи, без VIP-группы"
    return api("createInvoiceLink", title=mg.title(db,days)[:32],
        description=f"{mg.variant(db,days)['title']} · {qty} шт. {detail}. Выдача после оплаты. Поддержка /paysupport",
        payload=payload, provider_token="", currency="XTR",
        prices=[{"label": f"{mg.variant(db,days)['name']} × {qty}", "amount": amount}])


def matches(row, uid, data):
    return (row and row["buyer"] == uid and data["currency"] == "XTR"
            and row["amount"] == data["total_amount"])


def checkout(db, q):
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM invoices WHERE payload=?", (q["invoice_payload"],)).fetchone()
        ok = False
        if (row and mg.active(db,row["days"]) and not mg.blocked(db,row["buyer"]) and matches(row, q["from"]["id"], q) and not row["charge"]
                and row["expires"] > time.time() and row["vip"] == bool(vip_chat(db))
                and row["amount"] == stars(price(db,row["days"])) * row["qty"]
                and db.execute("SELECT 1 FROM products WHERE file=? AND active=1", (VIP,)).fetchone()):
            if row["checkout"]:
                ok = row["checkout"] == q["id"]
            elif available(db,row["days"]) >= row["qty"]:
                db.execute("""UPDATE stock SET request=? WHERE rowid IN
                    (SELECT rowid FROM stock WHERE days=? AND request IS NULL LIMIT ?)""",
                    (-row["id"],row["days"],row["qty"]))
                db.execute("UPDATE invoices SET checkout=?,expires=? WHERE id=?",
                           (q["id"], time.time()+1800, row["id"]))
                ok = True
    api("answerPreCheckoutQuery", pre_checkout_query_id=q["id"], ok=ok,
        **({} if ok else {"error_message":"Счёт недоступен. Обновите карточку товара."}))


def reserved_for_invoice(db, row):
    return db.execute(
        "SELECT count(*) FROM stock WHERE request=? AND days=?",
        (-row["id"], row["days"]),
    ).fetchone()[0] == row["qty"]


def paid(db, uid, p, admin):
    charge = p["telegram_payment_charge_id"]
    pid = None
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM invoices WHERE payload=?", (p["invoice_payload"],)).fetchone()
        sale = db.execute("SELECT * FROM sales WHERE charge=?", (charge,)).fetchone()
        if sale:
            if (matches(row, uid, p) and row["charge"] == charge and sale["buyer"] == uid
                    and not sale["delivered"] and not sale["refunded"]):
                pid = sale["product"]
            else:
                return
        elif matches(row, uid, p) and not row["charge"] and row["checkout"] and reserved_for_invoice(db, row):
            item = db.execute("SELECT id FROM products WHERE file=? ORDER BY id DESC LIMIT 1", (VIP,)).fetchone()
            if item:
                pid = item["id"]
                db.execute("UPDATE invoices SET charge=? WHERE id=?", (charge, row["id"]))
                db.execute("INSERT INTO sales(charge,buyer,product) VALUES(?,?,?)", (charge, uid, pid))
    if pid is not None:
        return deliver(db, uid, charge, product(db, f"item:{pid}"))
    try:
        api("refundStarPayment", user_id=uid, telegram_payment_charge_id=charge)
    except OSError:
        return send(admin, f"Проверьте возврат за невыданный заказ · {uid} · {charge}")
    return send(uid, "Не удалось выдать заказ. Оплата возвращена в Stars. /paysupport")


def owns_vip(db, uid):
    return db.execute("""SELECT 1 FROM sales JOIN products ON product=id
                         WHERE buyer=? AND file=? AND refunded=0 AND charge NOT IN (SELECT charge FROM invoices WHERE vip=0 AND charge IS NOT NULL)""", (uid, VIP)).fetchone() is not None


def deliver(db, buyer, charge, item):
    sale = db.execute(
        "SELECT rowid AS num, * FROM sales WHERE charge=? AND buyer=? AND refunded=0",
        (charge, buyer),
    ).fetchone()
    if not sale or not item or sale["product"] != item["id"]:
        return
    if item["file"] == VIP:
        order = db.execute("SELECT * FROM invoices WHERE charge=?", (charge,)).fetchone()
        if order and (order["buyer"] != buyer or not reserved_for_invoice(db, order)):
            return send(buyer, "Заказ требует проверки. Напишите в /paysupport.")
        rid = -order["id"] if order else charge[7:] if charge.startswith("manual:") else None
        entries = db.execute("SELECT code,days FROM stock WHERE request=?", (rid,)).fetchall()
        codes = [r["code"] for r in entries]
        receipt = f"Заказ №{sale['num']}" if sale else "Ваш заказ"
        if sale and not sale["delivered"]:
            receipt += " · готов"
        text, entities = "", []

        def add(value, kind=None, **fields):
            nonlocal text
            if kind:
                entities.append(dict(type=kind,offset=len(text.encode("utf-16-le"))//2,
                                     length=len(value.encode("utf-16-le"))//2,**fields))
            text += value

        def badge(icon):
            add(icon[0],"custom_emoji",custom_emoji_id=icon[1])
            add(" ")

        badge(CHECK)
        add(receipt,"bold")
        add("\n\n")
        badge(("💎",NEWS["💎"]))
        add(mg.variant(db,entries[0]["days"])["name"] if entries else item["title"], "bold")
        if entries:
            add(f" · {mg.variant(db,entries[0]['days'])['term']} · {len(codes)} шт.")
        if order:
            amount = (f"{order['amount']} ⭐" if order["payload"].startswith("fs:")
                      else f"{order['amount']/100:.2f} USDT")
            add("\nОплачено · " + amount)
        rows = []
        if codes:
            add("\n\n")
            add("Ключ активации" if len(codes)==1 else "Ключи активации", "bold")
            for code in codes:
                add("\n")
                add(code, "code")
            for i in range(0,len(codes),2):
                rows.append([{"text":"Скопировать ключ" if len(codes)==1 else f"Ключ №{j+1}",
                              "copy_text":{"text":codes[j]}, "style":"primary",
                              "icon_custom_emoji_id":NEWS["💎"]}
                             for j in range(i,min(i+2,len(codes)))])
        if not order or order["vip"]:
            add("\n\n")
            badge(("🔒", NEWS["🔒"]))
            add("VIP-канал", "bold")
            try:
                invite = api("createChatInviteLink", chat_id=int(vip_chat(db)),
                             creates_join_request=True, expire_date=int(time.time()) + 3600)
                rows.append([{"text":"Вступить в VIP-канал","url":invite["invite_link"],
                              "icon_custom_emoji_id":NEWS["🔒"],"style":"success"}])
                add(" · ссылка на 1 час\n")
                add("Новую ссылку можно получить в «Моих покупках».","italic")
            except (OSError, KeyError, ValueError):
                add(" · ссылка временно недоступна. Попробуйте снова в /orders или напишите в /paysupport.")
        rows.append([button("🖥 Каталог","/catalog")[0],
                     {"text":"Мои покупки","callback_data":"/orders","icon_custom_emoji_id":NEWS["📊"],"style":"primary"}])
        send(buyer, text, rows, entities=entities)
    else:
        api("sendDocument", chat_id=buyer, document=item["file"], caption=item["title"])
    with db:
        db.execute("UPDATE sales SET delivered=1 WHERE charge=?", (charge,))


card_counts = {}


CRYPTO = {"CryptoBot": "CRYPTO_PAY_TOKEN", "xRocket": "XROCKET_TOKEN"}


def crypto_order(db, uid, cmd, show):
    import web
    web.init(db)
    pending = db.execute("""SELECT * FROM web_orders JOIN invoices USING(id)
                          WHERE buyer=? AND state='pending'""", (uid,)).fetchone()
    if pending:
        if cmd != "crypto:pending" and cmd.split(":")[1:4] != [
                pending["provider"], str(pending["days"]), str(pending["qty"])]:
            return show(uid, f"Уже открыт счёт {pending['provider']} на {pending['amount']/100:.2f} USDT. "
                        "Другой способ можно выбрать после закрытия счёта.",
                        [button("Открыть текущий счёт", "crypto:pending"), button("← Назад", "/oxide")])
        provider, days, qty, amount, link = (pending[k] for k in ("provider","days","qty","amount","link"))
    else:
        parts = cmd.split(":")
        if len(parts) != 6 or parts[1] not in CRYPTO or not all(v.isascii() and v.isdigit() for v in parts[2:]):
            return show(uid, "Активного счёта нет. Проверьте /orders.", [button("Каталог","/catalog")])
        provider = parts[1]
        days, qty, cents, vip = map(int, parts[2:])
        if (not os.getenv(CRYPTO[provider]) or not mg.active(db,days) or vip != int(bool(vip_chat(db)))):
            return show(uid, "Обновите карточку товара.", [button("Каталог","/catalog")])
        try:
            link = web.reserve(db, uid, provider, days, cents, qty)
        except (ValueError, KeyError, OSError, sqlite3.Error, TypeError):
            return show(uid, "Счёт не создан. Обновите остаток и цену или выберите другой способ оплаты.",
                        [button("Обновить",f"qty:{days}:1"),button("Помощь","/paysupport")])
        amount = cents * qty
    order = db.execute("""SELECT id FROM web_orders JOIN invoices USING(id)
                        WHERE buyer=? AND link=? AND state='pending'""", (uid,link)).fetchone()
    if not order:
        return show(uid, "Счёт закрыт. Проверьте покупки.", [button("Мои покупки","/orders")])
    return show(uid, f"💎 {mg.title(db,days)} · {qty} шт.\n\n💵 К оплате · {amount/100:.2f} USDT\nСпособ оплаты · {provider}"
                "\n\nСчёт действует 15 минут с момента создания."
                "\nПосле подтверждения оплаты ключи придут в этот чат.",
                [[{"text":f"Оплатить через {provider}", "url":link, "style":"success"}],
                 button("Отменить счёт", f"cancel:{order['id']}", "danger"),
                 button("Мои покупки", "/orders"),button("← Назад", "/oxide")])


def menu_sender(cb):
    message = cb.get("message", {})
    text = message.get("text", "")
    if ("invoice" in message or "successful_payment" in message
            or text.startswith(("✔️ Заказ №","✔️ Ваш заказ"))
            or any("copy_text" in key for row in message.get("reply_markup",{}).get("inline_keyboard",[]) for key in row)
            or "Повторная выдача в /orders" in text or text.startswith("🔑 Phantom")):
        return send
    return partial(send, photo=bool(message.get("photo")), edit_id=message.get("message_id"))


def vip_chat(db):
    row = db.execute("SELECT chat FROM vip_group WHERE id=1").fetchone()
    return str(row[0]) if row else os.getenv("VIP_CHAT_ID", "")


def bind_vip(db, message, admin):
    if message.get("from", {}).get("id") != admin or message.get("sender_chat"):
        return
    group = message["chat"]["id"]
    if vip_chat(db) and vip_chat(db) != str(group):
        return send(admin, "Уже подключена другая VIP-группа. Привязка сохранена.")
    owner = api("getChatMember", chat_id=group, user_id=admin)
    if owner["status"] not in ("administrator", "creator"):
        return send(admin, "Для привязки нужны права администратора группы.")
    bot_id = api("getMe")["id"]
    member = api("getChatMember", chat_id=group, user_id=bot_id)
    if member["status"] != "administrator" or not member.get("can_invite_users"):
        return send(admin, "Назначьте бота администратором с правом приглашать участников и повторите /bindvip в группе.")
    with db:
        db.execute("INSERT OR IGNORE INTO vip_group VALUES(1,?)", (group,))
    print("VIP group linked", flush=True)
    return send(admin, "VIP-группа подключена. В новых заказах вместе с ключами будет кнопка вступления.", icon=CHECK)


def handle(db, update, admin):
    message = update.get("message", {})
    if message.get("chat", {}).get("type") in ("group", "supergroup"):
        if message.get("text", "").strip().lower() in ("/bindvip", "/bindvip@faustshop_agent"):
            return bind_vip(db, message, admin)
        return
    request = update.get("chat_join_request")
    if request:
        group = request["chat"]["id"]
        user = request["from"]["id"]
        if str(group) == vip_chat(db) and owns_vip(db, user):
            api("approveChatJoinRequest", chat_id=group, user_id=user)
        return
    q = update.get("pre_checkout_query")
    if q:
        if not q["invoice_payload"].startswith("fs:"):
            return api("answerPreCheckoutQuery", pre_checkout_query_id=q["id"], ok=False, error_message="Обновите счёт.")
        return checkout(db, q)
    cb = update.get("callback_query", {})
    m = update.get("message") or cb.get("message", {})
    if m.get("chat", {}).get("type") != "private":
        return
    uid = m["chat"]["id"]
    p = m.get("successful_payment")
    if p and p["invoice_payload"].startswith("fs:"):
        return paid(db, uid, p, admin)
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
    if cb and cb.get("from", {}).get("id", uid) != uid:
        return
    if cmd.startswith("/start "):
        cmd = "/start"
    show = menu_sender(cb)
    back = button("← Главное меню", "/start")
    if uid == admin and panel(db, admin, cmd, m, bool(cb), show) is not False:
        return
    if mg.blocked(db,uid) and cmd not in ("/orders","/profile","/paysupport","crypto:pending") and not cmd.startswith(("order:","cancel:","confirm_cancel:")):
        return show(uid,"Новые покупки недоступны.",[button("Мои покупки","/orders"),button("Помощь","/paysupport")])
    if cmd == DIRECTION:
        cmd = "/catalog"
    if re.fullmatch(r"(watch|unwatch):[0-9]{1,16}",cmd):
        days = int(cmd.split(":")[1])
        with db:
            if cmd.startswith("unwatch:"):
                db.execute("DELETE FROM watchers WHERE buyer=? AND days=?", (uid,days))
                return show(uid,"Уведомление отключено.",[back])
            if not mg.active(db,days):
                return show(uid,"Товар скрыт.",[back])
            if available(db,days):
                return show(uid,"Ключи уже доступны.",[button("Открыть товар",f"qty:{days}:1")])
            db.execute("INSERT OR IGNORE INTO watchers VALUES(?,?)",(uid,days))
        return show(uid, f"Сообщу один раз, когда появятся ключи на {mg.title(db,days)}.",
                    [button("Отключить уведомление",f"unwatch:{days}"),back])
    if re.fullmatch(r"(cancel|confirm_cancel):[0-9]{1,18}",cmd) and any(os.getenv(k) for k in CRYPTO.values()):
        import web
        web.init(db)
        oid = int(cmd.split(":")[1])
        row = db.execute("""SELECT * FROM web_orders JOIN invoices USING(id)
                            WHERE id=? AND buyer=? AND state='pending'""",(oid,uid)).fetchone()
        if not row:
            return show(uid,"Активный счёт не найден.",[button("Мои покупки","/orders")])
        if cmd.startswith("cancel:"):
            return show(uid, f"Отменить счёт {row['provider']} на {row['amount']/100:.2f} USDT?"
                        "\nЕсли уже отправили платёж, дождитесь подтверждения.",
                        [button("Да, отменить",f"confirm_cancel:{oid}","danger"),
                         button("Назад к оплате","crypto:pending")])
        try:
            result = web.cancel_pending(db,row)
        except (OSError,ValueError,KeyError,IndexError,ArithmeticError,TypeError):
            result = False
        return show(uid, "Счёт закрыт." if result else "Отмена не подтверждена. Проверьте статус в покупках.",
                    [button("Мои покупки","/orders"),button("Каталог","/catalog")])
    if cmd == "/login":
        code = secrets.token_urlsafe(16)
        with db:
            db.execute("REPLACE INTO web_login VALUES(?,?,?)", (code, uid, time.time()+300))
        return show(uid, "Одноразовый код FaustShop на 5 минут. Никому его не передавайте.\n" + code)
    if cmd == "/id":
        return show(uid, str(uid))
    if cmd == "/paysupport":
        return show(uid, "Помощь\n\nВыберите тариф и способ оплаты в карточке товара. Ключи появятся в чате и в разделе «Мои покупки». По вопросам оплаты и возврата сообщите поддержке номер заказа.\n\nПоддержка " + os.environ["SUPPORT"], [button("← Профиль", "/profile")], icon=SUPPORT_ICON)
    if cmd == "/profile":
        name = (cb or m).get("from", {}).get("first_name", "Гость")
        status = "активен" if owns_vip(db, uid) else "нет доступа"
        if db.execute("SELECT 1 FROM requests WHERE buyer=?", (uid,)).fetchone():
            status = "заявка на рассмотрении"
        rows = [button("🛍 Мои покупки", "/orders"), button("💬 Помощь", "/paysupport")]
        channel = os.getenv("CHANNEL_URL")
        if channel is None:
            path = Path(__file__).with_name(".env.channel")
            channel = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
        if channel.startswith("https://t.me/"):
            rows.append([{"text": "Наш канал", "icon_custom_emoji_id": NEWS["📣"], "url": channel, "style": "primary"}])
        if uid == admin:
            rows.append(button(PANEL, "/admin"))
        return show(uid, f"FaustShop · Профиль\n\nИмя · {name}\nTelegram ID · {uid}\nVIP · {status}",
                      rows + [back], icon=NAME_ICON)
    if uid == admin and cmd == "/vip":
        group = vip_chat(db)
        if not (group.startswith("-") and group[1:].isdigit()):
            return show(uid, "Отправьте /bindvip@FaustShop_agent в VIP-группу.")
        member = api("getChatMember", chat_id=int(group), user_id=api("getMe")["id"])
        if not member.get("can_invite_users"):
            return show(uid, "Дайте боту право приглашать участников.")
        with db:
            db.execute("UPDATE products SET active=0 WHERE file=?", (VIP,))
            pid = db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)",
                             ("Phantom(root)", 0, VIP)).lastrowid
        return show(uid, f"Phantom(root) опубликован. Скрыть /hide {pid}")
    if uid == admin and cmd.startswith("/hide "):
        with db:
            db.execute("UPDATE products SET active=0 WHERE id=?", (cmd[6:],))
        return show(uid, "Каталог обновлён.", [back])
    if uid == admin and cmd.startswith(("allow:", "deny:")):
        action, rid = cmd.split(":", 1)
        row = db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if not row:
            return show(uid, "Заявка уже обработана.")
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
            send(buyer, "Заявка на VIP-доступ отклонена.", [back], icon=CROSS)
        return show(uid, "Заявка одобрена." if action == "allow" else "Заявка отклонена.",
                    icon=CHECK if action == "allow" else CROSS)
    if uid == admin and cmd.startswith("/keys "):
        keys = cmd[6:].split()
        if not keys or any(len(k) > 128 for k in keys):
            return show(uid, "Укажите ключи через пробел, до 128 символов каждый.")
        with db:
            added = db.executemany("INSERT OR IGNORE INTO stock(code) VALUES(?)",
                                   [(k,) for k in keys]).rowcount
        return show(uid, f"Добавлено ключей · {added}\nДоступно · {available(db)}",
                    [button("Открыть каталог", "/catalog")])
    if cmd.startswith("crypto:") and any(os.getenv(k) for k in CRYPTO.values()):
        return crypto_order(db, uid, cmd, show)
    if cmd == "/catalog":
        return show(uid, "FaustShop · Каталог",
                    [button("🎮 "+c["title"],f"cat:{c['id']}") for c in db.execute("SELECT * FROM categories WHERE visible")]+[back], icon=CATALOG)
    if re.fullmatch("cat:[0-9]{1,16}",cmd) or cmd in ("/oxide", "/access") or cmd.startswith(("qty:", "item:", "pay:", "adjust:")):
        expire_holds(db)
        item = db.execute("SELECT * FROM products WHERE file=? AND active=1", (VIP,)).fetchone()
        preview = not item and not db.execute("SELECT 1 FROM products WHERE file=?", (VIP,)).fetchone()
        visible = item or (preview and db.execute("SELECT 1 FROM stock WHERE request IS NULL OR request IN (SELECT -id FROM invoices WHERE charge IS NULL)").fetchone())
        if cmd == "/oxide" or cmd.startswith("cat:"):
            category = 1 if cmd == "/oxide" else int(cmd.split(":")[1])
            items = db.execute("SELECT * FROM catalog WHERE category=?",(category,)).fetchall()
            rows = [button(f"🔑 {mg.title(db,d)} · {stock_label(db,d)}", f"qty:{d}:1")
                    for d in (v["id"] for v in items)] if visible else []
            return show(uid, items[0]["title"]+" · Выберите товар" if rows else "Каталог пока пуст.",
                        rows + [button("← Назад", "/catalog")], icon=("🎮", NEWS["🎮"]) if rows else None)
        if cmd == "/access":
            cmd = "qty:1:1"
        edit_id = m.get("message_id") if cb else None

        def card(text, rows):
            return show(uid, text, rows)

        parts = cmd.split(":")
        if edit_id and len(parts) == 4 and parts[0] == "adjust" and re.fullmatch("[0-9]{1,2}", parts[2]) and parts[3] in ("-1","0","1"):
            current = card_counts.get((uid,edit_id),int(parts[2]))
            parts = ["qty", parts[1], str(current + int(parts[3]))]
        if not visible or len(parts)<3 or not mg.active(db,parts[1]) or not re.fullmatch("[0-9]{1,2}",parts[2]):
            return card("Обновите каталог.", [button("Обновить", "/oxide")])
        days, qty = map(int, parts[1:3])
        cents = price(db,days)
        stock = available(db,days)
        refresh = [button("Обновить", f"qty:{days}:1"), button("← Назад", f"cat:{mg.variant(db,days)['category']}")]
        if not stock:
            watching = db.execute("SELECT 1 FROM watchers WHERE buyer=? AND days=?", (uid,days)).fetchone()
            refresh.insert(0,button("Отключить уведомление",f"unwatch:{days}") if watching else
                           button("🔔 Сообщить о поступлении",f"watch:{days}"))
            reserved = held(db,days)
            if reserved:
                if any(os.getenv(k) for k in CRYPTO.values()):
                    import web
                    web.init(db)
                    if db.execute("""SELECT 1 FROM web_orders JOIN invoices USING(id)
                                     WHERE state='pending' AND buyer=? AND days=?""",(uid,days)).fetchone():
                        refresh.insert(0,button("Открыть мой счёт","crypto:pending","success"))
                return card(f"💎 {mg.title(db,days)}\nОстаток · {reserved} шт."
                            "\nВсе ключи зарезервированы до оплаты или закрытия счёта.", refresh)
            return card(f"💎 {mg.title(db,days)}\n🔴 Ключи закончились.", refresh)
        unit = stars(cents)
        vip = bool(vip_chat(db))
        detail = "Ключи и VIP-группа" if vip else "Только ключи, без VIP-группы"
        if parts[0] not in ("pay","qty"):
            return card("Обновите карточку товара.", refresh)
        if preview:
            with db:
                db.execute("INSERT INTO products(title,price,file) VALUES(?,?,?)", ("Phantom(Root)",0,VIP))
        qty = max(1, min(qty, stock, 10))
        controls = [button(label, f"adjust:{days}:{qty}:{n-qty}")[0] for label,n in
                    (("−",qty-1),(f"{qty} шт.",qty),("+",qty+1))]
        methods = []
        try:
            link = invoice(db,uid,days,qty,unit*qty,vip)
            methods.append([{"text":"Telegram Stars", "icon_custom_emoji_id":NEWS["⭐"], "url":link, "style":"primary"}])
        except OSError:
            pass
        providers = [name for name,key in CRYPTO.items() if os.getenv(key)]
        for name in providers:
            methods.append([{"text":name, "style":"primary",
                             "icon_custom_emoji_id":NEWS["💎"],
                             "callback_data":f"crypto:{name}:{days}:{qty}:{cents}:{int(vip)}"}])
        if not methods:
            return card("Не удалось открыть оплату. Обновите карточку.", refresh)
        def cost(count):
            return " или ".join(([f"{unit*count} ⭐"] if len(methods)>len(providers) else []) +
                               ([f"{cents*count/100:.2f} USDT"] if providers else []))
        result = card(f"💎 {mg.title(db,days)}\n🎮 {mg.variant(db,days)['title']}\n\n💵 За ключ · {cost(1)}\n🟢 В наличии · {stock_label(db,days)}\n\n📊 Итого · {cost(qty)}\n{detail}\n\nВыберите способ оплаты ниже 👇",
                    [controls, *methods, button("← Назад", f"cat:{mg.variant(db,days)['category']}")])
        if edit_id:
            card_counts[(uid,edit_id)] = qty
            if len(card_counts) > 2048:
                card_counts.pop(next(iter(card_counts)))
        return result
    if cmd.startswith("order:"):
        sale = db.execute("SELECT * FROM sales WHERE buyer=? AND rowid=? AND refunded=0",
                          (uid, cmd[6:])).fetchone()
        if sale:
            return deliver(db, uid, sale["charge"], product(db, f"item:{sale['product']}"))
        return show(uid, "Покупка не найдена.", [back])
    if cmd.startswith("get:"):
        sale = db.execute("SELECT * FROM sales WHERE buyer=? AND product=? AND refunded=0",
                          (uid, cmd[4:])).fetchone()
        if sale:
            return deliver(db, uid, sale["charge"], product(db, "item:"+cmd[4:]))
        return show(uid, "Покупка не найдена. /paysupport")
    if cmd == "/orders":
        rows = db.execute("""SELECT sales.rowid AS num,coalesce(v.name||' · '||v.term,products.title) title FROM products JOIN sales ON product=products.id
                             LEFT JOIN invoices i USING(charge) LEFT JOIN variants v ON v.id=i.days WHERE sales.buyer=? AND refunded=0 ORDER BY num DESC""", (uid,))
        buttons = [button(f"№{r['num']} · {r['title']}", f"order:{r['num']}") for r in rows]
        if any(os.getenv(k) for k in CRYPTO.values()):
            import web
            web.init(db)
            if db.execute("SELECT 1 FROM web_orders JOIN invoices USING(id) WHERE state='pending' AND buyer=?", (uid,)).fetchone():
                buttons.insert(0,button("Открыть текущий счёт","crypto:pending"))
        return show(uid, "Мои покупки" if buttons else "Покупок пока нет.", buttons+[button("← Профиль", "/profile")], icon=("🛍", NEWS["🛍"]))
    rows = [button("🖥 Каталог", "/catalog"), button("☺️ Профиль", "/profile", "success")]
    show(uid, "Добро пожаловать в FaustShop!\n\nЗдесь ты можешь приобрести ключи для платного софта.", rows, icon=("🛍", NEWS["🛍"]))


if __name__ == "__main__":
    admin = int(os.getenv("ADMIN_ID") or Path(__file__).with_name(".env.admin").read_text().strip())
    if not os.getenv("BOT_TOKEN") or not os.getenv("SUPPORT"):
        raise SystemExit("Задайте BOT_TOKEN и SUPPORT")
    try:
        commands = [
            {"command": "catalog", "description": "Каталог"},
            {"command": "profile", "description": "Профиль"},
            {"command": "start", "description": "Главное меню"}]
        for scope in ({"type": "default"}, {"type": "all_private_chats"}):
            api("setMyCommands", scope=scope, commands=commands)
        menu = {"type": "commands"}
        api("setChatMenuButton", menu_button=menu)
        if admin:
            api("setMyCommands", scope={"type": "chat", "chat_id": admin},
                commands=commands + [{"command": "admin", "description": "Админ-панель"}])
            api("setChatMenuButton", chat_id=admin, menu_button=menu)
            print("Меню Telegram", api("getChatMenuButton", chat_id=admin)["type"], flush=True)
        print("Команды Telegram обновлены", flush=True)
    except OSError:
        print("Не удалось обновить команды", flush=True)
    db = open_store("shop.db")
    if any(os.getenv(k) for k in CRYPTO.values()):
        import web
        import threading
        web.init(db)
        if os.getenv("EXTERNAL_PAYMENT_WORKER") != "1":
            threading.Thread(target=web.poll, daemon=True).start()
        print("USDT enabled", flush=True)
    import threading
    threading.Thread(target=stock_worker, args=(admin,), daemon=True).start()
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
