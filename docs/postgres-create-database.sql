-- Run as a PostgreSQL administrator in the postgres database.
-- Set the password interactively with: \password potla_admin
-- Do not put a real password in this file or in source control.
CREATE ROLE potla_admin
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION;

CREATE DATABASE potla_los_lms
    OWNER potla_admin
    ENCODING 'UTF8';

REVOKE ALL ON DATABASE potla_los_lms FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE potla_los_lms TO potla_admin;
