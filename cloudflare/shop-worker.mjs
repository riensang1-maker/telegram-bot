import { branch, oxideMenu, reviewFor } from "./oxide.mjs";
import { documents } from "./documents.mjs";
import { rub, quote, links, info } from "./platega.mjs";
import { webCheckout } from "./web-checkout.mjs";
import { adminPanel } from "./admin.mjs";
import { ShopOrders } from "./orders.mjs";
import { cancelCryptoInvoice, createCryptoInvoice, reconcileCrypto } from "./providers.mjs";
import { editVideo, deliverInvoice, telegram, starEntities, STAR } from "./fulfillment.mjs";

const clock = () => Math.floor(Date.now()/1000);
const allowed = new Set(["CryptoBot","xRocket","Stars"]);
const inline = (rows) => ({inline_keyboard:rows});
const button = (text, callback_data) => ({text,callback_data});
const usdt = cents => (cents/100).toFixed(2)+" USDT";
const menu = button("← Меню","/start");

async function show(env, chat, text, rows) {
  return telegram(env,"sendMessage",{chat_id:chat,text,entities:starEntities(text),reply_markup:inline(rows)});
}

async function invoiceLink(env, invoice) {
  return telegram(env,"createInvoiceLink",{
    title:"FaustShop · Ключи",description:"Выдача после оплаты",payload:invoice.payload,
    currency:"XTR",provider_token:"",prices:[{label:"Ключи",amount:invoice.amount}],
  });
}

export async function updateCard(env, message, buyer, text, rows, video=env.BANNER_VIDEO_FILE_ID) {
  if (message.message_id) {
    const media=message.photo || message.video || message.animation;
    try {
      if (media && video) return await editVideo(env,buyer,message.message_id,video,text,rows);
      if (message.video && env.PRODUCT_REVIEW_FILE_ID) return show(env,buyer,text,rows);
      await telegram(env,media?"editMessageCaption":"editMessageText",{
        chat_id:buyer,message_id:message.message_id,reply_markup:inline(rows),
        ...(media ? {caption:text} : {text}),
      });
      return;
    } catch (error) {
      if (/message is not modified/i.test(error.message)) return;
    }
  }
  return show(env,buyer,text,rows);
}

