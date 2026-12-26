import { telegram } from "./fulfillment.mjs";
import { callProvider } from "./providers.mjs";
import worker from "./shop-worker.mjs";
import { withKeys } from "./keys.mjs";
const shop = withKeys(worker);
import banner from "./.banner-data.mjs";
export default {async fetch(request, env){
 const path=new URL(request.url).pathname;
 if(path==="/ready" && request.method==="POST" && request.headers.get("X-Telegram-Bot-Api-Secret-Token")===env.WEBHOOK_SECRET){
  const checks=await Promise.allSettled([telegram(env,"getMe",{}),callProvider(env,"CryptoBot","getMe"),callProvider(env,"xRocket","app-info")]);
  return Response.json({telegram:checks[0].status==="fulfilled",cryptobot:checks[1].status==="fulfilled",xrocket:checks[2].status==="fulfilled"});
 }
 return shop.fetch(request,Object.assign(Object.create(env),{BANNER_BASE64:banner}));},scheduled(event,env){return shop.scheduled(event,env);}};
