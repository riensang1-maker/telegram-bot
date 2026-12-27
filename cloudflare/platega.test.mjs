import test from "node:test";
import assert from "node:assert/strict";
import {quote,rub} from "./platega.mjs";
import shop from "./shop-worker.mjs";
test("SBP moderation amounts and buyer",()=>{
  assert.equal(rub(7)," · 250 ₽");
  assert.deepEqual(quote(1,2,123),{paymentDetails:{paymentMethod:2,amount:100,currency:"RUB"},metadata:{user_email:"123@telegram.org"}});
  for(const n of [0,-1,1.5,11,41]) assert.equal(quote(7,n,123),null);
  assert.equal(quote(3,1,123),null);
});
test("public documents",async()=>{
  for(const path of ["/privacy","/terms"]){
    const r=await shop.fetch(new Request("https://example.org"+path),{});
    assert.equal(r.status,200);
    const html=await r.text();
    assert.match(html,/@Desertvo/);
    assert.doesNotMatch(html,/Укажите актуальную дату|ваш сайт/);
    if(path==="/terms") assert.match(html,/2\.1\.[^<]*Phantom/);
  }
});
