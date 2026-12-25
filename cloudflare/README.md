# FaustShop on Cloudflare Workers

`production-entry.mjs` is the deployed Telegram application entry point. Build it with
`cloudflare/build-production.sh` and esbuild. The build includes the existing banner.

The Worker uses the `DB` binding, encrypted secrets `BOT_TOKEN`, `CRYPTO_PAY_TOKEN`,
`XROCKET_TOKEN`, `WEBHOOK_SECRET`, and configuration `ADMIN_ID`, `SUPPORT` and
`CHANNEL_URL`. The cron schedule is `* * * * *`. A webhook is registered at
`/telegram`. Never run a second poller against the same bot token and sales database.

Use `export_d1.py` to generate an SQLite snapshot for a fresh D1 database.
Add `schema.sql` for Workers-specific delivery claims and update deduplication.
The snapshot is private shop data and must stay outside version control.
`import-entry.mjs` is a temporary, authenticated cutover Worker. Replace it with the
production entry point immediately after the snapshot has been verified.

Run the migration tests with Node 24 and the Python environment that has
`requirements-web.txt` installed:

```sh
FAUSTSHOP_PYTHON=/path/to/venv/bin/python node --test cloudflare/*.test.mjs
```

The Flask web storefront and the legacy Telegram broadcast and inventory alert flows
remain in the Python version. They are outside the deployed Worker. The Worker retains
Telegram checkout, VIP approval, purchase history, catalog and key management.
