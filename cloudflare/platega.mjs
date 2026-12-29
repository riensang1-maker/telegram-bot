const tariffs=new Map([[1,50],[7,250],[8,200]]);
export function rub(id,n=1){
  return tariffs.has(id)?` · ${tariffs.get(id)*n} ₽`:"";
}
// Moderation only. No transaction, reservation or fulfilment.
export function quote(id,n,buyer){
  const amount=tariffs.get(id)*n;
  if(!Number.isSafeInteger(buyer)||buyer<=0||!Number.isInteger(n)||n<1||n>10||
     !Number.isSafeInteger(amount)||amount<1||amount>10000) return null;
  return {paymentDetails:{paymentMethod:2,amount,currency:"RUB"},
    metadata:{user_email:buyer+"@telegram.org"}};
}
const site="https://faustshop.yisang.workers.dev";
export const links=[
  [{text:"Политика конфиденциальности",style:"primary",url:site+"/privacy"}],
  [{text:"Пользовательское соглашение",style:"primary",url:site+"/terms"}],
  [{text:"Поддержка · @Desertvo",style:"success",url:"https://t.me/Desertvo"}]
];
export function info(item){
  return `После оплаты бот пришлёт в Telegram ключ активации ${item.name} для ${item.title} на срок «${item.term}»${item.vip?" и приглашение в VIP-группу":""}. Каждая единица товара — отдельный ключ. Повторно открыть заказ можно в разделе «Мои покупки».`;
}
