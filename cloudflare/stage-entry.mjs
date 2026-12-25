import shopWorker from "./shop-worker.mjs";
import { ShopOrders } from "./orders.mjs";
import { deliverInvoice } from "./fulfillment.mjs";

export default {
  async fetch(request, env) {
    if (new URL(request.url).pathname === "/health") return shopWorker.fetch(request,env);
    if (new URL(request.url).pathname !== "/probe" || request.method !== "POST") {
      return new Response(null,{status:404});
    }
    if (!env.WEBHOOK_SECRET || request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response(null,{status:403});
    }
    if (env.BOT_TOKEN || env.CRYPTO_PAY_TOKEN || env.XROCKET_TOKEN) {
      return new Response(null,{status:409});
    }
    const shop = new ShopOrders(env.DB);
    const marker = crypto.randomUUID();
    const code = `STAGE-${marker}`;
    const buyer = -8000000000 - crypto.getRandomValues(new Uint32Array(1))[0];
    // Isolate each probe from concurrent tests and from the sample catalog.
    const inserted = await env.DB.prepare("INSERT INTO variants(category,name,term) VALUES(1,?,'test') RETURNING id")
      .bind(code).first();
    const variant = inserted.id;
    await env.DB.batch([
      env.DB.prepare("INSERT INTO rates VALUES(?,70)").bind(variant),
      env.DB.prepare("INSERT INTO stock(code,days) VALUES(?,?)").bind(code,variant),
    ]);
    let invoice;
    let messages = 0;
    try {
      invoice = await shop.newInvoice({buyer,variant,quantity:1,provider:"CryptoBot",now:Math.floor(Date.now()/1000)});
      if (!invoice || !await shop.attachCryptoInvoice(invoice.id,"CryptoBot",marker,"https://t.me/example")) {
        throw new Error("Test invoice failed");
      }
      const paid = {...invoice,provider:"CryptoBot",external:marker,status:"paid"};
      const sale = await shop.recordCrypto(paid);
      const retry = await shop.recordCrypto(paid);
      if (!sale || sale.number !== retry?.number) throw new Error("Payment replay mismatch");
      const send = async (_env,method,body) => {
        if (method !== "sendMessage" || body.chat_id !== buyer || !body.text.includes(code)) {
          throw new Error("Invalid test receipt");
        }
        messages++;
      };
      const first = await deliverInvoice(env,invoice.id,buyer,{send});
      const second = await deliverInvoice(env,invoice.id,buyer,{send});
      if (!first || second || messages !== 1) throw new Error("Delivery replay mismatch");
      return Response.json({ok:true,sales:1,deliveries:messages});
    } finally {
      const charge = `web:CryptoBot:${marker}`;
      const cleanup = [
        env.DB.prepare("DELETE FROM notices WHERE charge=?").bind(charge),
        env.DB.prepare("DELETE FROM sale_times WHERE charge=?").bind(charge),
        env.DB.prepare("DELETE FROM sales WHERE charge=?").bind(charge),
        env.DB.prepare("DELETE FROM stock WHERE code=?").bind(code),
        env.DB.prepare("DELETE FROM rates WHERE days=?").bind(variant),
        env.DB.prepare("DELETE FROM variants WHERE id=?").bind(variant),
      ];
      if (invoice) cleanup.push(
        env.DB.prepare("DELETE FROM web_orders WHERE id=?").bind(invoice.id),
        env.DB.prepare("DELETE FROM invoices WHERE id=?").bind(invoice.id),
      );
      await env.DB.batch(cleanup);
    }
  },
};
