export const icons = {
  "🖥":"5282843764451195532","🥺":"5197545864276495943",
  "✔️":"5206607081334906820","❌":"5210952531676504517","☺️":"5440739140347907722",
  "⭐":"5438496463044752972","🛍":"5229064374403998351","🎮":"5361741454685256344",
  "💵":"5409048419211682843","🟢":"5416081784641168838","🔒":"5296369303661067030",
  "💎":"5427168083074628963","📣":"5424818078833715060","⚙️":"5341715473882955310",
  "💬":"5443038326535759644","🔄":"5375338737028841420","📊":"5231200819986047254",
  "🔴":"5411225014148014586","🏠":"5416041192905265756",
};
const labels = {
  "Сообщить о поступлении":"📣","Отключить уведомление":"❌","Обновить":"🔄",
  "← Назад":"🎮","← К версиям":"🎮","← Каталог":"🖥","Открыть мой счёт":"💵",
  "Каталог":"🖥","Профиль":"🥺","Мои покупки":"🛍","Помощь":"💬","Наш канал":"📣",
  "Пополнить ключи":"✔️","Удалить ключи":"❌","Изменить цену":"💵","Название и срок":"⚙️",
  "Админ-панель":"⚙️","← Меню":"🏠","← Главное меню":"🏠","Все заказы":"📊","Статистика":"📊","Категории и товары":"🖥","Чёрный список":"🔒","Переслать клиентам":"📣",
  "CryptoBot":"💎","xRocket":"💎","Telegram Stars":"⭐","Вступить в VIP-группу":"🔒",
};

export function decorateKeyboard(markup) {
  return {...markup,inline_keyboard:markup.inline_keyboard.map(row=>row.map(key=>{
    const [prefix,...rest]=key.text.split(" ");
    const leading=rest.length && icons[prefix];
    const glyph=leading ? prefix : labels[key.text] ??
      (/^sbp:/.test(key.callback_data ?? "") ? "💵" :
        /^Ключ №|^Скопировать ключ$/.test(key.text) ? "💎" :
        /^cat:/.test(key.callback_data ?? "") ? "🎮" :
        /^item:/.test(key.callback_data ?? "") && key.text.includes(" · ") ? "💎" : null);
    if (!glyph) return key;
    return {...key,text:leading?rest.join(" "):key.text,icon_custom_emoji_id:icons[glyph],
      ...(glyph==="❌"?{style:"danger"}:["🥺","✔️","💵","📣"].includes(glyph)?{style:"success"}:{style:"primary"})};
  }))};
}

export function premiumEntities(text, existing=[]) {
  const spans=existing.filter(entity=>entity.type!=="custom_emoji");
  // Every glyph in icons, including ones added at run time (the owner's 🔑).
  const glyphs=new RegExp(Object.keys(icons).sort((a,b)=>b.length-a.length).map(glyph=>glyph.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).join("|"),"gu");
  for (const match of text.matchAll(glyphs)) {
    if (match[0]!=="⭐" && match.index>0 && text[match.index-1]!=="\n") continue;
    if (spans.some(e=>["code","pre"].includes(e.type) && match.index>=e.offset && match.index<e.offset+e.length)) continue;
    spans.push({type:"custom_emoji",offset:match.index,length:match[0].length,custom_emoji_id:icons[match[0]]});
  }
  return spans.sort((a,b)=>a.offset-b.offset);
}

export function telegramPresentation(body, fallback=false) {
  const plain = markup=>({...markup,inline_keyboard:markup.inline_keyboard.map(row=>row.map(key=>{
    const {icon_custom_emoji_id,style,...rest}=key;
    const glyph=Object.keys(icons).find(icon=>icons[icon]===icon_custom_emoji_id);
    return glyph?{...rest,text:glyph+" "+rest.text}:rest;
  }))});
  const markup = value=>fallback?plain(decorateKeyboard(value)):decorateKeyboard(value);
  const entities=(text,original=[])=>fallback ? original.filter(e=>e.type!=="custom_emoji") : premiumEntities(text,original);
  if (body instanceof FormData) {
    const copy=new FormData();
    for (const [key,value] of body) copy.append(key,value);
    if (copy.has("reply_markup")) copy.set("reply_markup",JSON.stringify(markup(JSON.parse(copy.get("reply_markup")))));
    if (copy.has("caption")) copy.set("caption_entities",JSON.stringify(entities(copy.get("caption"),JSON.parse(copy.get("caption_entities")??"[]"))));
    return copy;
  }
  const result={...body};
  if (result.reply_markup?.inline_keyboard) result.reply_markup=markup(result.reply_markup);
  if (result.text) result.entities=entities(result.text,result.entities);
  if (result.caption) result.caption_entities=entities(result.caption,result.caption_entities);
  return result;
}
