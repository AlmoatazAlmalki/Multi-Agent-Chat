-- Migration 001: per-user GitHub OAuth connection.
-- init.sql only runs on an EMPTY volume, so apply this to an already-running database:
--   docker compose exec -T postgres psql -U masp -d masp -f - < backend/db/migrations/001_github_oauth.sql
-- Idempotent: safe to run more than once.
ALTER TABLE users ADD COLUMN IF NOT EXISTS github_login     TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS github_token_enc TEXT;
