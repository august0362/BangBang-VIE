-- Connect to the game database as its owner after migrate or restore.
-- Supply the runtime role with psql -v runtime_role=bb_vie_runtime.
\set ON_ERROR_STOP on
SELECT current_database() AS db_name \gset
REVOKE CONNECT,TEMPORARY ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO :"runtime_role";
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"runtime_role";
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO :"runtime_role";
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO :"runtime_role";
REVOKE INSERT,UPDATE,DELETE ON _bb_sqlite_manifest_v1 FROM :"runtime_role";
SELECT format('REVOKE INSERT,UPDATE,DELETE ON TABLE public.%I FROM %I;', tablename, :'runtime_role')
FROM pg_tables WHERE schemaname='public' AND left(tablename,7)='client_' \gexec
