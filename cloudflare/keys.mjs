// Free Faust keys: "🔑 Мои ключи" is one window with the user's key (1 day from the first login, 1 device, HWID-bound): its
// term and HWID, and up to RESET_LIMIT HWID resets per RESET_COOLDOWN. Once the key expires the window offers a new one. The license service (Worker "yisang", entrypoint Shop,
// binding LICENSES) issues the keys; the shop's paid products and their stock are not involved.
import { telegram } from "./fulfillment.mjs";
import { icons } from "./emoji.mjs";

export const RESET_COOLDOWN = 86400, RESET_LIMIT = 3;
const CREATE_SPACING = 60;
const button = (text, callback_data) => ({text,callback_data});
// "🔑 ..." buttons: primary like the other menu buttons; the premium icon is the one the owner picked (bot_icons, /keyicon).
const keyButton = (text, callback_data) => ({text:`🔑 ${text}`,callback_data,style:"primary"});
export const KEY_GLYPH = "🔑";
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

const HEAD = "🔑 Мои ключи · Faust\n\n";
const lookup = async (env, code) => { try { return env.LICENSES ? await env.LICENSES.info(code) : null; } catch { return null; } };
// How many devices are in game with Faust now (license service: presence in the last 90 s). No line when it does not answer.
const online = async env => { try { const n = await env.LICENSES?.online(); return Number.isSafeInteger(n) && n >= 0 ? n : null; } catch { return null; } };
const heading = playing => playing === null ? HEAD : `🔑 Мои ключи · Faust\n🎮 Сейчас играют с Faust: ${playing}\n\n`;

// One window: the user's current key, or the "create" screen once it expired or was revoked or deleted. When the license
// service does not answer, the key stays on screen with its status unknown.
export async function keysView(env, user, notice = "") {
  const key = await env.DB.prepare(`SELECT rowid AS id,code FROM faust_keys WHERE owner=? AND code NOT LIKE 'pending:%'
    ORDER BY rowid DESC LIMIT 1`).bind(user).first();
  const now = Math.floor(Date.now()/1000);
  const [info, playing] = await Promise.all([key ? lookup(env,key.code) : null, online(env)]);
  const head = heading(playing);
  if (key && (!info || usable(info,now))) return keyCard(head, key, info, now, notice);
  const text = head + "Бесплатный ключ: 1 день с первого входа, 1 устройство (HWID).\nДействующего ключа нет — создай новый."
    + (notice ? `\n\n${notice}` : "");
  return {text, rows:[[keyButton("Создать ключ","newkey")],toMenu]};
}

