import assert from "node:assert/strict";
import { test } from "node:test";
import { reconcileCrypto } from "./providers.mjs";

test("provider responses must match ID, asset, payload and amount before they can settle", async () => {
  const invoice = {provider:"CryptoBot",external:"42",amount:70,payload:"web:test"};
  const valid = {invoice_id:42,asset:"USDT",amount:"0.700000",payload:"web:test",status:"paid"};
  const env = {CRYPTO_PAY_TOKEN:"fixture"};
  let calls = 0;
  const shop = {
    recordCrypto(row) {
      calls++;
      assert.equal(row.status,"paid");
      return "recorded";
    },
  };
  const response = data => async (url, options) => {
    assert.equal(url.hostname,"pay.crypt.bot");
    assert.equal(options.headers["Crypto-Pay-API-Token"],"fixture");
    return Response.json({ok:true,result:{items:[data]}});
  };
  for (const changes of [{invoice_id:43},{asset:"TON"},{payload:"web:other"},{amount:"0.70001"}]) {
    await assert.rejects(reconcileCrypto(env,shop,invoice,response({...valid,...changes})), /does not match/);
  }
  assert.equal(calls,0);
  assert.equal(await reconcileCrypto(env,shop,invoice,response(valid)),"recorded");
  assert.equal(calls,1);
});

test("xRocket reads the invoice from its own API", async () => {
  const invoice = {provider:"xRocket",external:"42",amount:70,payload:"web:test"};
  const result = await reconcileCrypto({XROCKET_TOKEN:"fixture"}, {
    releaseCrypto(row) {
      assert.equal(row.status,"expired");
      assert.equal(row.external,"42");
    },
  }, invoice, async (url, options) => {
    assert.equal(url.hostname,"pay.api.xrocket.exchange");
    assert.equal(options.headers.Authorization,"Bearer fixture");
    return Response.json({id:42,priceCurrency:"USDT",priceAmount:"0.70",clientInvoiceId:"web:test",status:"expired"});
  });
  assert.equal(result,null);
});
