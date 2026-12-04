# Shared Supabase database

The team shares ONE PostgreSQL database hosted on Supabase. It is already created,
migrated and seeded. You only need to point your `backend/.env` at it.

## Connect (every teammate)

Replace the `POSTGRES_*` lines in `backend/.env` with:

    POSTGRES_DB=postgres
    POSTGRES_USER=postgres.vzylsnrqziznbflacedm
    POSTGRES_PASSWORD=<ask in the team group chat>
    POSTGRES_HOST=aws-0-ap-northeast-1.pooler.supabase.com
    POSTGRES_PORT=6543
    POSTGRES_SSLMODE=require
    POSTGRES_CONN_MAX_AGE=0

Keep a copy of your old `.env` (for example `.env.local`) if you want to switch back to a
local database later. `.env` and `.env.*` are git-ignored: never commit the password.

Then run the backend as usual: `python manage.py runserver`.
Check: `GET /api/health/` returns `"database": "connected"`.

## Rules for the shared database

- Do NOT create a new Supabase project.
- Do NOT run `seed_products`, `link_product_images` or `seed_demo_users`: the data is
  already there (29 products, demo accounts `customer@`, `sales@`, `product@`,
  `support@demo.com`, password `Demo1234`).
- Do NOT run `flush`, drop tables or reset migrations: it deletes everyone's data.
- New migration? After it is merged to `main`, ONE person runs `python manage.py migrate`
  and tells the group.
- Run tests against your LOCAL Postgres, not Supabase. `manage.py test` creates a separate
  test database, which is slow on Supabase and the free tier may refuse it.

## Troubleshooting

- Cannot connect / timeout: free projects pause after a week without use. Open the
  Supabase dashboard and press "Restore".
- Password authentication failed: check `POSTGRES_USER` includes the `.vzylsnrqziznbflacedm`
  part and the password has no extra spaces.
- Use the session pooler host above, not `db.<ref>.supabase.co` (that one is IPv6-only and
  fails on most home/campus networks).
- Use port 6543 (transaction pooler) with `POSTGRES_CONN_MAX_AGE=0`. Port 5432 (session
  pooler) allows only 15 connections for the whole team and fails with
  `EMAXCONNSESSION max clients reached`. Settings turn off server-side cursors on 6543.
