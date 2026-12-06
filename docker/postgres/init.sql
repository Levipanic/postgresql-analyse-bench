\getenv collector_password COLLECTOR_PASSWORD
\getenv scheduler_password SCHEDULER_PASSWORD
\getenv trainer_password TRAINER_PASSWORD
\getenv api_password API_PASSWORD
\getenv bench_password BENCH_PASSWORD

CREATE ROLE collector LOGIN PASSWORD :'collector_password';
CREATE ROLE scheduler LOGIN PASSWORD :'scheduler_password';
CREATE ROLE forecast_trainer LOGIN PASSWORD :'trainer_password';
CREATE ROLE api_reader LOGIN PASSWORD :'api_password';
CREATE ROLE bench LOGIN PASSWORD :'bench_password';
GRANT pg_read_all_stats TO collector;

CREATE DATABASE workload;
CREATE DATABASE monitor;
REVOKE CONNECT, TEMPORARY ON DATABASE workload, monitor FROM PUBLIC;
GRANT CONNECT ON DATABASE workload TO bench;
GRANT CONNECT ON DATABASE monitor TO collector, scheduler, forecast_trainer, api_reader;

\connect workload
GRANT USAGE, CREATE ON SCHEMA public TO bench;

\connect monitor
CREATE EXTENSION pg_stat_statements;
CREATE EXTENSION plpython3u;