function keyCard(head, key, info, now, notice) {
  const {status, hwid} = describe(info, now);
  const text = head + key.code + `\n\n${status}` + (hwid ? `\n${hwid}` : "") + "\n\nНажми на ключ, чтобы скопировать."
    + (notice ? `\n\n${notice}` : "");
  // A code entity renders monospace and copies on tap. No copy_text button: the shop keeps cards that have one (receipts)
  // and answers "← Меню" on them with a new message.
  const entities = [{type:"code",offset:head.length,length:key.code.length}];
  const rows = [];
  if (info?.found && !info.revoked && info.devices.length) rows.push([button("Сбросить HWID",`hwid:${key.id}`)]);
  rows.push(toMenu);
  return {text, entities, rows};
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

export async function resetHwid(env, user, id, now) {
  const key = await env.DB.prepare(`SELECT code FROM faust_keys WHERE rowid=? AND owner=? AND code NOT LIKE 'pending:%'`).bind(id,user).first();
  if (!key || !env.LICENSES) return "Ключ недоступен.";
  // One key_resets row per slot ("code", "code#2", "code#3"): no schema change, the plain code row from before stays slot 1.
  const slots = Array.from({length:RESET_LIMIT}, (_, i) => i ? `${key.code}#${i+1}` : key.code);
  const {results} = await env.DB.prepare(`SELECT code,at FROM key_resets WHERE code IN (${slots.map(() => "?").join(",")})`).bind(...slots).all();
  const at = new Map(results.map(r => [r.code, r.at]));
  const recent = slots.map(s => at.get(s)).filter(t => t !== undefined && now - t < RESET_COOLDOWN);
  if (recent.length >= RESET_LIMIT) return `Лимит ${RESET_LIMIT} сброса за 24 часа. Следующий через ${left(RESET_COOLDOWN-(now-Math.min(...recent)))}`;
  const result = await env.LICENSES.reset(key.code);
  if (!result?.ok) return "Сброс недоступен для этого ключа.";
  const slot = slots.reduce((a, b) => (at.get(a) ?? 0) <= (at.get(b) ?? 0) ? a : b);
  await env.DB.prepare("REPLACE INTO key_resets(code,at) VALUES(?,?)").bind(slot,now).run();
  return `✔️ HWID сброшен (${recent.length+1}/${RESET_LIMIT} за 24 часа). Войди с нового устройства.`;
}

// A button press edits the card it came from (the caption of the /start banner too), as the shop does. Receipts and issued
// keys (a copy button, the shop's own rule) stay in the chat: those get a new message.
export async function sendCard(env, chat, message, callback, card) {
  const reply_markup = {inline_keyboard:card.rows}, entities = card.entities ?? [];
  const kept = /^(?:✔️ )?Заказ №/.test(message?.text ?? "") || message?.reply_markup?.inline_keyboard?.some(row=>row.some(key=>key.copy_text));
  if (callback && message?.message_id && !kept) {
    const media = message.photo || message.video || message.animation;
    try {
      return await telegram(env,media?"editMessageCaption":"editMessageText",{chat_id:chat,message_id:message.message_id,reply_markup,
        ...(media ? {caption:card.text,caption_entities:entities} : {text:card.text,entities})});
    } catch (error) { if (/message is not modified/i.test(error.message)) return; }
  }
  return telegram(env,"sendMessage",{chat_id:chat,text:card.text,entities,reply_markup});
}

// The premium icon of "🔑" lives in D1 so the owner can change it from Telegram; every icon table (this module's and the
// deployed shop bundle's) gets it. Re-read once a minute per isolate. First run: the key emoji of KEY_PACK, the owner's pack
// ("" stored when it has none, so the pack is asked once).
export const KEY_PACK = "NewsEmoji";
const packKey = async (env, pack) => (await telegram(env,"getStickerSet",{name:pack}))?.stickers?.find(s=>/🔑|🗝/u.test(s.emoji ?? ""))?.custom_emoji_id;
let iconCache = {db:null, at:0};
export async function syncKeyIcon(env, tables, now = Date.now()) {
  if (iconCache.db === env.DB && now - iconCache.at < 60000) return;
  iconCache = {db:env.DB, at:now};
  let id;
  try {
    id = (await env.DB.prepare("SELECT id FROM bot_icons WHERE name='keys'").first())?.id;
    if (id === undefined) {
      id = await packKey(env, KEY_PACK) ?? "";
      await env.DB.prepare("INSERT OR IGNORE INTO bot_icons(name,id) VALUES('keys',?)").bind(id).run();
    }
  } catch { return; }
  for (const table of tables) { if (/^\d{1,32}$/.test(id)) table[KEY_GLYPH] = id; else delete table[KEY_GLYPH]; }
}
// Owner: "/keyicon" with a custom emoji, or a t.me/addemoji/<pack> link (the pack's key emoji is taken).
async function setKeyIcon(env, message) {
  const custom = (message.entities ?? []).find(e=>e.type==="custom_emoji")?.custom_emoji_id;
  let id = custom, note = "";
  const pack = /t\.me\/addemoji\/([A-Za-z0-9_]{1,64})/.exec(message.text ?? "")?.[1];
  if (!id && pack) {
    id = await packKey(env, pack);
    if (!id) note = `В паке ${pack} нет эмодзи ключа. Отправь /keyicon и нужный эмодзи из пака.`;
  }
  if (!id || !/^\d{1,32}$/.test(id)) return note || "Отправь /keyicon и премиум-эмодзи (или ссылку t.me/addemoji/…), чтобы поставить его на кнопки «Мои ключи».";
  await env.DB.prepare("REPLACE INTO bot_icons(name,id) VALUES('keys',?)").bind(id).run();
  iconCache = {db:null, at:0};
  return "✔️ Иконка кнопок «Мои ключи» обновлена.";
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
  if (!callback && user === Number(env.ADMIN_ID) && (/^\/keyicon(\s|@|$)/.test(command) || /^https:\/\/t\.me\/addemoji\/\w+\s*$/.test(command))) {
    const text = await setKeyIcon(env,message); // withKeys syncs every icon table right after
    await sendCard(env,user,message,false,{text,rows:[[keyButton("Мои ключи","/keys")],[button("← В панель","/admin")]]});
    return true;
  }
  if (command === "/keys") {
    await sendCard(env,user,message,callback,await keysView(env,user));
    return true;
  }
  if (command === "newkey" && callback) {
    const created = await createKey(env,user,now);
    await sendCard(env,user,message,callback,await keysView(env,user,created.id ? "✔️ Ключ создан. Срок пойдёт с первого входа." : created.notice));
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
    // Opened from the panel: edits it. "Ещё …" on an issued key: a new message (the copy button keeps it), so earlier keys stay.
    await sendCard(env,user,message,callback,{text:head+license.key+"\n\nСрок начнётся при первом входе. HWID привяжется к первому устройству.",
      entities:[{type:"code",offset:head.length,length:license.key.length}],
      rows:[[{text:"Скопировать ключ",copy_text:{text:license.key}}],[button("Ещё на 1 день","mint:1")],
        [button("Ещё на 7 дней","mint:7")],[button("← В панель","/admin")]]});
    return true;
  }
  match = /^(key|hwid|hwidok):(\d{1,15})$/.exec(command);
  if (!match || !callback) return false;
  const id = Number(match[2]);
  if (match[1] === "hwid") {
    await sendCard(env,user,message,callback,{text:`Сбросить HWID?\n\nКлюч отвяжется от текущего устройства, войти можно будет с нового. Сброс доступен ${RESET_LIMIT} раза за 24 часа.`,
      rows:[[button("Да, сбросить",`hwidok:${id}`)],[button("← К ключу",`key:${id}`)]]});
    return true;
  }
  const notice = match[1] === "hwidok" ? await resetHwid(env,user,id,now) : "";
  await sendCard(env,user,message,callback,await keysView(env,user,notice));
  return true;
}

// iconTables: the deployed shop bundle's own icon table when it is a separate module (its decorateKeyboard reads that one).
export function withKeys(app, iconTables = []) {
  const tables = [icons, ...iconTables.filter(t=>t && t !== icons)];
  return {
    async fetch(request, env, ctx) {
      const telegramUpdate = new URL(request.url).pathname === "/telegram" && request.method === "POST";
      const update = telegramUpdate ? await request.clone().json().catch(()=>null) : null;
      if (update) await syncKeyIcon(env, tables);
      const response = await app.fetch(request, env, ctx);
      // {"ok":true} only when the shop claimed and handled this update now: an authenticated, first delivery.
      if (update && response.status === 200 && await response.clone().text() === '{"ok":true}') {
        try { if (await handleKeys(env, update)) await syncKeyIcon(env, tables); } catch (error) { console.error("Keys update failed", String(error).slice(0,200)); }
      }
      return response;
    },
    scheduled(event, env, ctx) { return app.scheduled(event, env, ctx); },
  };
}
