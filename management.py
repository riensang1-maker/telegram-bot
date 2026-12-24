import re
from decimal import Decimal


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY,title TEXT,visible INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS variants(id INTEGER PRIMARY KEY,category INTEGER,name TEXT,term TEXT,visible INTEGER DEFAULT 1);
    INSERT OR IGNORE INTO categories VALUES(1,'Oxide Survival Island',1);
    INSERT OR IGNORE INTO variants VALUES(1,1,'Phantom(Root)','1 день',1),(7,1,'Phantom(Root)','7 дней',1);
    CREATE TABLE IF NOT EXISTS blocked(uid INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS notices(charge TEXT PRIMARY KEY);
    CREATE TRIGGER IF NOT EXISTS queue_notice AFTER INSERT ON sales
    BEGIN INSERT OR IGNORE INTO notices VALUES(NEW.charge); END;
    CREATE VIEW IF NOT EXISTS catalog AS SELECT v.id,v.name,v.term,v.category,c.title
      FROM variants v JOIN categories c ON c.id=v.category WHERE v.visible AND c.visible;
    """)


def blocked(db, uid):
    return bool(db.execute("SELECT 1 FROM blocked WHERE uid=?", (uid,)).fetchone())


def active(db, d):
    return str(d).isdigit() and len(str(d)) <= 18 and db.execute("SELECT 1 FROM catalog WHERE id=?", (d,)).fetchone()


def variant(db, d):
    return db.execute("SELECT v.*,c.title FROM variants v JOIN categories c ON v.category=c.id WHERE v.id=?", (d,)).fetchone()


def title(db, d):
    v = variant(db,d)
    return v['name'] + ' · ' + v['term']


ORDERS = """SELECT s.rowid num,s.*,i.amount,i.qty,i.payload,v.name,v.term,p.title,
    datetime(t.paid_at,'unixepoch') stamp FROM sales s LEFT JOIN sale_times t USING(charge)
    LEFT JOIN invoices i USING(charge) LEFT JOIN variants v ON v.id=i.days
    LEFT JOIN products p ON p.id=s.product """


def summary(r):
    amount = '—'
    if r['amount'] is not None:
        amount = (f"{r['amount']} ⭐" if r['payload'].startswith('fs:') else
                  f"{r['amount']/100:.2f} USDT · {r['charge'].split(':')[1]}")
    state = 'Возврат' if r['refunded'] else 'Выдан' if r['delivered'] else 'Ожидает выдачи'
    return (f"№{r['num']} · ID {r['buyer']} · {state}\n{r['name'] or r['title']} {r['term'] or ''} × {r['qty'] or 1}"
            f"\n{amount} · {r['stamp'] or '—'} UTC")


def notify(db, admin, send, button, icon):
    for r in db.execute(ORDERS+" JOIN notices n ON n.charge=s.charge LIMIT 10").fetchall():
        try:
            send(admin,"Новая продажа\n\n"+summary(r),[button("Все заказы","m:orders:0")],icon=icon)
        except OSError:
            return
        with db:
            db.execute("DELETE FROM notices WHERE charge=?", (r['charge'],))


def route(db, admin, cmd, step, callback, state, show, button):
    def page(text, rows=()):
        show(admin,text,list(rows)+[button("← В панель","/admin")])
        return True

    prompts = dict(category="Введите название категории", new="Название | Срок | Цена в USD\nНапример, Pro | 30 дней | 5.00",
                   rename="Введите новое название категории", edit="Название | Срок", ban="Введите Telegram ID покупателя")
    if not callback and step.startswith('m:'):
        _,action,key = step.split(':')
        fields = [s.strip() for s in cmd.split('|')]
        if not all(s and len(s)<=30 and s.isprintable() for s in fields):
            return page("До 30 символов в каждом поле. "+prompts[action])
        with db:
            if action=='ban':
                if not re.fullmatch('[1-9][0-9]{0,16}',cmd) or int(cmd)==admin:
                    return page("Нужен ID покупателя, кроме администратора.")
                db.execute("INSERT OR IGNORE INTO blocked VALUES(?)",(cmd,))
                db.execute("DELETE FROM watchers WHERE buyer=?",(cmd,))
                dest='m:list:0'
            elif action in ('category','rename') and len(fields)==1:
                if action=='category':
                    key=db.execute("INSERT INTO categories(title) VALUES(?)",fields).lastrowid
                else:
                    db.execute("UPDATE categories SET title=? WHERE id=?",(fields[0],key))
                dest=f'm:cat:{key}'
            elif action=='new' and len(fields)==3 and re.fullmatch(r'[0-9]{1,5}([.,][0-9]{1,2})?',fields[2]) and Decimal(fields[2].replace(',','.')):
                d=db.execute("INSERT INTO variants(category,name,term) VALUES(?,?,?)",(key,*fields[:2])).lastrowid
                db.execute("INSERT INTO rates VALUES(?,?)",(d,int(Decimal(fields[2].replace(',','.'))*100)))
                dest=f'manage:{d}'
            elif action=='edit' and len(fields)==2:
                db.execute("UPDATE variants SET name=?,term=? WHERE id=?",(*fields,key))
                dest=f'manage:{key}'
            else:
                return page(prompts[action])
            db.execute("DELETE FROM flow WHERE owner=?",(admin,))
        return page("Сохранено",[button("Открыть",dest)])
    if not callback or not re.fullmatch('m:[a-z]+:[0-9]{1,17}',cmd):
        return False
    _,action,key=cmd.split(':')
    k=int(key)
    state("")
    if action in prompts:
        state(cmd)
        return page(prompts[action])
    if action=='unban':
        with db:
            db.execute("DELETE FROM blocked WHERE uid=?",(k,))
        action,k='list',0
    if action in ('orders','list'):
        orders=action=='orders'
        n=4 if orders else 10
        rows=db.execute((ORDERS+" ORDER BY s.rowid DESC" if orders else "SELECT uid FROM blocked ORDER BY uid")+" LIMIT ? OFFSET ?",(n+1,k)).fetchall()
        buttons=[] if orders else [button("Заблокировать","m:ban:0")]+[button(f"Разблокировать {r[0]}",f"m:unban:{r[0]}") for r in rows[:n]]
        if k:
            buttons.append(button("← Ранее",f"m:{action}:{max(0,k-n)}"))
        if len(rows)>n:
            buttons.append(button("Дальше →",f"m:{action}:{k+n}"))
        return page(("Заказы\n\n"+"\n\n".join(map(summary,rows[:n])) if orders else "Чёрный список")+("" if rows else " · пусто"),buttons)
    if action in ('toggle','hide'):
        table='categories' if action=='toggle' else 'variants'
        with db:
            db.execute(f"UPDATE {table} SET visible=1-visible WHERE id=?",(k,))
        if action=='hide':
            k=variant(db,k)['category']
        action='cat'
    def mark(r):
        return '🟢 ' if r['visible'] else '⚪ '
    if action=='all':
        return page("Категории · ⚪ скрыто",[button(mark(r)+r['title'],f"m:cat:{r['id']}") for r in db.execute("SELECT * FROM categories")]+[button("＋ Категория","m:category:0")])
    if action=='cat':
        c=db.execute("SELECT * FROM categories WHERE id=?",(k,)).fetchone()
        return page(mark(c)+c['title'],[button(mark(r)+title(db,r['id']),f"manage:{r['id']}") for r in db.execute("SELECT * FROM variants WHERE category=?",(k,))]+[
            button("＋ Товар",f"m:new:{k}"),button("Переименовать",f"m:rename:{k}"),
            button("Скрыть категорию" if c['visible'] else "Показать категорию",f"m:toggle:{k}"),button("← Категории","m:all:0")])
    return False
