import { telegramPresentation } from "./emoji.mjs";
export async function telegram(env, method, body, request = fetch, fallback = false) {
  if (!env.BOT_TOKEN) throw new Error("Missing Telegram configuration");
  const styled = ["sendMessage","sendPhoto","sendVideo","editMessageText","editMessageCaption"].includes(method);
  const original=body;
  if (styled) body=telegramPresentation(body,fallback);
  const media = body instanceof FormData;
  const response = await request(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method:"POST", headers:media ? undefined : {"content-type":"application/json"}, body:media ? body : JSON.stringify(body),
    redirect:"error", signal:AbortSignal.timeout(8000),
  });
  const data = await response.json().catch(() => null);
  if (styled && !fallback && response.status===400 &&
      /custom.?emoji|entit|button|reply markup/i.test(data?.description ?? "")) {
    return telegram(env,method,original,request,true);
  }
  if (!response.ok || !data?.ok) throw new Error(`Telegram ${method} failed (${response.status}): ${data?.description ?? ""}`);
  return data.result;
}

export async function deliverInvoice(env, invoiceId, buyer, {resend=false, send=telegram}={}) {
  const db = env.DB;
  const owner = crypto.randomUUID();
  const now = Math.floor(Date.now()/1000);
  const [claim, invoiceResult, keysResult] = await db.batch([
    db.prepare(`INSERT INTO delivery_claims(invoice_id,owner,expires)
      SELECT i.id,?,? FROM invoices i JOIN sales s ON s.charge=i.charge
      WHERE i.id=? AND i.buyer=? AND s.buyer=? AND s.refunded=0 AND (? OR s.delivered=0)
      ON CONFLICT(invoice_id) DO UPDATE SET owner=excluded.owner,expires=excluded.expires
      WHERE delivery_claims.expires<=?`).bind(owner,now+60,invoiceId,buyer,buyer,resend,now),
    db.prepare(`SELECT i.*,s.rowid AS number,v.name,v.term,g.chat AS vip_chat
      FROM invoices i JOIN sales s ON s.charge=i.charge
      JOIN delivery_claims d ON d.invoice_id=i.id AND d.owner=?
      LEFT JOIN variants v ON v.id=i.days LEFT JOIN vip_group g ON g.id=1
      WHERE i.id=? AND i.buyer=? AND s.buyer=? AND s.refunded=0`).bind(owner,invoiceId,buyer,buyer),
    db.prepare(`SELECT code FROM stock JOIN delivery_claims d ON stock.request=-d.invoice_id
      JOIN invoices i ON i.id=d.invoice_id AND i.days=stock.days
      WHERE d.owner=? AND d.invoice_id=? ORDER BY stock.rowid`).bind(owner,invoiceId),
  ]);
  if (claim.meta.changes !== 1) return false;
  try {
    const invoice = invoiceResult.results[0];
    const codes = keysResult.results.map(row=>row.code);
    if (!invoice || codes.length !== invoice.qty) return false;
    const keyboard = codes.map((code,index)=>[{
      text:codes.length===1?"Скопировать ключ":`Ключ №${index+1}`,
      copy_text:{text:code},
    }]);
    if (invoice.vip && invoice.vip_chat) {
      try {
        const invite = await send(env,"createChatInviteLink",{chat_id:invoice.vip_chat,
          creates_join_request:true,expire_date:now+3600});
        if (invite?.invite_link) keyboard.push([{text:"Вступить в VIP-группу",url:invite.invite_link}]);
      } catch {
        // Preserve key delivery when Telegram cannot create the optional invite.
      }
    }
    keyboard.push([{text:"Мои покупки",callback_data:"/orders"}]);
    const amount = invoice.payload.startsWith("fs:")
      ? `${invoice.amount} ⭐` : `${(invoice.amount/100).toFixed(2)} USDT`;
    const text = `✔️ Заказ №${invoice.number}\n\n💎 ${invoice.name ?? "Ключ"} · ${invoice.term ?? ""}\n`
      + `Оплачено · ${amount}\n\n${codes.join("\n")}\n\nПовторная выдача доступна в «Моих покупках».`;
    const firstCode=text.indexOf("\n\n",text.indexOf("Оплачено"))+2;
    let offset=firstCode;
    const codeSpans=codes.map(code=>{
      const span={type:"code",offset,length:code.length};
      offset+=code.length+1;
      return span;
    });
    await send(env,"sendMessage",{chat_id:buyer,text,entities:codeSpans,reply_markup:{inline_keyboard:keyboard}});
    await db.prepare(`UPDATE sales SET delivered=1 WHERE charge=? AND refunded=0
      AND EXISTS(SELECT 1 FROM delivery_claims WHERE invoice_id=? AND owner=?)`)
      .bind(invoice.charge,invoiceId,owner).run();
    return true;
  } finally {
    await db.prepare("DELETE FROM delivery_claims WHERE invoice_id=? AND owner=?").bind(invoiceId,owner).run();
  }
}


export const STAR = "5438496463044752972";

export function starEntities(text) {
  return [...text.matchAll(/⭐/g)].map(match=>({
    type:"custom_emoji",offset:match.index,length:1,custom_emoji_id:STAR,
  }));
}

// Telegram can return another file_id for the same video. Choose by destination.
export async function editVideo(env,chat_id,message_id,video,caption,rows,entities=[]) {
  for(const fallback of [false,true]){
    const styled=telegramPresentation({caption,caption_entities:entities,reply_markup:{inline_keyboard:rows}},fallback);
    try {
      return await telegram(env,"editMessageMedia",{chat_id,message_id,reply_markup:styled.reply_markup,
        media:{type:"video",media:video,caption,caption_entities:styled.caption_entities,supports_streaming:true}});
    } catch(error){
      if(/message is not modified/i.test(error.message)) return;
      if(fallback || !/custom.?emoji|entit|button|reply markup/i.test(error.message)) throw error;
    }
  }
}
