// Free Faust keys: every user creates their own key in "🔑 Мои ключи" (1 day from the first login, 1 device, HWID-bound),
// sees its term and HWID, and resets the HWID once per RESET_COOLDOWN. The license service (Worker "yisang", entrypoint Shop,
// binding LICENSES) issues the keys; the shop's paid products and their stock are not involved.
import { telegram } from "./fulfillment.mjs";

export const RESET_COOLDOWN = 86400;
const CREATE_SPACING = 60;
const button = (text, callback_data) => ({text,callback_data});
const toMenu = [button("← Меню","/start")];

const date = seconds => new Date(seconds*1000).toISOString().slice(0,16).replace("T"," ") + " UTC";
const left = seconds => seconds >= 86400 ? `${Math.floor(seconds/86400)} д. ${Math.floor(seconds%86400/3600)} ч.`
  : `${Math.floor(seconds/3600)} ч. ${Math.floor(seconds%3600/60)} мин.`;

export function describe(info, now) {
  if (!info?.found) return {status:"Сведения о ключе недоступны.", hwid:null};
  let status;
  if (info.revoked) status = "🔴 Отозван";
  else if (info.termDays) status = `⚪ Не активирован · срок ${info.termDays} д. начнётся при первом входе`;
  else if (!info.expiresAt) status = "🟢 Бессрочный";
  else if (info.expiresAt <= now) status = `🔴 Истёк ${date(info.expiresAt)}`;
  else status = `🟢 Активен до ${date(info.expiresAt)} · осталось ${left(info.expiresAt-now)}`;
  const hwid = info.devices.length
    ? `HWID · ${info.devices.map(d=>d.hwid).join(", ")} (${info.devices.length}/${info.deviceLimit})`
    : `HWID · не привязан (0/${info.deviceLimit})`;
  return {status, hwid};
}
const usable = (info, now) => info?.found && !info.revoked && (info.termDays > 0 || !info.expiresAt || info.expiresAt > now);

export async function keysMenu(env, user, notice = "") {
  const {results} = await env.DB.prepare(`SELECT rowid AS id,code FROM faust_keys WHERE owner=? AND code NOT LIKE 'pending:%'
    ORDER BY rowid DESC LIMIT 10`).bind(user).all();
  const text = "🔑 Мои ключи · Faust\n\nБесплатный ключ: 1 день с первого входа, 1 устройство (HWID)."
    + (results.length ? "" : "\nКлючей пока нет.") + (notice ? `\n\n${notice}` : "");
  return {text, rows:[...results.map(k=>[button(k.code,`key:${k.id}`)]),[button("＋ Создать ключ","newkey")],toMenu]};
}

export async function createKey(env, user, now) {
  if (!env.LICENSES) return {notice:"Выдача ключей временно недоступна."};
  if (await env.DB.prepare("SELECT 1 FROM blocked WHERE uid=?").bind(user).first()) return {notice:"Создание ключей недоступно."};
  const latest = await env.DB.prepare(`SELECT code FROM faust_keys WHERE owner=? AND code NOT LIKE 'pending:%'
    ORDER BY rowid DESC LIMIT 1`).bind(user).first();
  if (latest && usable(await env.LICENSES.info(latest.code), now)) {
    return {notice:"У тебя уже есть действующий ключ. Новый можно создать, когда он истечёт."};
  }
  // The claim row makes two quick taps produce one key.
  const pending = `pending:${crypto.randomUUID()}`;
  const claim = await env.DB.prepare(`INSERT INTO faust_keys(code,owner,created) SELECT ?,?,?
    WHERE NOT EXISTS(SELECT 1 FROM faust_keys WHERE owner=? AND created>?)`).bind(pending,user,now,user,now-CREATE_SPACING).run();
  if (claim.meta.changes !== 1) return {notice:"Подожди минуту и попробуй снова."};
  try {
    const license = await env.LICENSES.mint({days:1,devices:1,label:`Faust free · tg ${user}`});
    await env.DB.prepare("UPDATE faust_keys SET code=? WHERE code=?").bind(license.key,pending).run();
    return {id:(await env.DB.prepare("SELECT rowid AS id FROM faust_keys WHERE code=?").bind(license.key).first()).id};
  } catch (error) {
    await env.DB.prepare("DELETE FROM faust_keys WHERE code=?").bind(pending).run();
    throw error;
  }
}

export async function keyCard(env, user, id, notice = "") {
  const key = await env.DB.prepare(`SELECT code FROM faust_keys WHERE rowid=? AND owner=? AND code NOT LIKE 'pending:%'`).bind(id,user).first();
  if (!key) return null;
  const now = Math.floor(Date.now()/1000);
  let info = null;
  try { info = env.LICENSES ? await env.LICENSES.info(key.code) : null; } catch { info = null; }
  const {status, hwid} = describe(info, now);
  const head = "🔑 Faust · ключ\n\n";
  const text = head + key.code + `\n\n${status}` + (hwid ? `\n${hwid}` : "") + (notice ? `\n\n${notice}` : "");
  // A code entity renders monospace and copies on tap.
  const entities = [{type:"code",offset:head.length,length:key.code.length}];
  const rows = [[{text:"Скопировать ключ",copy_text:{text:key.code}}]];
  if (info?.found && !info.revoked && info.devices.length) rows.push([button("Сбросить HWID",`hwid:${id}`)]);
  rows.push([button("← Мои ключи","/keys")]);
  return {text, entities, rows};
}

