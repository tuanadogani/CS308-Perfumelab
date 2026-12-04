# Notes for AI coding assistants

PerfumeLab: Django backend in `backend/`, React frontend in `frontend/`.

## Database

The team shares ONE Supabase PostgreSQL database. It is already migrated and seeded.
Setup and rules are in [backend/SUPABASE.md](backend/SUPABASE.md). In short:

- Connect by editing `backend/.env` only. Never commit `.env` or the database password.
- Do not create a new Supabase project.
- Do not run `seed_products`, `link_product_images`, `seed_demo_users`, `flush`, or anything
  that drops tables or resets migrations against the shared database.
- Run `python manage.py migrate` on the shared database only after the migration is merged
  to `main`.
- Run tests (`python manage.py test`) against a local PostgreSQL, not Supabase.
