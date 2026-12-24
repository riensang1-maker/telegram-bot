import re
from decimal import Decimal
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
    CREATE TABLE IF NOT EXISTS cursor_state(id INTEGER PRIMARY KEY, offset INTEGER);
    """)
    if "days" not in {r["name"] for r in db.execute("PRAGMA table_info(stock)")}:
        db.execute("ALTER TABLE stock ADD COLUMN days INTEGER NOT NULL DEFAULT 1")
    return db


CATALOG = ("🖥", "5282843764451195532")
NAME_ICON = ("🥺", "5197545864276495943")
CHECK = ("✔️", "5206607081334906820")
CROSS = ("❌", "5210952531676504517")
SUPPORT_ICON = ("☺️", "5440739140347907722")


# Selected from Telegram's NewsEmoji sticker set.
NEWS = {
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


def send(chat, text, buttons=None, *, icon=None, edit=None):
    def display(**options):
        if edit:
            return api("editMessageText", chat_id=chat, message_id=edit, text=text, **options)
        return api("sendMessage", chat_id=chat, text=text, **options)

    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    if icon:
        emoji, custom_id = icon
        text = f"{emoji} {text}"
        entity = {"type": "custom_emoji", "offset": 0,
                  "length": len(emoji.encode("utf-16-le")) // 2,
                  "custom_emoji_id": custom_id}
        extra["entities"] = [entity]
    elif text.startswith("💎 Phantom(Root)"):
        extra["entities"] = list(line_icons(text))
    styled = any("icon_custom_emoji_id" in key for row in buttons or [] for key in row)
    try:
        return display(**extra)
    except urllib.error.HTTPError as error:
        if error.code != 400 or not ("entities" in extra or styled):
            raise
    extra.pop("entities", None)
    if styled:
        plain = [[key.copy() for key in row] for row in buttons]
        for row in plain:
            for key in row:
                custom = key.pop("icon_custom_emoji_id", None)
                if custom:
                    emoji = FALLBACK.get(custom, "•")
                    key["text"] = f"{emoji} {key['text']}"
        extra["reply_markup"] = {"inline_keyboard": plain}
    return display(**extra)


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


def price(db, days):
    return db.execute("SELECT cents FROM rates WHERE days=?", (days,)).fetchone()[0]


def total(cents, qty=1):
    return f"${cents * qty / 100:.2f} / {((cents * 462 + 50) // 100) * qty} ₸"


def panel(db, admin, cmd, message, callback, show):
    back = [button("← В панель", "/admin")]
    def state(value):
        with db:
            db.execute("REPLACE INTO flow VALUES(?,?)", (admin, value))

    pending = db.execute("SELECT step FROM flow WHERE owner=?", (admin,)).fetchone()
    step = pending[0] if pending else ""
    if cmd in ("/admin", PANEL):
        state("")
        rows = []
        for days, label in TERMS.items():
            rows.append(button(f"{label} · {total(price(db,days))} · {available(db,days)} шт.", f"manage:{days}"))
        rows += [button("📣 Переслать клиентам", "broadcast"), button("Опубликовать товар", "/vip"),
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
        buyers = db.execute("SELECT DISTINCT buyer FROM sales WHERE refunded=0 AND buyer<>?", (admin,))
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
    if callback and cmd.startswith(("manage:", "add:", "remove:", "price:")):
        action, value = cmd.split(":", 1)
        if value not in ("1","7"):
            return show(admin, "Неверный срок.", back)
        days = int(value)
        if action == "manage":
            state("")
            return show(admin, f"Phantom(Root) · {TERMS[days]}\nЦена · {total(price(db,days))}\nСвободно · {available(db,days)}",
                        [button("➕ Пополнить ключи", f"add:{days}", "success"),
                         button("Удалить ключи", f"remove:{days}", "danger"),
                         button("Изменить цену", f"price:{days}")] + back)
        state(cmd)
        prompts = {"add":"Пришлите ключи через пробел или с новой строки.",
                   "remove":"Пришлите точные значения свободных ключей для удаления.",
                   "price":"Введите цену в USD, например 3.50. Тенге пересчитываются автоматически."}
        return show(admin, TERMS[days] + "\n" + prompts[action], back)
    if callback or not step or step.startswith("publish:"):
        return False
    if step == "broadcast":
        mid = message["message_id"]
        state("")
        api("forwardMessage", chat_id=admin, from_chat_id=admin, message_id=mid)
        state(f"publish:{mid}")
        count = db.execute("SELECT count(DISTINCT buyer) FROM sales WHERE refunded=0 AND buyer<>?", (admin,)).fetchone()[0]
        return show(admin, f"Переслать покупателям? Получателей · {count}. Пересылка может показать автора.",
                    [button("Подтвердить отправку", f"publish:{mid}", "success")] + back)
    action, days = step.split(":")
    days = int(days)
    if action == "price":
        value = cmd.strip().replace(",", ".")
        if not re.fullmatch(r"[0-9]{1,5}(?:[.][0-9]{1,2})?", value) or not Decimal(value):
            return show(admin, "Нужна положительная цена с точностью до цента.", back)
        cents = int(Decimal(value)*100)
        with db:
            db.execute("UPDATE rates SET cents=? WHERE days=?", (cents,days))
        result = "Цена · " + total(cents)
    else:
        keys = cmd.split()
        if not keys or any(len(k)>128 for k in keys):
            return show(admin, "Введите ключи до 128 символов каждый.", back)
        sql = ("INSERT OR IGNORE INTO stock(code,days) VALUES(?,?)" if action=="add" else
               "DELETE FROM stock WHERE code=? AND days=? AND request IS NULL")
        with db:
            changed = db.executemany(sql, [(k,days) for k in keys]).rowcount
        result = ("Добавлено" if action=="add" else "Удалено") + f" · {changed}"
    state("")
    return show(admin, f"{TERMS[days]} · {result}\nСвободно · {available(db,days)}", back)


def owns_vip(db, uid):
    return db.execute("""SELECT 1 FROM sales JOIN products ON product=id
                         WHERE buyer=? AND file=? AND refunded=0""", (uid, VIP)).fetchone() is not None


def deliver(db, buyer, charge, item):
    if item["file"] == VIP:
        invite = api("createChatInviteLink", chat_id=int(os.environ["VIP_CHAT_ID"]),
                     creates_join_request=True, expire_date=int(time.time()) + 3600)
        codes = []
        if charge.startswith("manual:"):
            entries = db.execute("SELECT code,days FROM stock WHERE request=?", (charge[7:],)).fetchall()
            codes = [r["code"] for r in entries]
        title = f"🔑 Phantom(Root) · {TERMS[entries[0][1]]}\n" + "\n".join(codes) if codes else "Phantom(Root) · VIP"
        send(buyer, title + "\n\nВступите с этого аккаунта. Ссылка действует час. Повторная выдача в /orders.",
             [[{"text": "Вступить в VIP-группу", "url": invite["invite_link"], "style": "success"}],
              button("Каталог", "/catalog")])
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
    if cb and cb.get("from", {}).get("id", uid) != uid:
        return
    if cmd.startswith("/start "):
        cmd = "/start"
    if not cb and cmd in ("/start", "/catalog", "/profile") and m.get("message_id"):
        try:
            api("deleteMessage", chat_id=uid, message_id=m["message_id"])
        except urllib.error.HTTPError:
            pass

    def screen(chat, text, buttons=None, *, icon=None):
        # Preserve delivered keys and their invite links.
        protected = any("url" in key and "VIP" in key.get("text", "")
                        for row in m.get("reply_markup", {}).get("inline_keyboard", []) for key in row)
        mid = m.get("message_id") if cb and not protected else None
        return send(chat, text, buttons, icon=icon, edit=mid)

    if uid == admin and panel(db, admin, cmd, m, bool(cb), screen) is not False:
        return
    if cmd == DIRECTION:
        cmd = "/catalog"
    if cmd == "/id":
        return send(uid, str(uid))
    back = button("← Главное меню", "/start")
    if cmd == "/paysupport":
        return screen(uid, "Помощь\n\nВыберите Phantom(root) в каталоге и оставьте заявку. После одобрения откройте ссылку с этого аккаунта.\n\nПоддержка " + os.environ["SUPPORT"], [button("← Профиль", "/profile")], icon=SUPPORT_ICON)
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
        return screen(uid, f"FaustShop · Профиль\n\nИмя · {name}\nTelegram ID · {uid}\nVIP · {status}",
                      rows + [back], icon=NAME_ICON)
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
            send(buyer, "Заявка на VIP-доступ отклонена.", [back], icon=CROSS)
        return send(uid, "Заявка одобрена." if action == "allow" else "Заявка отклонена.",
                    icon=CHECK if action == "allow" else CROSS)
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
        return screen(uid, "FaustShop · Каталог",
                    [button("🎮 Oxide Survival Island", "/oxide"), back], icon=CATALOG)
    if cmd in ("/oxide", "/access") or cmd.startswith(("qty:", "item:")):
        item = db.execute("SELECT * FROM products WHERE file=? AND active=1", (VIP,)).fetchone()
        preview = not item and not db.execute("SELECT 1 FROM products WHERE file=?", (VIP,)).fetchone()
        visible = item or (preview and any(available(db,d) for d in TERMS))
        if cmd == "/oxide":
            rows = [button(f"🔑 Phantom(Root) · {label} · ${price(db,d)/100:.2f} · {available(db,d)} шт.",
                           f"qty:{d}:1") for d,label in TERMS.items()] if visible else []
            return screen(uid, "Oxide Survival Island · Выберите товар" if rows else "Каталог пока пуст.",
                        rows + [button("← Назад", "/catalog")])
        if cmd == "/access":
            cmd = "qty:1:1"
        parts = cmd.split(":")
        if not visible or len(parts)<3 or parts[1] not in ("1","7") or not re.fullmatch("[0-9]{1,2}",parts[2]):
            return screen(uid, "Обновите каталог.", [button("Обновить", "/oxide")])
        days, qty = map(int, parts[1:3])
        cents = price(db,days)
        stock = available(db,days)
        refresh = [button("Обновить", f"qty:{days}:1"), button("← Назад", "/oxide")]
        if not stock:
            return screen(uid, f"💎 Phantom(Root) · {TERMS[days]}\n🔴 Ключи закончились.", refresh)
        if not item or not os.getenv("VIP_CHAT_ID"):
            return screen(uid, f"💎 Phantom(Root) · {TERMS[days]}\n🎮 Oxide Survival Island\n\n💵 За ключ · {total(cents)}\n🟢 В наличии · {stock} шт.\n\n🔒 Приём заявок пока закрыт.",
                          [button("Помощь", "/paysupport"), button("← Назад", "/oxide")])
        if parts[0] == "qty":
            qty = max(1, min(qty, stock, 10))
            controls = [button(label, f"qty:{days}:{n}")[0] for label,n in
                        (("−",qty-1),(f"{qty} шт.",qty),("+",qty+1))]
            return screen(uid, f"💎 Phantom(Root) · {TERMS[days]}\n🎮 Oxide Survival Island\n\n💵 За ключ · {total(cents)}\n🟢 В наличии · {stock} шт.\n\n📊 Итого · {total(cents,qty)}\nКлючи и вход в VIP-группу после одобрения. Оплата в боте отключена.",
                        [controls, button("Оставить заявку", f"item:{days}:{qty}:{item['id']}:{cents}", "success"),
                         button("← Назад", "/oxide")])
        if parts[3:] != [str(item["id"]), str(cents)] or not 1 <= qty <= 10:
            return screen(uid, "Обновите карточку товара.", refresh)
        if db.execute("SELECT 1 FROM requests WHERE buyer=?", (uid,)).fetchone():
            return send(uid, "Заявка уже на рассмотрении.", [back])
        with db:
            rid = db.execute("INSERT INTO requests(buyer,product) VALUES(?,?)", (uid,item["id"])).lastrowid
            reserved = db.execute("""UPDATE stock SET request=? WHERE rowid IN
                (SELECT rowid FROM stock WHERE request IS NULL AND days=? LIMIT ?)""", (rid, days, qty)).rowcount
            if reserved != qty:
                db.rollback()
                return send(uid, "Недостаточно ключей.", refresh)
            send(admin, f"Phantom(Root) · {TERMS[days]} · заявка №{rid}\nTelegram ID · {uid}\n{qty} шт. · {total(cents,qty)}",
                 [button("Выдать ключи и VIP", f"allow:{rid}", "success"), button("Отклонить", f"deny:{rid}", "danger")])
        return send(uid, f"Заявка №{rid} отправлена · {qty} шт. · {total(cents,qty)}", [back], icon=CHECK)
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
        return screen(uid, "Мои покупки" if buttons else "Покупок пока нет.", buttons+[button("← Профиль", "/profile")], icon=("🛍", NEWS["🛍"]))
    rows = [button("🖥 Каталог", "/catalog"), button("☺️ Профиль", "/profile", "success")]
    screen(uid, "Добро пожаловать в FaustShop!\n\nЗдесь ты можешь приобрести ключи для платного софта.", rows, icon=("🛍", NEWS["🛍"]))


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
            api("setChatMenuButton", chat_id=admin, menu_button=menu)
            print("Меню Telegram", api("getChatMenuButton", chat_id=admin)["type"], flush=True)
        print("Команды Telegram обновлены", flush=True)
    except OSError:
        print("Не удалось обновить команды", flush=True)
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
