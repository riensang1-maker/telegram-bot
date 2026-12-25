const providers = {
  CryptoBot: {
    base: "https://pay.crypt.bot/api/",
    credential: env => ["Crypto-Pay-API-Token", env.CRYPTO_PAY_TOKEN],
  },
  xRocket: {
    base: "https://pay.api.xrocket.exchange/api/v1/",
    credential: env => ["Authorization", env.XROCKET_TOKEN && `Bearer ${env.XROCKET_TOKEN}`],
  },
};

export async function callProvider(env, provider, endpoint, payload, request = fetch) {
  const config = Object.hasOwn(providers, provider) && providers[provider];
  if (!config) throw new Error("Unsupported payment provider");
  const [header, token] = config.credential(env);
  if (!token) throw new Error("Payment provider is not configured");
  const response = await request(new URL(endpoint, config.base), {
    method: payload ? "POST" : "GET",
    headers: {[header]: token, "User-Agent":"FaustShop-Checkout/1.0", accept: "application/json", "content-type": "application/json"},
    body: payload && JSON.stringify(payload),
    redirect: "error",
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error("Payment provider request failed");
  const data = await response.json();
  if (provider === "CryptoBot") {
    if (!data.ok) throw new Error("CryptoBot rejected the request");
    return data.result;
  }
  return data;
}

function parseCents(amount) {
  const match = /^(\d{1,12})(?:\.(\d+))?$/.exec(String(amount));
  if (!match || /[1-9]/.test((match[2] ?? "").slice(2))) return null;
  return Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0").slice(0, 2));
}

export async function readCryptoStatus(env, invoice, request = fetch) {
  const {provider, external, payload, amount} = invoice;
  const ident = String(external);
  const cryptoBot = provider === "CryptoBot";
  const params = new URLSearchParams(cryptoBot ? {invoice_ids:ident} : {invoiceId:ident});
  const response = await callProvider(env, provider, `${cryptoBot ? "getInvoices" : "invoice"}?${params}`, undefined, request);
  const data = cryptoBot ? response.items?.[0] : response;
  if (!data || String(cryptoBot ? data.invoice_id : data.id) !== ident
      || (cryptoBot ? data.asset : data.priceCurrency) !== "USDT"
      || (cryptoBot ? data.payload : data.clientInvoiceId) !== payload
      || parseCents(cryptoBot ? data.amount : data.priceAmount) !== amount) {
    throw new Error("Provider invoice does not match the shop invoice");
  }
  return data.status;
}

export async function reconcileCrypto(env, shop, invoice, request = fetch) {
  const status = await readCryptoStatus(env, invoice, request);
  if (status === "paid") return shop.recordCrypto({...invoice, status});
  if (status === "expired" || status === "cancelled") {
    await shop.releaseCrypto({...invoice, status});
  }
  return null;
}

export async function createCryptoInvoice(env, provider, invoice, request = fetch) {
  const amount = (invoice.amount / 100).toFixed(2);
  const description = "FaustShop · Ключи";
  const cryptoBot = provider === "CryptoBot";
  const data = await callProvider(env, provider, cryptoBot ? "createInvoice" : "invoices", cryptoBot
    ? {description, payload:invoice.payload, asset:"USDT", amount, expires_in:900}
    : {description, clientInvoiceId:invoice.payload, priceCurrency:"USDT", priceAmount:amount,
      payCurrencies:["USDT"], numPayments:1, expiresIn:900000}, request);
  const external = cryptoBot ? data.invoice_id : data.id;
  const link = new URL(cryptoBot ? data.bot_invoice_url : data.links?.telegramBotLink);
  if (external == null || link.protocol !== "https:" ||
      !["t.me", "pay.xrocket.tg", "pay.crypt.bot"].includes(link.hostname)) {
    throw new Error("Unexpected provider invoice link");
  }
  return {external:String(external),link:link.href};
}

export async function cancelCryptoInvoice(env, shop, invoice, request = fetch) {
  const state=await readCryptoStatus(env,invoice,request);
  if (state==="paid") {
    await shop.recordCrypto({...invoice,status:state});
    return false;
  }
  if (state==="expired" || state==="cancelled") return shop.releaseCrypto({...invoice,status:state});
  if (state!=="active") return false;
  if (invoice.provider==="CryptoBot") {
    const deleted=await callProvider(env,"CryptoBot","deleteInvoice",{invoice_id:Number(invoice.external)},request);
    if (deleted!==true) return false;
  } else {
    const url=new URL("invoice",providers.xRocket.base);
    url.searchParams.set("invoiceId",invoice.external);
    const response=await request(url,{method:"DELETE",headers:{Authorization:`Bearer ${env.XROCKET_TOKEN}`},
      redirect:"error",signal:AbortSignal.timeout(8000)});
    if (![200,204].includes(response.status)) return false;
  }
  return shop.releaseCrypto({...invoice,status:"cancelled"});
}
