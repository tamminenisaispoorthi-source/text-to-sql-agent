-- Least-privilege role the API connects as. Even if every application-level
-- check failed, this role cannot modify data or run long queries.
-- The password is for local development only; use a secret manager in production.

CREATE ROLE analyst_ro WITH LOGIN PASSWORD 'analyst_ro_pw';

GRANT CONNECT ON DATABASE analytics TO analyst_ro;
GRANT USAGE ON SCHEMA public TO analyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst_ro;

ALTER ROLE analyst_ro SET default_transaction_read_only = on;
ALTER ROLE analyst_ro SET statement_timeout = '5s';
