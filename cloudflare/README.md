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

The web storefront is available at `/shop`, with a one-time login code from Telegram.
The Worker also handles Telegram checkout, VIP approval, purchase history, catalog
and key management, stock alerts and queued broadcasts.

## Бесплатные ключи Faust

«🔑 Мои ключи» есть в главном меню и в профиле. Там пользователь создаёт себе бесплатный ключ Faust `FT_XXXX-XXXX`: 1 день с первого входа, 1 устройство, HWID. Он видит срок и HWID и сбрасывает привязку раз в 24 часа. Новый ключ можно создать, когда прежний истёк. Владелец создаёт ключи кнопкой «🔑 Создать ключ» в админке. Платные товары и склад это не затрагивает.

Ключи выдаёт сервер лицензий (`yisang`) через service binding `LICENSES` (service `yisang`, entrypoint `Shop`). Таблицы `faust_keys` и `key_resets` описаны в `schema.sql`. Логика в `keys.mjs` (`withKeys`): она обрабатывает только те обновления, которые магазин уже принял и отметил обработанными.

При деплое через API-коннектор к задеплоенному бандлу применяется `patch-bundle.js` (три кнопки), а `keys.mjs`, `fulfillment.mjs` и `emoji.mjs` кладутся рядом отдельными модулями. Тесты: `FAUSTSHOP_PYTHON=... node --test cloudflare/keys.test.mjs`. С `KEYS_APP=<entry.mjs>` тот же тест проверяет собранную композицию.
