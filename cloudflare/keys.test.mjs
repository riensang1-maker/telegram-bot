import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import shop from "./shop-worker.mjs";
import { describe, withKeys } from "./keys.mjs";
// Workers has Uint8Array.fromBase64 (the production bundle sends the /start banner with it); Node 22 does not.
Uint8Array.fromBase64 ??= value => Uint8Array.from(Buffer.from(value,"base64"));
// KEYS_APP: a module whose default export is the deployed composition (keys modules around the production bundle).
const worker = process.env.KEYS_APP ? (await import(process.env.KEYS_APP)).default : withKeys(shop);

function fixture(t) {
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(execFileSync(process.env.FAUSTSHOP_PYTHON ?? "python", ["-c", `
from contextlib import closing
from bot import open_store, VIP
from web import init
from cloudflare.export_d1 import build_dump
with closing(open_store(':memory:')) as db:
    init(db)
    db.execute("INSERT INTO products(title,file) VALUES('Fixture',?)",(VIP,))
    print(build_dump(db))
`], {encoding:"utf8", cwd:new URL("..",import.meta.url)}));
  sql.exec(readFileSync(new URL("schema.sql",import.meta.url),"utf8"));
  const db = {
    prepare(query) {
      return { bind(...args) {
        const run = () => {
          const stmt = sql.prepare(query);
          if (stmt.columns().length) return {results: stmt.all(...args)};
          return {meta:{changes: stmt.run(...args).changes}};
        };
        return Object.assign(run, {run, first: () => run().results[0] ?? null, all: run});
      }, all() { return this.bind().all(); }, first() { return this.bind().first(); }, run() { return this.bind().run(); }};
    },
  };
  return {sql, db};
}

// The license service's Shop entrypoint, in memory.
function licenses() {
  const keys = new Map();
  let n = 0;
  return {keys,
    async mint({days,devices,label}) { const key=`FT_TEST-${String(++n).padStart(4,"0")}`; keys.set(key,{days,devices,label,expiresAt:0,bound:[]}); return {id:String(n),key,days,devices}; },
    async info(key) { const k=keys.get(key); return k ? {found:true,expiresAt:k.expiresAt,termDays:k.expiresAt?0:k.days,revoked:false,deviceLimit:k.devices,
      devices:k.bound.map(hwid=>({hwid,boundAt:1,lastSeen:1}))} : {found:false}; },
    async reset(key) { const k=keys.get(key); if(!k) return {ok:false}; const removed=k.bound.length; k.bound=[]; return {ok:true,removed}; },
  };
}

function bot(t, db, extra = {}) {
  const calls = [];
  t.mock.method(globalThis,"fetch",async (url,options)=>{
    calls.push({method:new URL(url).pathname.split("/").at(-1),body:options.body instanceof FormData ? Object.fromEntries(options.body) : JSON.parse(options.body)});
    return Response.json({ok:true,result:{message_id:1}});
  });
  const env = {DB:db,ADMIN_ID:"100",BOT_TOKEN:"fixture",WEBHOOK_SECRET:"test",...extra};
  let update = 0;
  const press = (user,data,callback=true) => worker.fetch(new Request("https://shop.test/telegram",{method:"POST",
    headers:{"X-Telegram-Bot-Api-Secret-Token":"test"},body:JSON.stringify({update_id:++update,...(callback
      ? {callback_query:{id:String(update),from:{id:user},data,message:{chat:{id:user,type:"private"},message_id:1,text:"x"}}}
      : {message:{chat:{id:user,type:"private"},from:{id:user},message_id:1,text:data}})})}),env);
  const last = () => calls.filter(c=>["sendMessage","editMessageText"].includes(c.method)).at(-1).body;
  return {calls, press, last, env};
}
const markup = body => typeof body.reply_markup === "string" ? JSON.parse(body.reply_markup) : body.reply_markup;

