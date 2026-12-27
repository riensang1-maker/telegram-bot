import {rub,info} from "./platega.mjs";
import { ShopOrders } from "./orders.mjs";
import { createCryptoInvoice, reconcileCrypto } from "./providers.mjs";

const esc = value=>String(value).replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const nowSeconds=()=>Math.floor(Date.now()/1000);
const redirect = (cookie) => new Response(null,{status:303,headers:{
  Location:"/shop",...(cookie && {"Set-Cookie":cookie}),
}});
const cookieOptions="; Path=/shop; Secure; HttpOnly; SameSite=Strict";

function page(content) {
  return new Response(`<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>FaustShop</title>
<style>
*{box-sizing:border-box}body{font:16px system-ui;background:#111122;color:#f5f1f7;margin:auto;max-width:45rem;padding:1.5rem}small{color:#bbacca}h1{font-size:2.5rem;margin-top:.5rem}article{background:#222036;border-radius:1rem;padding:1rem;margin:0 0 1rem}input,button,a.pay{font:inherit;padding:.65rem;border-radius:.5rem;border:0;margin:.25rem .25rem .25rem 0}button,a.pay{background:#be4f81;color:#fff;text-decoration:none;display:inline-block}a{color:#f3b1d0}
</style><h1>FaustShop</h1><p><a href="/privacy">Политика конфиденциальности</a> · <a href="/terms">Пользовательское соглашение</a> · <a href="https://t.me/Desertvo">Поддержка</a></p>${content}</html>`,{headers:{
    "content-type":"text/html; charset=utf-8","cache-control":"no-store",
    "content-security-policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "referrer-policy":"no-referrer",
  }});
}

export async function webCheckout(request,env) {
  const url=new URL(request.url);
  if (url.pathname!=="/shop") return null;
  if (!["GET","POST"].includes(request.method)) return new Response(null,{status:405});
  const now=nowSeconds();
  const db=env.DB;
  const key=/(?:^|;\s*)faustshop=([a-f0-9]{64})(?:;|$)/.exec(request.headers.get("Cookie")??"")?.[1];
  const session=key && await db.prepare("SELECT buyer FROM browser_sessions WHERE token=? AND expires>?").bind(key,now).first();
  let notice="";
  if (request.method==="POST") {
    if (request.headers.get("Origin")!==url.origin || Number(request.headers.get("Content-Length")??0)>4096) {
      return new Response(null,{status:403});
    }
    const data=await request.formData().catch(()=>null);
    if (!data) return new Response(null,{status:400});
    if (!session) {
      const code=String(data.get("code")??"");
      if (!/^[A-Za-z0-9_-]{16,80}$/.test(code)) return page("<p>Получите новый код командой /login в Telegram.</p>");
      const token=crypto.randomUUID().replaceAll("-","")+crypto.randomUUID().replaceAll("-","");
      const results=await db.batch([
        db.prepare("DELETE FROM browser_sessions WHERE expires<=?").bind(now),
        db.prepare(`INSERT INTO browser_sessions(token,buyer,expires)
          SELECT ?,buyer,? FROM web_login WHERE code=? AND expires>?`).bind(token,now+3600,code,now),
        db.prepare("DELETE FROM web_login WHERE code=? AND changes()=1").bind(code),
      ]);
      if (results[1].meta.changes) return redirect("faustshop="+token+cookieOptions+"; Max-Age=3600");
      notice="<p>Код истёк или уже использован.</p>";
    } else if (data.has("logout")) {
      await db.prepare("DELETE FROM browser_sessions WHERE token=?").bind(key).run();
      return redirect("faustshop="+cookieOptions+"; Max-Age=0");
    } else if (["CryptoBot","xRocket"].includes(data.get("provider")) && /^\d{1,15}$/.test(String(data.get("variant")))) {
      const shop=new ShopOrders(db);
      const provider=String(data.get("provider"));
      const invoice=await shop.newInvoice({buyer:session.buyer,variant:Number(data.get("variant")),quantity:1,provider,now});
      if (!invoice) {
        notice="<p>Счёт недоступен. Проверьте остаток или откройте текущий счёт.</p>";
      } else {
        try {
          const created=await createCryptoInvoice(env,provider,invoice);
          if (!await shop.attachCryptoInvoice(invoice.id,provider,created.external,created.link)) throw new Error("Unable to link invoice");
          return redirect();
        } catch {
          await shop.releaseUnsubmittedInvoice(invoice.id);
          notice="<p>Платёжный сервис не подтвердил создание счёта.</p>";
        }
      }
    }
  }
  if (!session) return page(`<article><p>Отправьте <b>/login</b> боту FaustShop, затем введите одноразовый код.</p>
<form method="post"><input name="code" placeholder="Код из Telegram" required autocomplete="off"><button>Войти</button></form>${notice}</article>`);
  let pending=await db.prepare(`SELECT i.*,w.provider,w.external,w.link FROM web_orders w JOIN invoices i USING(id)
    WHERE w.state='pending' AND i.buyer=? ORDER BY i.id DESC LIMIT 1`).bind(session.buyer).first();
  if (pending) {
    try {
      await reconcileCrypto(env,new ShopOrders(db),pending);
      const current=await db.prepare("SELECT state FROM web_orders WHERE id=?").bind(pending.id).first();
      if (current?.state!=="pending") {
        pending=null;
        notice="<p>Счёт закрыт. Оплаченный заказ появится в Telegram в «Моих покупках».</p>";
      }
    } catch { /* keep the existing payment link */ }
  }
  const signOut='<form method="post"><button name="logout" value="1">Выйти</button></form>';
  if (pending) return page(`${notice}<article>Открытый счёт · ${esc(pending.provider)} · ${(pending.amount/100).toFixed(2)} USDT
<p><a class="pay" href="${esc(pending.link)}">Оплатить</a> <a href="/shop">Обновить статус</a></p></article>${signOut}`);
  const items=await db.prepare(`SELECT c.*,r.cents,EXISTS(SELECT 1 FROM vip_group WHERE id=1) AS vip,(SELECT count(*) FROM stock WHERE days=c.id AND request IS NULL) AS available
    FROM catalog c JOIN rates r ON r.days=c.id ORDER BY c.category,c.id`).all();
  return page(notice+items.results.map(item=>`<article><small>${esc(item.title)}</small><h2>${esc(item.name)} · ${esc(item.term)}</h2>
<p>${(item.cents/100).toFixed(2)} USDT${rub(item.id)} · доступно ${item.available} шт.</p>
<p>${esc(info(item))}</p>
${item.available? `<form method="post"><input type="hidden" name="variant" value="${item.id}">
${env.CRYPTO_PAY_TOKEN?'<button name="provider" value="CryptoBot">CryptoBot</button>':""}
${env.XROCKET_TOKEN?'<button name="provider" value="xRocket">xRocket</button>':""}</form>`:""}</article>`).join("")+signOut);
}
