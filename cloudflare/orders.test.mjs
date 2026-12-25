import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import worker from "./shop-worker.mjs";
import { ShopOrders } from "./orders.mjs";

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
  const adapter = {
    prepare(query) {
      return { bind(...args) {
        const run = () => {
          const stmt = sql.prepare(query);
          if (stmt.columns().length) return {results: stmt.all(...args)};
          return {meta:{changes: stmt.run(...args).changes}};
        return Object.assign(run, {run, first: () => run().results[0] ?? null, all: run});
        };
        return Object.assign(run, {run, first: () => run().results[0] ?? null, all: run});
      }};
    },
    async batch(statements) {
      sql.exec("BEGIN IMMEDIATE");
      try {
        const rows = statements.map(run => run());
        sql.exec("COMMIT");
        return rows;
      } catch (error) {
        sql.exec("ROLLBACK");
        throw error;
      }
    },
  };
  return {sql, db:adapter, shop:new ShopOrders(adapter)};
}

test("Stars reserves the final key once and records only the matching payment", async t => {
  const {sql, shop} = fixture(t);
  sql.exec(`INSERT INTO stock(code,days) VALUES('test',1);
    INSERT INTO invoices(payload,buyer,days,qty,amount,vip,expires)
    VALUES('fs:a',11,1,1,55,0,1000),('fs:b',22,1,1,55,0,1000)`);
  const a = {payload:"fs:a",buyer:11,amount:55,currency:"XTR",checkout:"q1"};
  const b = {...a,payload:"fs:b",buyer:22,checkout:"q2"};
  assert.deepEqual(await Promise.all([shop.approveStars(a,100),shop.approveStars(b,100)]),[true,false]);
  assert.equal(await shop.approveStars(a,101),true);
  assert.equal(await shop.recordStars({...a,buyer:22,charge:"charge1"}),null);
  assert.equal(await shop.recordStars({...a,amount:54,charge:"charge1"}),null);
  const valid = {...a,charge:"charge1"};
  const order = await shop.recordStars(valid);
  assert.ok(order);
  assert.deepEqual(await shop.recordStars(valid),order);
  assert.equal(await shop.recordStars({...a,charge:"charge2"}),null);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM sales").get().n,1);
});

test("Crypto rejects the wrong provider and preserves keys after payment", async t => {
  const {sql, shop} = fixture(t);
  sql.exec(`INSERT INTO invoices(id,payload,buyer,days,qty,amount,vip,expires,checkout)
    VALUES(1,'web:a',11,1,1,70,0,1000,'web:a');
    INSERT INTO web_orders VALUES(1,'CryptoBot','7','https://t.me/example','pending');
    INSERT INTO stock(code,days,request) VALUES('test',7,-1)`);
  const a = {id:1,payload:"web:a",buyer:11,amount:70,provider:"CryptoBot",external:"7",status:"paid"};
  assert.equal(await shop.recordCrypto(a),null);
  sql.exec("UPDATE stock SET days=1");
  assert.equal(await shop.recordCrypto({...a,provider:"xRocket"}),null);
  const order = await shop.recordCrypto(a);
  assert.ok(order);
  assert.deepEqual(await shop.recordCrypto(a),order);
  assert.equal(await shop.releaseCrypto({...a,status:"expired"}),false);
  assert.equal(sql.prepare("SELECT request FROM stock").get().request,-1);
});

test("An expired unpaid invoice releases its reserve and can no longer issue a sale", async t => {
  const {sql, shop} = fixture(t);
  sql.exec(`INSERT INTO invoices(id,payload,buyer,days,qty,amount,vip,expires,checkout)
    VALUES(1,'web:a',11,1,1,70,0,1000,'web:a');
    INSERT INTO web_orders VALUES(1,'xRocket','42','https://t.me/example','pending');
    INSERT INTO stock(code,days,request) VALUES('test',1,-1)`);
  const a = {id:1,payload:"web:a",buyer:11,amount:70,provider:"xRocket",external:"42"};
  assert.equal(await shop.releaseCrypto({...a,status:"expired"}),true);
  assert.equal(sql.prepare("SELECT request FROM stock").get().request,null);
  assert.equal(await shop.recordCrypto({...a,status:"paid"}),null);
});

test("Two new crypto invoices cannot both reserve one key", async t => {
  const {sql,shop} = fixture(t);
  sql.exec("INSERT INTO stock(code,days) VALUES('test',1)");
  const a = {buyer:11,variant:1,quantity:1,provider:"CryptoBot",now:100};
  const [first,second] = await Promise.all([shop.newInvoice(a),shop.newInvoice({...a,buyer:22})]);
  assert.equal(first.amount,70);
  assert.equal(second,null);
  assert.equal(await shop.attachCryptoInvoice(first.id,"CryptoBot","4","https://t.me/example"),true);
  await shop.sweepExpired(2000);
  assert.equal(sql.prepare("SELECT request FROM stock").get().request,-first.id);
});