test("anyone creates one free Faust key: 1 day, 1 device; monospace and copyable", async t => {
  const {db, sql} = fixture(t);
  const LICENSES = licenses();
  const {press, last, calls} = bot(t, db, {LICENSES});
  await press(11,"/start",false);
  assert.ok(markup(calls.at(-1).body).inline_keyboard.flat().some(k=>k.callback_data==="/keys"));
  await press(11,"/profile");
  assert.ok(last().reply_markup.inline_keyboard.flat().some(k=>k.callback_data==="/keys"));
  await press(11,"/keys");
  assert.match(last().text, /Ключей пока нет/);
  await press(11,"newkey");
  const [code] = LICENSES.keys.keys();
  assert.deepEqual([LICENSES.keys.get(code).days,LICENSES.keys.get(code).devices,LICENSES.keys.get(code).label],[1,1,"Faust free · tg 11"]);
  const card = last();
  const span = card.entities.find(e=>e.type==="code");
  assert.equal(card.text.slice(span.offset,span.offset+span.length), code);
  assert.match(card.text, /Не активирован · срок 1 д\./);
  assert.match(card.text, /HWID · не привязан \(0\/1\)/);
  assert.equal(card.reply_markup.inline_keyboard[0][0].copy_text.text, code);
  // a second key only once the first one has expired
  await press(11,"newkey");
  assert.match(last().text, /уже есть действующий ключ/);
  LICENSES.keys.get(code).expiresAt = Math.floor(Date.now()/1000) - 10;
  await press(11,"newkey");
  assert.match(last().text, /Подожди минуту/); // created under a minute ago
  sql.exec("UPDATE faust_keys SET created=created-120");
  await press(11,"newkey");
  assert.equal(LICENSES.keys.size, 2);
  await press(11,"/keys");
  assert.equal(last().reply_markup.inline_keyboard.flat().filter(k=>/^key:/.test(k.callback_data)).length, 2);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM faust_keys WHERE code LIKE 'pending:%'").get().n, 0);
  // a blocked user gets none; the paid stock is untouched
  sql.exec("INSERT INTO blocked VALUES(12)");
  await press(12,"newkey");
  assert.match(last().text, /недоступно/);
  assert.equal(LICENSES.keys.size, 2);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM stock").get().n, 0);
});

test("HWID: shown, reset once per day, only by the owner of the key", async t => {
  const {db, sql} = fixture(t);
  const LICENSES = licenses();
  const {press, last} = bot(t, db, {LICENSES});
  await press(11,"newkey");
  const {id, code} = sql.prepare("SELECT rowid AS id,code FROM faust_keys").get();
  LICENSES.keys.get(code).bound = ["a1b2c3d4"];
  LICENSES.keys.get(code).expiresAt = Math.floor(Date.now()/1000) + 3600;
  await press(11,`key:${id}`);
  assert.match(last().text, /Активен до .* осталось/);
  assert.match(last().text, /HWID · a1b2c3d4 \(1\/1\)/);
  await press(22,`key:${id}`);
  assert.equal(last().text, "Ключ недоступен.");
  await press(22,`hwidok:${id}`);
  assert.equal(LICENSES.keys.get(code).bound.length, 1);
  await press(11,`hwid:${id}`);
  assert.match(last().text, /Сбросить HWID\?/);
  await press(11,`hwidok:${id}`);
  assert.equal(LICENSES.keys.get(code).bound.length, 0);
  assert.match(last().text, /HWID сброшен/);
  LICENSES.keys.get(code).bound = ["ffff0000"];
  await press(11,`hwidok:${id}`);
  assert.equal(LICENSES.keys.get(code).bound.length, 1);
  assert.match(last().text, /Следующий сброс через/);
});

test("the owner mints keys from the panel; others cannot; no license service means no keys", async t => {
  const {db} = fixture(t);
  const LICENSES = licenses();
  const {press, last, calls} = bot(t, db, {LICENSES});
  await press(100,"/admin",false);
  assert.ok(last().reply_markup.inline_keyboard.flat().some(k=>k.callback_data==="mint:1"));
  await press(100,"mint:7");
  const card = last();
  const minted = card.text.slice(card.entities[0].offset, card.entities[0].offset+card.entities[0].length);
  assert.equal(LICENSES.keys.get(minted).days, 7);
  assert.equal(calls.at(-1).method, "sendMessage");
  await press(11,"mint:1");
  assert.equal(LICENSES.keys.size, 1);
  const {db:other} = fixture(t);
  const offline = bot(t, other);
  await offline.press(11,"newkey");
  assert.match(offline.last().text, /временно недоступна/);
});

test("key status text", () => {
  const now = 1000;
  assert.match(describe({found:true,revoked:false,termDays:1,expiresAt:0,deviceLimit:1,devices:[]},now).status, /Не активирован/);
  assert.match(describe({found:true,revoked:false,termDays:0,expiresAt:900,deviceLimit:1,devices:[]},now).status, /Истёк/);
  assert.match(describe({found:true,revoked:true,termDays:0,expiresAt:0,deviceLimit:1,devices:[]},now).status, /Отозван/);
  assert.equal(describe({found:false},now).hwid, null);
});
