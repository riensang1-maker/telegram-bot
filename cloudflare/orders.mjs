// Storage for authenticated payment handlers. D1 batch executes atomically.
const VIP = "vip:phantom";
const reservedCount = "(SELECT count(*) FROM stock WHERE request=-i.id AND days=i.days)";
const providerNames = new Set(["CryptoBot", "xRocket"]);

export class ShopOrders {
  constructor(db) {
    this.db = db;
  }

  statement(sql, ...values) {
    return this.db.prepare(sql).bind(...values);
  }

  async newInvoice({buyer, variant, quantity, provider, now}) {
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 10 ||
        (provider && !providerNames.has(provider))) return null;
    const payload = (provider ? "web:" : "fs:") + crypto.randomUUID().replaceAll("-", "");
    const result = await this.db.batch([
      this.statement(`INSERT INTO invoices(payload,buyer,days,qty,amount,vip,expires,checkout)
        SELECT ?,?,c.id,?,CASE WHEN ? THEN r.cents ELSE max(1,(r.cents*55+35)/70) END*?,
          EXISTS(SELECT 1 FROM vip_group WHERE id=1),?,?
        FROM catalog c JOIN rates r ON r.days=c.id
        WHERE c.id=? AND NOT EXISTS (SELECT 1 FROM blocked WHERE uid=?)
          AND EXISTS (SELECT 1 FROM products WHERE active=1 AND file=?)
          AND (SELECT count(*) FROM stock WHERE request IS NULL AND days=c.id)>=?
          AND (NOT ? OR NOT EXISTS (
            SELECT 1 FROM invoices i LEFT JOIN web_orders w ON w.id=i.id
            WHERE i.buyer=? AND i.payload LIKE 'web:%' AND i.charge IS NULL
              AND (w.state='pending' OR (w.id IS NULL AND i.expires>?))
          ))`, payload,buyer,quantity,Boolean(provider),quantity,now+900,provider?payload:null,
        variant,buyer,VIP,quantity,Boolean(provider),buyer,now),
      this.statement(`UPDATE stock SET request=-(SELECT id FROM invoices WHERE payload=?)
        WHERE ? AND changes()=1 AND request IS NULL AND rowid IN (
          SELECT rowid FROM stock WHERE request IS NULL AND days=? ORDER BY rowid LIMIT ?
        )`,payload,Boolean(provider),variant,quantity),
      this.statement("SELECT * FROM invoices WHERE payload=?",payload),
    ]);
    return result[2].results[0] ?? null;
  }

  async attachCryptoInvoice(id, provider, external, link) {
    const result = await this.statement(`INSERT INTO web_orders(id,provider,external,link,state)
      SELECT id,?,?,?,'pending' FROM invoices i
      WHERE id=? AND payload LIKE 'web:%' AND charge IS NULL AND qty=${reservedCount}`,
      provider,String(external),link,id).run();
    return result.meta.changes === 1;
  }

  async releaseUnsubmittedInvoice(id) {
    await this.db.batch([
      this.statement(`DELETE FROM invoices WHERE id=? AND charge IS NULL
        AND NOT EXISTS(SELECT 1 FROM web_orders WHERE id=?)`,id,id),
      this.statement("UPDATE stock SET request=NULL WHERE request=-? AND changes()=1",id),
    ]);
  }

  async sweepExpired(now) {
    const expired = `charge IS NULL AND expires<=? AND NOT EXISTS(
      SELECT 1 FROM web_orders WHERE web_orders.id=invoices.id
    )`;
    await this.db.batch([
      this.statement(`UPDATE stock SET request=NULL WHERE request IN (
        SELECT -id FROM invoices WHERE ${expired}
      )`,now),
      this.statement(`DELETE FROM invoices WHERE ${expired}`,now),
    ]);
  }

  async approveStars({payload, buyer, amount, currency, checkout}, now) {
    if (currency !== "XTR" || !payload.startsWith("fs:")) return false;
    const invoiceMatch = "payload=? AND buyer=? AND amount=? AND charge IS NULL";
    const result = await this.db.batch([
      this.statement(`UPDATE invoices AS i SET checkout=?,expires=?
        WHERE ${invoiceMatch} AND expires>? AND checkout IS NULL
          AND qty BETWEEN 1 AND 10
          AND NOT EXISTS (SELECT 1 FROM blocked WHERE uid=i.buyer)
          AND EXISTS (SELECT 1 FROM catalog JOIN rates ON rates.days=catalog.id
                      WHERE catalog.id=i.days AND max(1,(cents*55+35)/70)*i.qty=i.amount)
          AND EXISTS (SELECT 1 FROM products WHERE active=1 AND file=?)
          AND i.vip=EXISTS (SELECT 1 FROM vip_group WHERE id=1)
          AND (SELECT count(*) FROM stock WHERE request IS NULL AND days=i.days)>=i.qty`,
        checkout, now + 1800, payload, buyer, amount, now, VIP),
      this.statement(`UPDATE stock SET request=-(SELECT id FROM invoices WHERE payload=?)
        WHERE request IS NULL AND changes()=1 AND rowid IN (
          SELECT s.rowid FROM stock s JOIN invoices i ON i.days=s.days
          WHERE i.payload=? AND s.request IS NULL ORDER BY s.rowid
          LIMIT coalesce((SELECT qty FROM invoices WHERE payload=?),0)
        )`, payload, payload, payload),
      this.statement(`SELECT 1 AS approved FROM invoices AS i WHERE ${invoiceMatch}
        AND checkout=? AND expires>? AND qty=${reservedCount}`,
        payload, buyer, amount, checkout, now),
    ]);
    return result[2].results.length === 1;
  }

  async recordStars({payload, buyer, amount, currency, charge}) {
    if (currency !== "XTR" || !payload.startsWith("fs:") || !charge || charge.startsWith("web:")) {
      return null;
    }
    return this.recordPaid({payload, buyer, amount, charge, provider: null, external: null});
  }

  async recordCrypto({payload, buyer, amount, provider, external, status}) {
    if (!providerNames.has(provider) || status !== "paid" || !payload.startsWith("web:")) {
      return null;
    }
    return this.recordPaid({payload, buyer, amount, provider, external: String(external),
      charge: `web:${provider}:${external}`});
  }

  async recordPaid({payload, buyer, amount, charge, provider, external}) {
    const providerCheck = provider ? `AND EXISTS (
      SELECT 1 FROM web_orders w WHERE w.id=i.id AND w.provider=? AND w.external=? AND w.state='pending'
    )` : "";
    const statements = [
      this.statement(`UPDATE invoices AS i SET charge=?
        WHERE i.payload=? AND i.buyer=? AND i.amount=? AND i.checkout IS NOT NULL
          AND i.charge IS NULL AND i.qty BETWEEN 1 AND 10 AND i.qty=${reservedCount}
          AND NOT EXISTS (SELECT 1 FROM sales WHERE charge=?)
          AND EXISTS (SELECT 1 FROM products WHERE file=?)
          ${providerCheck}`,
        charge, payload, buyer, amount, charge, VIP, ...(provider ? [provider, external] : [])),
      this.statement(`INSERT INTO sales(charge,buyer,product)
        SELECT i.charge,i.buyer,(SELECT max(id) FROM products WHERE file=?)
        FROM invoices i WHERE i.payload=? AND i.charge=? AND changes()=1`, VIP, payload, charge),
    ];
    if (provider) {
      statements.push(this.statement(`UPDATE web_orders SET state='paid'
        WHERE provider=? AND external=? AND state='pending'
          AND id=(SELECT id FROM invoices WHERE payload=? AND charge=?)`, provider, external, payload, charge));
    }
    statements.push(this.statement(`SELECT s.rowid AS number,s.delivered,i.id,i.days,i.qty,i.vip
      FROM sales s JOIN invoices i ON i.charge=s.charge
      WHERE s.buyer=? AND i.buyer=? AND i.payload=? AND i.charge=? AND i.amount=?
        AND s.refunded=0 AND i.qty=${reservedCount}`, buyer, buyer, payload, charge, amount));
    const result = await this.db.batch(statements);
    return result.at(-1).results[0] ?? null;
  }

  async releaseCrypto({id, provider, external, status}) {
    if (!providerNames.has(provider) || !["cancelled", "expired"].includes(status)) return false;
    const results = await this.db.batch([
      this.statement(`UPDATE web_orders SET state=? WHERE id=? AND provider=? AND external=?
        AND state='pending' AND EXISTS (SELECT 1 FROM invoices WHERE id=? AND charge IS NULL)`,
        status, id, provider, String(external), id),
      this.statement("UPDATE stock SET request=NULL WHERE request=-? AND changes()=1", id),
    ]);
    return results[0].meta.changes === 1;
  }
}
