// Deploying through the Cloudflare API connector: the deployed bundle (worker.js) gets these three button insertions and runs
// under keys.mjs (entry: import bundle,{faustIcons}; export default withKeys(bundle,[faustIcons])). A build from production-entry.mjs
// already contains them.
function patchBundle(src){
  // esbuild writes non-ASCII as \uXXXX (uppercase hex, UTF-16 units).
  // esbuild: \uXXXX in the BMP, \u{XXXXX} above it (uppercase hex).
  const esc=s=>[...s].map(c=>{const p=c.codePointAt(0);return p<128?c:p>0xFFFF?'\\u{'+p.toString(16).toUpperCase()+'}':'\\u'+p.toString(16).toUpperCase().padStart(4,'0');}).join('');
  const re=s=>esc(s).replace(/[\\^$.*+?()[\]{}|\/]/g,'\\$&');
  const keys='[{text:"'+esc('🔑 Мои ключи')+'",callback_data:"/keys",style:"primary"}]';
  const edits=[
    [new RegExp('(\\[[\\w$]+\\('+re('"🖥 Каталог","/catalog")],')+')(\\[[\\w$]+\\('+re('"🥺 Профиль","/profile")]')+')','g'),'$1'+keys+',$2'],
    [new RegExp('('+re('"Мои покупки","/orders")],')+')(\\[[\\w$]+\\('+re('"Помощь","/paysupport")]')+')','g'),'$1'+keys+',$2'],
    [new RegExp('([\\w$]+)\\('+re('"Категории и товары","admin:cats")'),'g'),'$1("'+esc('🔑 Создать ключ')+'","mint:1"),$1("'+esc('Категории и товары')+'","admin:cats")'],
  ];
  for(const [pattern,replacement] of edits){
    const hits=src.match(pattern)?.length??0;
    if(hits!==1)throw new Error('bundle patch matched '+hits+': '+pattern);
    src=src.replace(pattern,(...m)=>replacement.replace(/\$(\d)/g,(_,n)=>m[Number(n)]));
  }
  // The bundle's icon table, exported so withKeys can put the owner's 🔑 icon into it.
  const table=[...src.matchAll(new RegExp('var ([\\w$]+)=\\{"'+re('🖥')+'":"5282843764451195532"','g'))];
  if(table.length!==1)throw new Error('bundle icon table matched '+table.length);
  return src+'\nexport{'+table[0][1]+' as faustIcons};\n';
}
export { patchBundle };
