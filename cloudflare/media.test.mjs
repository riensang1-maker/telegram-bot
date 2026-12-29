import test from "node:test";
import assert from "node:assert/strict";
import {updateCard} from "./shop-worker.mjs";
import {sendCard} from "./keys.mjs";
test("review stays on product only, even when Telegram changes file_id",async t=>{
  const env={BOT_TOKEN:"mock",BANNER_VIDEO_FILE_ID:"banner",PRODUCT_REVIEW_FILE_ID:"review"};
  const msg={message_id:55,video:{file_id:"changed"}};
  const calls=[];
  t.mock.method(globalThis,"fetch",async (url,opt)=>{
    calls.push([url.split("/").pop(),JSON.parse(opt.body)]);
    return Response.json({ok:true,result:true});
  });
  await updateCard(env,msg,1,"💎 Phantom",[],"review");
  await updateCard(env,msg,1,"🖥 Каталог",[]);
  await sendCard(env,1,msg,true,{text:"Мои ключи",rows:[]});
  assert.deepEqual(calls.map(([method,b])=>[method,b.message_id,b.media?.media]),
    ["review","banner","banner"].map(id=>["editMessageMedia",55,id]));
  assert.ok(calls[1][1].media.caption_entities.length);
});

import {branch,oxideMenu,reviewFor} from "./oxide.mjs";
import {quote} from "./platega.mjs";
test("Oxide editions, price and video isolation",()=>{
  const rows=oxideMenu([{id:1},{id:7},{id:8}]);
  assert.deepEqual(rows.map(([b])=>b.callback_data),["oxide:root","oxide:nonroot"]);
  assert.deepEqual([1,7,8].map(branch),["root","root","nonroot"]);
  const env={PRODUCT_REVIEW_FILE_ID:"phantom"};
  assert.equal(reviewFor(env,8),undefined);
  env.TESTAROSSA_REVIEW_FILE_ID="testarossa";
  assert.equal(reviewFor(env,8),"testarossa");
  assert.equal(reviewFor(env,7),"phantom");
  assert.equal(quote(8,1,123).paymentDetails.amount,200);
});

import {decorateKeyboard} from "./emoji.mjs";
test("sold-out actions have premium icons and colors",()=>{
  const buttons=["Оплатить по СБП · 200 ₽","💎 CryptoBot (автовыдача) · 2.80 USDT","💎 xRocket (автовыдача) · 2.80 USDT","Telegram Stars","Сообщить о поступлении","Отключить уведомление","Обновить","← Назад"]
    .map((text,i)=>({text,callback_data:i?"soldout:demo":"sbp:8:1"}));
  const [row]=decorateKeyboard({inline_keyboard:[buttons]}).inline_keyboard;
  assert.ok(row.every(k=>k.style && k.icon_custom_emoji_id));
  assert.deepEqual(row.map(k=>k.callback_data),buttons.map(k=>k.callback_data));
});
