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
