export const TESTAROSSA=8;
export const branch=id=>id===TESTAROSSA?"nonroot":"root";
export function reviewFor(env,id){
  if(id===TESTAROSSA) return env.TESTAROSSA_REVIEW_FILE_ID;
  if(id===1 || id===7) return env.PRODUCT_REVIEW_FILE_ID;
}
export function oxideMenu(items){
  return [["root","💎 ROOT"],["nonroot","💎 Non-Root"]]
    .filter(([key])=>items.some(item=>branch(item.id)===key))
    .map(([key,text])=>[{text,callback_data:"oxide:"+key}]);
}