test("Stars webhook delivers one receipt and ignores a duplicate Telegram update", async t => {
  const {sql,db} = fixture(t);
  sql.exec("INSERT INTO stock(code,days) VALUES('STAGE-FIXTURE',1)");
  const calls = [];
  t.mock.method(globalThis,"fetch",async (url,options)=>{
    calls.push({method:new URL(url).pathname.split("/").at(-1),body:JSON.parse(options.body)});
    if (url.endsWith("/createInvoiceLink")) return Response.json({ok:true,result:"https://t.me/invoice"});
    return Response.json({ok:true,result:true});
  });
  const env={DB:db,ADMIN_ID:"100",BOT_TOKEN:"fixture",WEBHOOK_SECRET:"test"};
  const from={id:11};
  const message={chat:{id:11,type:"private"},from,message_id:5};
  async function update(data,secret="test") {
    return worker.fetch(new Request("https://shop.test/telegram",{method:"POST",
      headers:{"X-Telegram-Bot-Api-Secret-Token":secret},body:JSON.stringify(data)}),env);
  }
  const buy={update_id:1,callback_query:{id:"click",from,message,data:"item:1:1"}};
  assert.equal((await update(buy,"wrong")).status,403);
  assert.equal((await update(buy)).status,200);
  assert.ok(calls.find(c=>c.method==="editMessageText").body.reply_markup.inline_keyboard.flat().some(key=>key.url==="https://t.me/invoice"));
  assert.ok(!calls.some(c=>c.method==="sendMessage"));
  const payload=calls.find(c=>c.method==="createInvoiceLink").body.payload;
  const payment={invoice_payload:payload,total_amount:55,currency:"XTR"};
  const checkout={update_id:2,pre_checkout_query:{...payment,from,id:"checkout"}};
  assert.equal((await update(checkout)).status,200);
  assert.equal(calls.find(c=>c.method==="answerPreCheckoutQuery").body.ok,true);
  const paid={update_id:3,message:{...message,successful_payment:{...payment,telegram_payment_charge_id:"charge-1"}}};
  assert.equal((await update(paid)).status,200);
  assert.equal((await update(paid)).status,200);
  assert.equal((await update({...paid,update_id:4})).status,200);
  const receipts=calls.filter(c=>c.method==="sendMessage" && c.body.text.includes("STAGE-FIXTURE"));
  assert.equal(receipts.length,1);
  assert.equal(receipts[0].body.chat_id,11);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM sales WHERE delivered=1").get().n,1);
});

test("Only the configured owner can pick and delete an unreserved key", async t => {
  const {db,sql} = fixture(t);
  sql.exec("INSERT INTO stock(code,days) VALUES('free-key',1),('reserved-key',1); UPDATE stock SET request=-100 WHERE code='reserved-key';");
  const calls=[];
  t.mock.method(globalThis,"fetch",async (url,options)=>{
    calls.push({method:new URL(url).pathname.split("/").at(-1),body:JSON.parse(options.body)});
    return Response.json({ok:true,result:true});
  });
  const env={DB:db,ADMIN_ID:"100",BOT_TOKEN:"fixture",WEBHOOK_SECRET:"test"};
  const press = (user,data,update_id) => worker.fetch(new Request("https://shop.test/telegram",{method:"POST",
    headers:{"X-Telegram-Bot-Api-Secret-Token":"test"},body:JSON.stringify({update_id,
      callback_query:{id:String(update_id),from:{id:user},data,message:{chat:{id:user,type:"private"},message_id:1}}})}),env);
  await press(100,"admin:remove:1",1);
  const row=calls.at(-1).body.reply_markup.inline_keyboard[0][0];
  assert.equal(row.text,"free-key");
  await press(100,row.callback_data,2);
  const confirm=calls.at(-1).body.reply_markup.inline_keyboard[0][0].callback_data;
  await press(101,confirm,3);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM stock").get().n,2);
  await press(100,confirm,4);
  assert.deepEqual(sql.prepare("SELECT code FROM stock").all().map(r=>r.code),["reserved-key"]);
});

test("Web checkout consumes a Telegram login code exactly once", async t => {
  const {db,sql}=fixture(t);
  sql.exec("INSERT INTO web_login VALUES('exampleLoginCode0123456789',11,9999999999)");
  const env={DB:db,CRYPTO_PAY_TOKEN:"fixture"};
  const login = origin => worker.fetch(new Request("https://shop.test/shop",{method:"POST",
    headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded"},
    body:"code=exampleLoginCode0123456789"}),env);
  assert.equal((await login("https://other.test")).status,403);
  const ok=await login("https://shop.test");
  assert.equal(ok.status,303);
  assert.match(ok.headers.get("Set-Cookie"),/Secure; HttpOnly; SameSite=Strict/);
  assert.equal(sql.prepare("SELECT count(*) AS n FROM web_login").get().n,0);
  const reused=await login("https://shop.test");
  assert.equal(reused.status,200);
  assert.equal(reused.headers.get("Set-Cookie"),null);
});