async function handleUpdate(env, update) {
  const shop = new ShopOrders(env.DB);
  const q = update.pre_checkout_query;
  if (q) {
    const ok = await shop.approveStars({payload:q.invoice_payload,buyer:q.from.id,
      amount:q.total_amount,currency:q.currency,checkout:q.id},clock());
    await telegram(env,"answerPreCheckoutQuery",{pre_checkout_query_id:q.id,ok,
      ...(!ok && {error_message:"Счёт недоступен. Открой карточку заново."})});
    return;
  }
  if (update.chat_join_request) {
    const {chat,from} = update.chat_join_request;
    const eligible = await env.DB.prepare(`SELECT 1 FROM vip_group g, sales s
      JOIN products p ON p.id=s.product LEFT JOIN invoices i ON i.charge=s.charge
      WHERE g.chat=? AND s.buyer=? AND s.refunded=0 AND p.file='vip:phantom'
      AND coalesce(i.vip,1)=1 LIMIT 1`).bind(chat.id,from.id).first();
    if (eligible) await telegram(env,"approveChatJoinRequest",{chat_id:chat.id,user_id:from.id});
    return;
  }
  const callback = update.callback_query;
  const message = update.message ?? callback?.message;
  if (message?.chat?.type !== "private") {
    if (["group","supergroup"].includes(message?.chat?.type) &&
        /^\/bindvip(?:@\w+)?$/.test(message.text ?? "") &&
        message.from?.id === Number(env.ADMIN_ID)) {
      await env.DB.prepare("INSERT OR IGNORE INTO vip_group VALUES(1,?)").bind(message.chat.id).run();
      const group = await env.DB.prepare("SELECT chat FROM vip_group WHERE id=1").first();
      await show(env,message.chat.id,group?.chat === message.chat.id ? "VIP-группа подключена." : "VIP-группа уже подключена.",[]);
    }
    return;
  }
  const buyer = message.chat.id;
  if ((callback?.from ?? message.from)?.id !== buyer) return;
  const p = message.successful_payment;
  if (p) {
    const payment = {payload:p.invoice_payload,buyer,amount:p.total_amount,
      currency:p.currency,charge:p.telegram_payment_charge_id};
    const order = await shop.recordStars(payment);
    if (order && !order.delivered) await deliverInvoice(env,order.id,buyer);
    if (!order) {
      await show(env,buyer,"Заказ требует проверки. Напишите в /paysupport.",[]);
    }
    return;
  }
  if (message.refunded_payment?.currency === "XTR") {
    await env.DB.prepare("UPDATE sales SET refunded=1 WHERE charge=? AND buyer=?")
      .bind(message.refunded_payment.telegram_payment_charge_id,buyer).run();
    return;
  }
  if (callback?.data?.startsWith("soldout:")) {
    return telegram(env,"answerCallbackQuery",{callback_query_id:callback.id,show_alert:true,
      text:"На момент открытия карточки свободных ключей не было. Нажмите «Обновить», чтобы проверить остаток. Счёт не создан."});
  }
  if (callback?.data?.startsWith("sbp:")) {
    const [,id,n]=callback.data.split(":");
    const payment=quote(Number(id),Number(n),buyer);
    return telegram(env,"answerCallbackQuery",{callback_query_id:callback.id,show_alert:true,
      text:payment ? "Оплата по СБП пока недоступна. Сумма заказа — "+payment.paymentDetails.amount+" ₽. Деньги не списаны." : "Проверьте тариф и количество. Лимит СБП — 10 000 ₽."});
  }
  if (callback) await telegram(env,"answerCallbackQuery",{callback_query_id:callback.id});
  const command = callback?.data ?? message.text ?? "";
  const receipt = /^(?:✔️ )?Заказ №/.test(message.text ?? "") ||
    message.reply_markup?.inline_keyboard?.some(row=>row.some(key=>key.copy_text));
  const reply = (text,rows) => callback && !receipt
    ? updateCard(env,message,buyer,text,rows)
    : show(env,buyer,text,rows);
  if (/^\/(?:info|инфо)(?:@FaustShop_agent)?$/i.test(command.trim())) return reply("FaustShop · Документы и поддержка\n\nПо вопросам покупки и оплаты напишите @Desertvo.",[...links,[menu]]);
  if (await adminPanel(env,buyer,command,message,callback)) return;
  if (command.startsWith("/start")) {
    const text = "🛍 Добро пожаловать в FaustShop!\n\nЗдесь ты можешь приобрести ключи для платного софта.";
    const rows = [[button("🖥 Каталог","/catalog")],[{text:"🔑 Мои ключи",callback_data:"/keys",style:"primary"}],[button("🥺 Профиль","/profile")]];
    const openWithMedia=!callback || (!message.photo && !message.video && !message.animation && !receipt);
    if (env.BANNER_VIDEO_FILE_ID && openWithMedia) {
      try {
        return await telegram(env,"sendVideo",{chat_id:buyer,video:env.BANNER_VIDEO_FILE_ID,
          caption:text,supports_streaming:true,reply_markup:inline(rows)});
      } catch { /* Keep the start menu accessible if Telegram rejects the media. */ }
    }
    if (env.BANNER_BASE64 && openWithMedia) {
      const form=new FormData();
      form.set("chat_id",String(buyer));
      form.set("caption",text);
      form.set("reply_markup",JSON.stringify(inline(rows)));
      form.set("photo",new Blob([Uint8Array.fromBase64(env.BANNER_BASE64)],{type:"image/jpeg"}),"banner.jpg");
      try { return await telegram(env,"sendPhoto",form); } catch { /* keep menu accessible */ }
    }
    return reply(text,rows);
  }
  if (command === "/profile") {
    const rows = [[button("Мои покупки","/orders")],[{text:"🔑 Мои ключи",callback_data:"/keys",style:"primary"}],...links,[menu]];
    if (buyer === Number(env.ADMIN_ID)) rows.splice(2,0,[button("Админ-панель","/admin")]);
    if (env.CHANNEL_URL) rows.splice(2,0,[{text:"Наш канал",url:env.CHANNEL_URL}]);
    const vip = await env.DB.prepare(`SELECT 1 FROM sales s JOIN products p ON p.id=s.product
      LEFT JOIN invoices i ON i.charge=s.charge WHERE s.buyer=? AND s.refunded=0
      AND p.file='vip:phantom' AND coalesce(i.vip,1)=1 LIMIT 1`).bind(buyer).first();
    const user = callback?.from ?? message.from;
    const name = [user.first_name,user.last_name].filter(Boolean).join(" ").replace(/[\r\n]/g," ") || "Покупатель";
    return reply(`🥺 FaustShop · Профиль\n\nИмя · ${name}\nTelegram ID · ${buyer}\nVIP · ${vip?"есть доступ":"нет доступа"}`,rows);
  }
  if (command === "/login") {
    if (await env.DB.prepare("SELECT 1 FROM blocked WHERE uid=?").bind(buyer).first()) {
      return reply("Вход в магазин недоступен.",[[menu]]);
    }
    const code=crypto.randomUUID().replaceAll("-","");
    await env.DB.prepare("REPLACE INTO web_login(code,buyer,expires) VALUES(?,?,?)").bind(code,buyer,clock()+300).run();
    return reply(`Код входа действует 5 минут.\n\n${code}`,[
      [{text:"Открыть магазин",url:"https://faustshop.yisang.workers.dev/shop"}],
    ]);
  }
  if (command === "/paysupport") return reply(`☺️ Помощь\n\nПоддержка ${env.SUPPORT ?? ""}`,[...links,[menu]]);
  const pending = () => env.DB.prepare(`SELECT i.*,w.provider,w.external,w.link FROM web_orders w
    JOIN invoices i USING(id) WHERE w.state='pending' AND i.buyer=? ORDER BY i.id DESC LIMIT 1`).bind(buyer).first();
  const showPending = (row, returnTo, edit=false) => {
    const text=`💎 ${row.provider} · ${(row.amount/100).toFixed(2)} USDT`;
    const rows=[
      [{text:"Оплатить",url:row.link}],[button("Проверить оплату",`check:${row.id}`)],
      [button("Отменить счёт",`confirm:${row.id}`)],[returnTo ?? button("← Мои покупки","/orders")],
    ];
    return edit ? updateCard(env,message,buyer,text,rows) : reply(text,rows);
  };
  if (command === "/orders") {
    const {results} = await env.DB.prepare(`SELECT s.rowid AS number,v.name,v.term FROM sales s
      JOIN invoices i ON i.charge=s.charge LEFT JOIN variants v ON v.id=i.days
      WHERE s.buyer=? AND s.refunded=0 ORDER BY s.rowid DESC LIMIT 30`).bind(buyer).all();
    const open = await pending();
    return reply("🛍 Мои покупки",[
      ...(open ? [[button("Открыть текущий счёт","pending")]] : []),
      ...results.map(r=>[button(`№${r.number} · ${r.name ?? ""} ${r.term ?? ""}`,`order:${r.number}`)]),[menu],
    ]);
  }
  if (command === "pending") {
    const row=await pending();
    if (row) return showPending(row,undefined,Boolean(callback));
    return reply("Активного счёта нет.",[[button("Мои покупки","/orders")]]);
  }
  const paymentAction=/^(check|confirm|cancel):(\d{1,15})$/.exec(command);
  if (paymentAction && callback) {
    const row=await pending();
    if (!row || row.id!==Number(paymentAction[2])) {
      return reply("Счёт закрыт. Проверь «Мои покупки».",[[button("Мои покупки","/orders")]]);
    }
    if (paymentAction[1]==="confirm") {
      return reply("Отменить счёт? Если уже оплатил, сначала проверь статус.",[
        [button("Да, отменить",`cancel:${row.id}`)],[button("← К счёту","pending")],
      ]);
    }
    if (paymentAction[1]==="cancel") {
      const cancelled=await cancelCryptoInvoice(env,shop,row);
      return reply(cancelled?"Счёт отменён.":"Отмена не подтверждена. Проверь состояние счёта.",
        [[button("Мои покупки","/orders")]]);
    }
    const settled=await reconcileCrypto(env,shop,row);
    if (settled) return deliverInvoice(env,settled.id,buyer);
    return reply("Оплата пока не подтверждена.",[[button("← К счёту","pending")]]);
  }
  let match = /^order:(\d{1,15})$/.exec(command);
  if (match) {
    const order = await env.DB.prepare(`SELECT i.id FROM invoices i JOIN sales s ON i.charge=s.charge
      WHERE s.rowid=? AND s.buyer=? AND s.refunded=0`).bind(Number(match[1]),buyer).first();
    if (order && await deliverInvoice(env,order.id,buyer,{resend:true})) return;
    return reply("Покупка недоступна. Проверьте /orders или напишите в /paysupport.",[[menu]]);
  }
  const watch = /^(watch|unwatch):(\d{1,15})$/.exec(command);
  if (watch && callback) {
    const variant=Number(watch[2]);
    if (watch[1]==="unwatch") {
      await env.DB.prepare("DELETE FROM watchers WHERE buyer=? AND days=?").bind(buyer,variant).run();
      return reply("Уведомление отключено.",[[menu]]);
    }
    const inserted=await env.DB.prepare(`INSERT OR IGNORE INTO watchers
      SELECT ?,id FROM catalog WHERE id=? AND NOT EXISTS (SELECT 1 FROM blocked WHERE uid=?)`)
      .bind(buyer,variant,buyer).run();
    return reply(inserted.meta.changes?"Сообщу о поступлении ключей.":"Уведомление уже включено или товар недоступен.",
      [[button("Отключить уведомление",`unwatch:${variant}`)],[menu]]);
  }
  if (command === "/catalog") {
    const {results} = await env.DB.prepare("SELECT id,title FROM categories WHERE visible ORDER BY id").all();
    return reply("🖥 FaustShop · Каталог",[
      ...results.map(c=>[button(c.title,`cat:${c.id}`)]),[menu],
    ]);
  }
  const mode=/^oxide:(root|nonroot)$/.exec(command)?.[1];
  match = /^cat:(\d{1,15})$/.exec(command);
  if (mode || match) {
    const category=mode?1:Number(match[1]);
    const {results} = await env.DB.prepare(`SELECT c.*, r.cents, (SELECT count(*) FROM stock s
      WHERE s.days=c.id AND (s.request IS NULL OR EXISTS(
        SELECT 1 FROM invoices i WHERE i.id=-s.request AND i.charge IS NULL))) AS remaining
      FROM catalog c JOIN rates r ON r.days=c.id WHERE c.category=? ORDER BY c.id`).bind(category).all();
    const title=results[0]?.title ?? "Каталог";
    if(category===1 && !mode) return reply(`🎮 ${title}\n\nВыберите версию для своего устройства`,[
      ...oxideMenu(results),[button("← Каталог","/catalog")],
    ]);
    const items=mode?results.filter(c=>branch(c.id)===mode):results;
    const label=mode==="nonroot"?" · Non-Root":mode?" · ROOT":"";
    const prices=category===1?items.map(c=>`💵 ${c.name} · ${c.term} — ${usdt(c.cents)}`).join("\n"):"";
    return reply(`🎮 ${title}${label}${prices?"\n\n"+prices+"\n":""}\n${items.length?"Выберите товар":"Нет доступных товаров"}`,[
      ...items.map(c=>[button(`${c.name} · ${c.term}${rub(c.id)} · ${c.remaining} шт.`,`item:${c.id}:1`)]),
      [mode?button("← К версиям","cat:1"):button("← Каталог","/catalog")],
    ]);
  }
  match = /^item:(\d{1,15}):(\d{1,2})$/.exec(command);
  if (match) {
    const variant = Number(match[1]);
    const item = await env.DB.prepare(`SELECT c.*,r.cents,
      (SELECT count(*) FROM stock WHERE request IS NULL AND days=c.id) AS available,
      (SELECT count(*) FROM stock s JOIN invoices i ON i.id=-s.request
        WHERE s.days=c.id AND i.charge IS NULL) AS reserved,
      EXISTS(SELECT 1 FROM vip_group WHERE id=1) AS vip
      FROM catalog c JOIN rates r ON r.days=c.id WHERE c.id=?`).bind(variant).first();
    if (!item) return reply("Товар недоступен.",[[button("← Каталог","/catalog")]]);
    const cryptoLabel=(provider,n)=>`💎 ${provider} (автовыдача) · ${usdt(item.cents*n)}`;
    const sbp=n=>rub(variant,n)?[[button("Оплатить по СБП"+rub(variant,n),`sbp:${variant}:${n}`)]]:[];
    const review=reviewFor(env,variant);
    const back=item.category===1?`oxide:${branch(variant)}`:`cat:${item.category}`;
    const showProduct=async (text,rows)=>{
      if (review) {
        if(callback && !receipt && (message.video || message.photo || message.animation))
          return updateCard(env,message,buyer,text,rows,review);
        try {
          return await telegram(env,"sendVideo",{chat_id:buyer,video:review,caption:text,
            supports_streaming:true,reply_markup:inline(rows)});
        } catch {
          // Preserve the product card if Telegram cannot send the review.
        }
      }
      return reply(text,rows);
    };
    const stars = Math.max(1,Math.floor((item.cents*55+35)/70));
    if (item.available<1) {
      const open=await pending();
      const watching=await env.DB.prepare("SELECT 1 FROM watchers WHERE buyer=? AND days=?").bind(buyer,variant).first();
      const rows=[
        ...(open?.days===variant ? [[button("Открыть мой счёт","pending")]] : []),
        [watching?button("Отключить уведомление",`unwatch:${variant}`):button("Сообщить о поступлении",`watch:${variant}`)],
        [button("Обновить",`item:${variant}:1`)],[button("← Назад",back)],
      ];
      const status=item.reserved ? `Остаток · ${item.reserved} шт.\nВсе ключи зарезервированы до оплаты или закрытия счёта.` : "🔴 Ключи закончились.";
      const crypto=[];
      if(env.CRYPTO_PAY_TOKEN) crypto.push(button(cryptoLabel("CryptoBot",1),"soldout:crypto"));
      if(env.XROCKET_TOKEN) crypto.push(button(cryptoLabel("xRocket",1),"soldout:rocket"));
      rows.unshift(...sbp(1),...crypto.map(key=>[key]),[button("Telegram Stars","soldout:stars")]);
      const text=`💎 ${item.name} · ${item.term}\n💵 За ключ · ${usdt(item.cents)}${rub(variant)} · ${stars} ⭐\n\n${info(item)}\n${status}`;
      return showProduct(text,rows);
    }
    const qty = Math.max(1,Math.min(Number(match[2]),10,item.available));
    const rows = [[button("−",`item:${variant}:${qty-1}`),button(`${qty} шт.`,command),button("+",`item:${variant}:${qty+1}`)]];
    rows.push(...sbp(qty));
    for (const provider of allowed) {
      if (provider==="Stars" || (provider==="CryptoBot" ? env.CRYPTO_PAY_TOKEN : env.XROCKET_TOKEN)) {
        let key=button(provider==="Stars"?"Telegram Stars":cryptoLabel(provider,qty),`buy:${provider}:${variant}:${qty}`);
        if (provider==="Stars") {
          try {
            const invoice=await shop.newInvoice({buyer,variant,quantity:qty,provider:null,now:clock()});
            if (!invoice) continue;
            key={text:"Telegram Stars",url:await invoiceLink(env,invoice),icon_custom_emoji_id:STAR};
          } catch {
            continue;
          }
        }
        rows.push([key]);
      }
    }
    rows.push([button("← Назад",back)]);
    const paymentKeys=rows.flat();
    const hasStars=paymentKeys.some(key=>key.text==="Telegram Stars");
    const hasCrypto=paymentKeys.some(key=>/^buy:(CryptoBot|xRocket):/.test(key.callback_data??""));
    const cost=count=>[rub(variant,count).slice(3),...(hasStars?[`${stars*count} ⭐`]:[]),
      ...(hasCrypto?[usdt(item.cents*count)]:[])].filter(Boolean).join(" или ");
    const detail=info(item);
    const text=rub(variant) || hasStars || hasCrypto
      ? `💎 ${item.name} · ${item.term}\n🎮 ${item.title}\n\n💵 За ключ · ${cost(1)}\n🟢 В наличии · ${item.available+item.reserved} шт.\n\n📊 Итого · ${cost(qty)}\n${detail}\n\nВыберите способ оплаты ниже 👇`
      : "Не удалось открыть оплату. Обнови карточку товара.";
    return showProduct(text,rows);
  }
  match = /^buy:(Stars|CryptoBot|xRocket):(\d{1,15}):(\d{1,2})$/.exec(command);
  if (match && callback) {
    const [,,variant,quantity] = match;
    const provider = match[1] === "Stars" ? null : match[1];
    const invoice = await shop.newInvoice({buyer,variant:Number(variant),quantity:Number(quantity),provider,now:clock()});
    if (!invoice) {
      const open = provider && await pending();
      if (open) return showPending(open,button("← К товару",`item:${variant}:${quantity}`),true);
      return reply("Счёт недоступен. Обнови карточку товара.",[[menu]]);
    }
    let link;
    if (!provider) {
      link = await invoiceLink(env,invoice);
    } else {
      try {
        const external = await createCryptoInvoice(env,provider,invoice);
        if (!await shop.attachCryptoInvoice(invoice.id,provider,external.external,external.link)) {
          throw new Error("Could not register provider invoice");
        }
        link = external.link;
      } catch {
        await shop.releaseUnsubmittedInvoice(invoice.id);
        return reply("Не удалось открыть счёт. Попробуйте снова.",[[menu]]);
      }
    }
    const back=button("← К товару",`item:${variant}:${quantity}`);
    if (provider) return showPending({...invoice,provider,link},back,true);
    return updateCard(env,message,buyer,`Оплата · ${invoice.amount} ⭐`,[
      [{text:"Telegram Stars",url:link}],[back],
    ]);
  }
}

