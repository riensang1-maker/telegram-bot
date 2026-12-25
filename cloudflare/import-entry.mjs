// Installed only for the cutover. A fresh database accepts one atomic snapshot.
export default {
  async fetch(request,env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return Response.json({status:"standby"});
    if (request.method !== "POST" || url.pathname !== "/import") return new Response(null,{status:404});
    if (!env.IMPORT_SECRET || request.headers.get("Authorization") !== `Bearer ${env.IMPORT_SECRET}`) {
      return new Response(null,{status:403});
    }
    const initialized=await env.DB.prepare("SELECT 1 FROM sqlite_schema WHERE name='invoices'").first();
    if (initialized) return new Response(null,{status:409});
    const raw=await request.text();
    if (raw.length>4000000) return new Response(null,{status:413});
    let statements;
    try { statements=JSON.parse(raw); } catch { return new Response(null,{status:400}); }
    if (!Array.isArray(statements) || statements.length>1000 ||
        statements.some(sql=>typeof sql!=="string" || !/^(CREATE|INSERT|DELETE FROM sqlite_sequence)\b/i.test(sql))) {
      return new Response(null,{status:400});
    }
    await env.DB.batch(statements.map(sql=>env.DB.prepare(sql)));
    const counts={};
    for (const table of ["stock","invoices","sales","vip_group","web_orders"]) {
      counts[table]=(await env.DB.prepare(`SELECT count(*) AS n FROM ${table}`).first()).n;
    }
    return Response.json({ok:true,counts});
  },
};
