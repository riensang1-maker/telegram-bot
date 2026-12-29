import { telegram } from "./fulfillment.mjs";

const btn = (text,callback_data) => [{text,callback_data}];
const back = btn("← В панель","/admin");

const amountToCents = value => {
  const match = /^(\d{1,5})(?:[.,](\d{1,2}))?$/.exec(value);
  return match ? Number(match[1])*100 + Number((match[2] ?? "").padEnd(2,"0")) : 0;
};

async function keyTag(code) {
  const hash = await crypto.subtle.digest("SHA-256",new TextEncoder().encode(code));
  return Array.from(new Uint8Array(hash).slice(0,8), x=>x.toString(16).padStart(2,"0")).join("");
}

export async function adminPanel(env, owner, command, message, callback) {
  if (owner !== Number(env.ADMIN_ID)) return false;
  const db = env.DB;
  const reply = async (text,rows=[back]) => {
    const options = {chat_id:owner,text,reply_markup:{inline_keyboard:rows}};
    if (callback && !message.photo && !message.video && !message.animation) {
      try {
        await telegram(env,"editMessageText",{...options,message_id:message.message_id});
        return true;
      } catch {
        // The originating message can be too old to edit.
      }
    }
    await telegram(env,"sendMessage",options);
    return true;
  };
  const setFlow = step => db.prepare("REPLACE INTO flow VALUES(?,?)").bind(owner,step).run();
  const clearFlow = () => db.prepare("DELETE FROM flow WHERE owner=?").bind(owner).run();
  if (command === "/admin") {
    await clearFlow();
    const {results}=await db.prepare(`SELECT v.id,v.name,v.term,r.cents,
      (SELECT count(*) FROM stock WHERE days=v.id AND request IS NULL) AS free
      FROM variants v JOIN rates r ON r.days=v.id WHERE v.id IN (1,7,8) ORDER BY v.id`).all();
    return reply("⚙️ FaustShop · Управление\nВыбери товар для управления ключами и ценой.",[
      ...results.map(v=>btn(`${v.name} · ${v.term} · ${Math.max(1,Math.floor((v.cents*55+35)/70))} ⭐ · ${v.free} шт.`,`admin:item:${v.id}`)),
      btn("🔑 Создать ключ","mint:1"),btn("Категории и товары","admin:cats"),btn("Все заказы","admin:orders:0"),
      btn("Чёрный список","admin:blocked"),btn("Статистика","admin:stats:1"),btn("Переслать клиентам","admin:broadcast"),btn("← Главное меню","/start"),
    ]);
  }
  if (!callback && command.startsWith("/")) {
    await clearFlow();
    return false;
  }
  if (callback && command.startsWith("admin:")) {
    const [,action,idRaw,extra,tag] = command.split(":");
    const id = /^\d{1,15}$/.test(idRaw ?? "") ? Number(idRaw) : 0;
    const prior=await db.prepare("SELECT step FROM flow WHERE owner=?").bind(owner).first();
    await clearFlow();
    if (action==="stats") {
      const periods=[["1","24 часа"],["7","7 дней"],["30","30 дней"],["all","Всё время"]];
      const period=periods.find(([key])=>key===idRaw) ?? periods[0];
      const since=period[0]==="all"?0:Math.floor(Date.now()/1000)-Number(period[0])*86400;
      const totals=await db.prepare(`SELECT count(*) AS orders,coalesce(sum(i.qty),0) AS keys,
        coalesce(sum(s.delivered=0),0) AS waiting,
        coalesce(sum(CASE WHEN i.payload LIKE 'fs:%' THEN i.amount ELSE 0 END),0) AS stars,
        coalesce(sum(CASE WHEN i.payload LIKE 'web:%' THEN i.amount ELSE 0 END),0) AS cents
        FROM sales s JOIN invoices i ON i.charge=s.charge LEFT JOIN sale_times t ON t.charge=s.charge
        WHERE s.refunded=0 AND coalesce(t.paid_at,0)>=?`).bind(since).first();
      const buttons=periods.map(([key,label])=>btn(label,`admin:stats:${key}`)[0]);
      return reply(`📊 Продажи · ${period[1]}\n\nОплачено заказов · ${totals.orders}\nКлючей · ${totals.keys}\nОжидают выдачи · ${totals.waiting}\n\nСумма до комиссий\n⭐ ${totals.stars} Stars\n💵 ${(totals.cents/100).toFixed(2)} USDT`,
        [buttons.slice(0,2),buttons.slice(2),back]);
    }
    if (action==="broadcast") {
      await setFlow("broadcast");
      return reply("Отправь сообщение для пересылки покупателям. Бот попросит подтверждение.");
    }
    if (action==="confirmcast") {
      if (!id || prior?.step!==`confirmcast:${id}`) return reply("Подтверждение устарело.");
      const start=message.date ?? Math.floor(Date.now()/1000);
      const batch=await db.batch([
        db.prepare("INSERT OR IGNORE INTO broadcast_jobs(message,owner,created) VALUES(?,?,?)").bind(id,owner,start),
        db.prepare(`INSERT OR IGNORE INTO broadcast_recipients(message,buyer)
          SELECT ?,buyer FROM sales WHERE buyer<>? AND refunded=0 AND buyer NOT IN(SELECT uid FROM blocked)`).bind(id,owner),
      ]);
      return reply(`Пересылка поставлена в очередь · ${batch[1].meta.changes} получателей.`);
    }
    if (action==="cats") {
      const {results} = await db.prepare("SELECT * FROM categories ORDER BY id LIMIT 60").all();
      return reply("Категории",[
        ...results.map(row=>btn((row.visible?"":"Скрыта · ")+row.title,`admin:cat:${row.id}`)),
        btn("＋ Категория","admin:newcat"),back,
      ]);
    }
    if (action==="newcat" || action==="block" || action==="unblock") {
      await setFlow(action);
      return reply(action==="newcat"?"Отправь название категории.":"Отправь Telegram ID пользователя.");
    }
    if (action==="blocked") {
      const {results} = await db.prepare("SELECT uid FROM blocked ORDER BY uid LIMIT 50").all();
      return reply("Чёрный список\n\n"+(results.map(r=>r.uid).join("\n") || "Пусто"),[
        btn("Заблокировать","admin:block"),btn("Разблокировать","admin:unblock"),back,
      ]);
    }
    if (action==="orders") {
      const {results} = await db.prepare(`SELECT s.rowid AS number,s.buyer,s.refunded,s.delivered,v.name,v.term,i.amount,i.payload,w.provider
        FROM sales s LEFT JOIN invoices i ON i.charge=s.charge LEFT JOIN variants v ON v.id=i.days
        LEFT JOIN web_orders w ON w.id=i.id
        ORDER BY s.rowid DESC LIMIT 6 OFFSET ?`).bind(id).all();
      const rows = [];
      if (id>0) rows.push(btn("← Предыдущие",`admin:orders:${id-5}`));
      if (results.length>5) rows.push(btn("Следующие →",`admin:orders:${id+5}`));
      const lines = results.slice(0,5).map(row=>{
        const state = row.refunded ? "Возврат" : row.delivered ? "Выдан" : "Ожидает выдачи";
        let payment = "Способ оплаты не записан";
        if (row.payload?.startsWith("fs:")) payment = `${row.amount} ⭐ Telegram Stars`;
        if (row.payload?.startsWith("web:")) {
          payment = `${(row.amount/100).toFixed(2)} USDT` + (row.provider ? ` · ${row.provider}` : "");
        }
        return `№${row.number} · ${row.buyer} · ${row.name ?? ""} ${row.term ?? ""}\n${payment} · ${state}`;
      });
      return reply("Заказы\n\n"+(lines.join("\n\n") || "Пусто"),[...rows,back]);
    }
    if (["cat","newitem","catname","catvis"].includes(action)) {
      const category = await db.prepare("SELECT * FROM categories WHERE id=?").bind(id).first();
      if (!category) return reply("Категория недоступна.");
      if (action==="newitem" || action==="catname") {
        await setFlow(`${action}:${id}`);
        return reply(action==="newitem"?"Отправь название | срок | цену в USDT":"Отправь новое название.");
      }
      if (action==="catvis") await db.prepare("UPDATE categories SET visible=1-visible WHERE id=?").bind(id).run();
      const {results}=await db.prepare("SELECT * FROM variants WHERE category=? ORDER BY id LIMIT 60").bind(id).all();
      return reply(category.title,[
        ...results.map(v=>btn(`${v.visible?"":"Скрыт · "}${v.name} · ${v.term}`,`admin:item:${v.id}`)),
        btn("＋ Товар",`admin:newitem:${id}`),btn("Переименовать",`admin:catname:${id}`),
        btn("Изменить видимость",`admin:catvis:${id}`),btn("← Категории","admin:cats"),
      ]);
    }
    const variant=await db.prepare("SELECT v.*,r.cents FROM variants v JOIN rates r ON r.days=v.id WHERE v.id=?").bind(id).first();
    if (!variant) return reply("Товар недоступен.");
    if (["add","price","edit"].includes(action)) {
      await setFlow(`${action}:${id}`);
      const prompts={add:"Пришли ключи. Каждый ключ с новой строки.",price:"Отправь цену в USDT.",edit:"Отправь название | срок"};
      return reply(prompts[action],[btn("← К товару",`admin:item:${id}`)]);
    }
    if (action==="itemvis") await db.prepare("UPDATE variants SET visible=1-visible WHERE id=?").bind(id).run();
    if (["remove","pick","delete"].includes(action)) {
      if (action!=="remove") {
        const key=await db.prepare("SELECT code FROM stock WHERE rowid=? AND days=? AND request IS NULL").bind(extra,id).first();
        if (!key || await keyTag(key.code)!==tag) return reply("Ключ уже недоступен.",[btn("← К списку",`admin:remove:${id}`)]);
        if (action==="pick") return reply(`Удалить ключ?\n\n${key.code}`,[
          btn("Подтвердить удаление",`admin:delete:${id}:${extra}:${tag}`),btn("← Отмена",`admin:remove:${id}`),
        ]);
        await db.prepare("DELETE FROM stock WHERE rowid=? AND days=? AND code=? AND request IS NULL")
          .bind(extra,id,key.code).run();
      }
      const offset=action==="remove" && /^\d{1,8}$/.test(extra ?? "")?Number(extra):0;
      const {results}=await db.prepare("SELECT rowid,code FROM stock WHERE days=? AND request IS NULL ORDER BY rowid LIMIT 6 OFFSET ?")
        .bind(id,offset).all();
      const rows=[];
      for (const key of results.slice(0,5)) rows.push(btn(key.code.length>26?key.code.slice(0,12)+"…"+key.code.slice(-10):key.code,
        `admin:pick:${id}:${key.rowid}:${await keyTag(key.code)}`));
      if (offset>0) rows.push(btn("← Предыдущие",`admin:remove:${id}:${offset-5}`));
      if (results.length>5) rows.push(btn("Следующие →",`admin:remove:${id}:${offset+5}`));
      return reply(results.length?"Выбери свободный ключ.":"Свободных ключей нет.",[...rows,btn("← К товару",`admin:item:${id}`)]);
    }
    const available=await db.prepare("SELECT count(*) AS n FROM stock WHERE days=? AND request IS NULL").bind(id).first();
    return reply(`${variant.name} · ${variant.term}\nСвободно · ${available.n}\nЦена · ${(variant.cents/100).toFixed(2)} USDT`,[
      btn("Пополнить ключи",`admin:add:${id}`),btn("Удалить ключи",`admin:remove:${id}`),
      btn("Изменить цену",`admin:price:${id}`),btn("Название и срок",`admin:edit:${id}`),
      btn("Изменить видимость",`admin:itemvis:${id}`),btn("← Категория",`admin:cat:${variant.category}`),
    ]);
  }
  if (callback) return false;
  const flow = await db.prepare("SELECT step FROM flow WHERE owner=?").bind(owner).first();
  if (!flow?.step) return false;
  const [action,value] = flow.step.split(":");
  const id=Number(value);
  if (action==="broadcast") {
    if (!message.message_id) return reply("Не удалось определить сообщение.");
    await setFlow(`confirmcast:${message.message_id}`);
    return reply("Переслать это сообщение покупателям?",[btn("Подтвердить пересылку",`admin:confirmcast:${message.message_id}`),back]);
  }
  const parts=command.split("|").map(p=>p.trim());
  const validNames=parts.every(p=>p.length>=1 && p.length<=30 && !/[\r\n]/.test(p));
  let next="admin:cats";
  if (action==="add") {
    const keys=[...new Set(command.split(/\r?\n/).map(key=>key.trim()).filter(Boolean))];
    if (!keys.length || keys.length>90 || keys.some(key=>key.length>128)) return reply("Отправь до 90 ключей, до 128 символов каждый.");
    const results=await db.batch(keys.map(key=>db.prepare("INSERT OR IGNORE INTO stock(code,days) VALUES(?,?)").bind(key,id)));
    return reply(`Добавлено · ${results.reduce((n,r)=>n+r.meta.changes,0)}. Можно отправить ещё.`,[btn("Готово",`admin:item:${id}`)]);
  }
  if (["block","unblock"].includes(action)) {
    const uid=Number(command);
    if (!/^\d{1,15}$/.test(command) || uid===owner || uid===0) return reply("Нужен Telegram ID покупателя.");
    await db.prepare(action==="block"?"INSERT OR IGNORE INTO blocked VALUES(?)":"DELETE FROM blocked WHERE uid=?").bind(uid).run();
    next="admin:blocked";
  } else if (action==="price") {
    const cents=amountToCents(command);
    if (!cents) return reply("Отправь положительную цену в USDT.");
    await db.prepare("UPDATE rates SET cents=? WHERE days=?").bind(cents,id).run();
    next=`admin:item:${id}`;
  } else if (action==="newitem" && parts.length===3 && validNames && amountToCents(parts[2])) {
    const cents=amountToCents(parts[2]);
    await db.batch([
      db.prepare("INSERT INTO variants(category,name,term) SELECT id,?,? FROM categories WHERE id=?").bind(parts[0],parts[1],id),
      db.prepare("INSERT INTO rates SELECT last_insert_rowid(),? WHERE changes()=1").bind(cents),
    ]);
    next=`admin:cat:${id}`;
  } else if (action==="edit" && parts.length===2 && validNames) {
    await db.prepare("UPDATE variants SET name=?,term=? WHERE id=?").bind(...parts,id).run();
    next=`admin:item:${id}`;
  } else if (action==="newcat" && parts.length===1 && validNames) {
    await db.prepare("INSERT INTO categories(title) VALUES(?)").bind(parts[0]).run();
  } else if (action==="catname" && parts.length===1 && validNames) {
    await db.prepare("UPDATE categories SET title=? WHERE id=?").bind(parts[0],id).run();
    next=`admin:cat:${id}`;
  } else {
    return reply("Проверь формат сообщения и попробуй ещё раз.");
  }
  await clearFlow();
  return reply("Сохранено.",[btn("Открыть",next),back]);
}