export default {
  async fetch(request,env) {
    const path = new URL(request.url).pathname;
    if (Object.hasOwn(documents,path)) return new Response(`<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FaustShop · ${path==="/terms"?"Пользовательское соглашение":"Политика конфиденциальности"}</title>
<style>body{font:17px/1.6 system-ui;margin:2em auto;max-width:44rem;padding:0 1rem;color:#221b26;background:#fffbfa}h1{font-size:clamp(21px,5vw,34px);line-height:1.2}a{color:#922146}blockquote{margin:0}</style>
<a href="https://t.me/FaustShop_agent">FaustShop</a> · <a href="https://t.me/Desertvo">Поддержка @Desertvo</a>
<main>${documents[path]}</main></html>`,{headers:{"Content-Type":"text/html; charset=utf-8","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"}});
    if (path === "/shop") return webCheckout(request,env);
    if (path === "/health" && request.method === "GET") {
      await env.DB.prepare("SELECT 1 FROM rates LIMIT 1").first();
      return Response.json({status:"ok"});
    }
    if (path !== "/telegram" || request.method !== "POST") return new Response(null,{status:404});
    if (!env.WEBHOOK_SECRET || request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response(null,{status:403});
    }
    const update = await request.json().catch(()=>null);
    if (!Number.isSafeInteger(update?.update_id)) return new Response(null,{status:400});
    const owner = crypto.randomUUID();
    const claimed = await env.DB.prepare(`INSERT INTO telegram_updates(update_id,owner,lease_until)
      VALUES(?,?,?) ON CONFLICT(update_id) DO UPDATE SET owner=excluded.owner,lease_until=excluded.lease_until
      WHERE telegram_updates.handled_at IS NULL AND telegram_updates.lease_until<=?`)
      .bind(update.update_id,owner,clock()+60,clock()).run();
    if (claimed.meta.changes !== 1) {
      const existing = await env.DB.prepare("SELECT handled_at FROM telegram_updates WHERE update_id=?")
        .bind(update.update_id).first();
      return new Response(null,{status:existing?.handled_at ? 200 : 503});
    }
    try {
      await handleUpdate(env,update);
      await env.DB.prepare("UPDATE telegram_updates SET handled_at=? WHERE update_id=? AND owner=?")
        .bind(clock(),update.update_id,owner).run();
      return Response.json({ok:true});
    } catch {
      await env.DB.prepare("DELETE FROM telegram_updates WHERE update_id=? AND owner=? AND handled_at IS NULL")
        .bind(update.update_id,owner).run();
      return new Response(null,{status:503});
    }
  },
  async scheduled(_event,env) {
    const shop = new ShopOrders(env.DB);
    const now = clock();
    await shop.sweepExpired(now);
    await env.DB.prepare("DELETE FROM telegram_updates WHERE handled_at < ?").bind(now - 604800).run();
    const pending = await env.DB.prepare(`SELECT i.*,w.provider,w.external FROM web_orders w
      JOIN invoices i USING(id) WHERE w.state='pending' ORDER BY w.id LIMIT 10`).all();
    for (const invoice of pending.results) {
      try {
        await reconcileCrypto(env,shop,invoice);
      } catch {
        console.error("Payment check unavailable",invoice.id);
      }
    }
    const notices = await env.DB.prepare(`SELECT n.charge,s.rowid AS number,s.buyer,v.name,v.term
      FROM notices n JOIN sales s USING(charge) LEFT JOIN invoices i USING(charge)
      LEFT JOIN variants v ON v.id=i.days ORDER BY s.rowid LIMIT 3`).all();
    if (Number(env.ADMIN_ID)>0) {
      for (const notice of notices.results) {
        try {
          await show(env,Number(env.ADMIN_ID),`Новая продажа · №${notice.number}\n${notice.name ?? ""} ${notice.term ?? ""}\nПокупатель · ${notice.buyer}`,[[button("Все заказы","admin:orders:0")]]);
          await env.DB.prepare("DELETE FROM notices WHERE charge=?").bind(notice.charge).run();
        } catch {
          console.error("Sale notice pending",notice.number);
          break;
        }
      }
    }
    const broadcasts=await env.DB.prepare(`SELECT q.message,q.buyer,j.owner FROM broadcast_recipients q
      JOIN broadcast_jobs j USING(message) ORDER BY j.created,q.buyer LIMIT 3`).all();
    for (const row of broadcasts.results) {
      try {
        const denied=await env.DB.prepare("SELECT 1 FROM blocked WHERE uid=?").bind(row.buyer).first();
        if (!denied) await telegram(env,"forwardMessage",{chat_id:row.buyer,from_chat_id:row.owner,message_id:row.message});
        await env.DB.prepare("DELETE FROM broadcast_recipients WHERE message=? AND buyer=?").bind(row.message,row.buyer).run();
      } catch {
        console.error("Broadcast pending",row.message);
      }
    }
    const subscriptions=await env.DB.prepare(`SELECT w.buyer,w.days,c.name,c.term FROM watchers w
      JOIN catalog c ON c.id=w.days WHERE EXISTS(SELECT 1 FROM stock WHERE request IS NULL AND days=w.days)
      AND NOT EXISTS(SELECT 1 FROM blocked WHERE uid=w.buyer) LIMIT 3`).all();
    for (const row of subscriptions.results) {
      try {
        await show(env,row.buyer,`${row.name} · ${row.term} снова в наличии.`,[[button("Открыть товар",`item:${row.days}:1`)]]);
        await env.DB.prepare("DELETE FROM watchers WHERE buyer=? AND days=?").bind(row.buyer,row.days).run();
      } catch {
        console.error("Restock notice pending");
      }
    }
    const unshipped = await env.DB.prepare(`SELECT i.id,i.buyer FROM sales s JOIN invoices i USING(charge)
      WHERE s.delivered=0 AND s.refunded=0 ORDER BY i.id LIMIT 5`).all();
    for (const order of unshipped.results) {
      try {
        await deliverInvoice(env,order.id,order.buyer);
      } catch {
        console.error("Delivery pending",order.id);
      }
    }
  },
};