export async function resetHwid(env, user, id, now) {
  const key = await env.DB.prepare(`SELECT code FROM faust_keys WHERE rowid=? AND owner=? AND code NOT LIKE 'pending:%'`).bind(id,user).first();
  if (!key || !env.LICENSES) return "Ключ недоступен.";
  const last = await env.DB.prepare("SELECT at FROM key_resets WHERE code=?").bind(key.code).first();
  if (last && now - last.at < RESET_COOLDOWN) return `Следующий сброс через ${left(RESET_COOLDOWN-(now-last.at))}`;
  const result = await env.LICENSES.reset(key.code);
  if (!result?.ok) return "Сброс недоступен для этого ключа.";
  await env.DB.prepare("REPLACE INTO key_resets(code,at) VALUES(?,?)").bind(key.code,now).run();
  return "✔️ HWID сброшен. Войди с нового устройства.";
}

export async function sendCard(env, chat, message, callback, card) {
  const body = {chat_id:chat,text:card.text,entities:card.entities ?? [],reply_markup:{inline_keyboard:card.rows}};
  if (callback && message?.message_id && message.text && !message.photo && !message.video && !message.animation) {
    try { return await telegram(env,"editMessageText",{...body,message_id:message.message_id}); }
    catch (error) { if (/message is not modified/i.test(error.message)) return; }
  }
  return telegram(env,"sendMessage",body);
}

// Runs after the shop handled (claimed, deduplicated, answered) a Telegram update; the shop ignores these commands.
export async function handleKeys(env, update) {
  const callback = update.callback_query;
  const message = update.message ?? callback?.message;
  if (message?.chat?.type !== "private") return false;
  const user = message.chat.id;
  if ((callback?.from ?? message.from)?.id !== user) return false;
  const command = callback?.data ?? message.text ?? "";
  const now = Math.floor(Date.now()/1000);
  if (command === "/keys") {
    await sendCard(env,user,message,callback,await keysMenu(env,user));
    return true;
  }
  if (command === "newkey" && callback) {
    const created = await createKey(env,user,now);
    const card = created.id ? await keyCard(env,user,created.id,"✔️ Ключ создан. Срок пойдёт с первого входа.") : null;
    await sendCard(env,user,message,callback,card ?? await keysMenu(env,user,created.notice));
    return true;
  }
  let match = /^mint:(1|7|30)$/.exec(command);
  if (match && callback && user === Number(env.ADMIN_ID)) {
    const days = Number(match[1]);
    if (!env.LICENSES) {
      await sendCard(env,user,message,false,{text:"Сервис лицензий не подключён.",rows:[[button("← В панель","/admin")]]});
      return true;
    }
    const license = await env.LICENSES.mint({days,devices:1,label:"Faust · админ"});
    const head = `🔑 Новый ключ Faust · ${days} д. · 1 устройство\n\n`;
    // A new message per key, so earlier keys stay in the chat.
    await sendCard(env,user,message,false,{text:head+license.key+"\n\nСрок начнётся при первом входе. HWID привяжется к первому устройству.",
      entities:[{type:"code",offset:head.length,length:license.key.length}],
      rows:[[{text:"Скопировать ключ",copy_text:{text:license.key}}],[button("Ещё на 1 день","mint:1")],
        [button("Ещё на 7 дней","mint:7")],[button("← В панель","/admin")]]});
    return true;
  }
  match = /^(key|hwid|hwidok):(\d{1,15})$/.exec(command);
  if (!match || !callback) return false;
  const id = Number(match[2]);
  if (match[1] === "hwid") {
    await sendCard(env,user,message,callback,{text:"Сбросить HWID?\n\nКлюч отвяжется от текущего устройства, войти можно будет с нового. Сброс доступен раз в 24 часа.",
      rows:[[button("Да, сбросить",`hwidok:${id}`)],[button("← К ключу",`key:${id}`)]]});
    return true;
  }
  const notice = match[1] === "hwidok" ? await resetHwid(env,user,id,now) : "";
  const card = await keyCard(env,user,id,notice);
  await sendCard(env,user,message,callback,card ?? {text:"Ключ недоступен.",rows:[[button("← Мои ключи","/keys")]]});
  return true;
}

export function withKeys(app) {
  return {
    async fetch(request, env, ctx) {
      const telegramUpdate = new URL(request.url).pathname === "/telegram" && request.method === "POST";
      const update = telegramUpdate ? await request.clone().json().catch(()=>null) : null;
      const response = await app.fetch(request, env, ctx);
      // {"ok":true} only when the shop claimed and handled this update now: an authenticated, first delivery.
      if (update && response.status === 200 && await response.clone().text() === '{"ok":true}') {
        try { await handleKeys(env, update); } catch (error) { console.error("Keys update failed", String(error).slice(0,200)); }
      }
      return response;
    },
    scheduled(event, env, ctx) { return app.scheduled(event, env, ctx); },
  };
}
