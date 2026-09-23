-- seed_local_auth_user.sql — LOCAL DEV ONLY.
--
-- The dashboard signs users in against an `app_user` table reached through
-- NEURO_DATABASE_URL. In production that is an EXTERNAL user store; for the
-- docker-compose stack NEURO_DATABASE_URL defaults to the compose PostgreSQL,
-- so this script creates the table (same shape the dashboard expects, see
-- apps/dashboard/lib/auth/users.ts) and upserts one account.
--
-- Usage (password is supplied at run time, never committed):
--   docker compose exec -T postgres psql -U aep -d aep \
--     -v email='admin@example.com' -v password='choose-a-password' \
--     -f - < scripts/seed_local_auth_user.sql
--
-- pgcrypto's crypt(..., gen_salt('bf', 12)) emits a $2a$ bcrypt hash, which the
-- dashboard's bcryptjs compare accepts.

\set ON_ERROR_STOP on

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS app_user (
    user_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email          varchar(255) NOT NULL UNIQUE,
    password_hash  varchar(255) NOT NULL,
    is_super_admin boolean NOT NULL DEFAULT false,
    is_active      boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now()
);

INSERT INTO app_user (email, password_hash, is_super_admin, is_active)
VALUES (lower(:'email'), crypt(:'password', gen_salt('bf', 12)), true, true)
ON CONFLICT (email) DO UPDATE
    SET password_hash = EXCLUDED.password_hash,
        is_active     = true;

SELECT email, is_super_admin, is_active, created_at FROM app_user WHERE email = lower(:'email');
