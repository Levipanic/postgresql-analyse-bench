# postgresql-analyse-bench

Лабораторный модуль прогнозирования транзакционной активности PostgreSQL 17.

## Развёртывание стенда

Из корня репозитория, в окружении с Docker Engine и Compose:

```sh
docker compose up -d --build --wait postgres
docker compose exec -T postgres bash /opt/pg-lab/verify.sh
```

`workload` — целевая база для `pgbench`, `monitor` — служебная база для статистики
и прогнозов. Рабочие роли: `bench`, `collector`, `scheduler`, `forecast_trainer`,
`api_reader`. Адрес с хоста по умолчанию — `127.0.0.1:55432`; внутри Compose —
`postgres:5432`. Данные сохраняются в томе `postgres_data`.

После запуска примените миграции служебной схемы: `bash sql/migrate.sh`.
При повторном запуске уже применённые миграции пропускаются. Если меняется
схема существующего стенда, добавляйте новую миграцию вместо правки старой.

Запуск сборщика: `docker compose up -d --build collector`. По умолчанию он
опрашивает базу `workload` каждые 10 секунд. Настройки: `SOURCE_ID`,
`TARGET_DATABASE`, `CLUSTER_ID` и `POLL_SECONDS`. Разовый запуск:
`docker compose run --rm collector python -m pg_load_forecast.collector --once`.

Если Docker не может выделить подсеть автоматически (например, из-за маршрутов
VPN в WSL2), укажите свободную подсеть в `COMPOSE_SUBNET`, например
`172.30.111.0/24`.

Пароли по умолчанию предназначены для локального учебного стенда.
Для своей конфигурации задайте `POSTGRES_PORT`, `POSTGRES_PASSWORD`,
`BENCH_PASSWORD`, `COLLECTOR_PASSWORD`, `SCHEDULER_PASSWORD`, `TRAINER_PASSWORD`
и `API_PASSWORD` в локальном `.env` перед первым запуском. При использовании
существующего тома переменные паролей сами по себе не меняют роли PostgreSQL.

### Проверка T01 / A01

Проверено на Debian 13 внутри WSL2, Docker Engine 29.8.1 и Compose 5.5.1.
Для чистого запуска использован отдельный проект:

```sh
COMPOSE_SUBNET=172.30.112.0/24 POSTGRES_PORT=55433 docker compose -p pgforecast-a01 up -d --wait postgres
docker compose -p pgforecast-a01 exec -T postgres bash /opt/pg-lab/verify.sh
```

PostgreSQL 17.12, `pg_stat_statements` 1.11, `plpython3u` 1.0. Все три
источника прочитаны ролью `collector`. В SQL отработали Python 3.11.2,
NumPy 1.26.4, pandas 2.2.3, SciPy 1.14.1 и statsmodels 0.14.5.
На контрольном ряду получены `[12, 12, 12]` базовым методом и
`[10.8, 9.72, 8.748]` ARIMA с фиксированными параметрами.
Неверный пароль дал `collector_connection_failed`; временное снятие права
на чтение `pg_stat_statements` дало `source_unavailable: pg_stat_statements`.

### Проверка T02

На том же стенде два одновременных запуска
`COMPOSE_PROJECT_NAME=pgforecast-a01 bash sql/migrate.sh` применили
`001_storage.sql` один раз. Проверены повторная вставка снимка и выпуска,
а также права ролей; проверочные записи откатились:

```sh
docker compose -p pgforecast-a01 exec -T postgres psql -X -v ON_ERROR_STOP=1 \
  -U postgres -d monitor < sql/checks/storage.sql
```

### Проверка T03

На стенде A01 `pgbench -i -s 1` подготовил тестовую базу. Запуск
`pgbench -c 2 -j 2 -R 40 -T 21 workload` под ролью `bench` выполнил 789
транзакций без ошибок. В служебной базе проверены снимки всех трёх
источников, в снимках запросов видна только роль нагрузки. Два запуска с
одним `--poll-key` вернули один `snapshot_id`. При указании отсутствующей
базы сборщик отметил две ошибки, сохранил кластерный снимок и время
предыдущего успешного опроса; после возврата корректного имени все три
источника снова получили статус `ok`.

### Проверка T04 / A03–A05

Минуты помечаются временем окончания в UTC. `MAX_SNAPSHOT_GAP_SECONDS`
по умолчанию равен 15, `SUSPECT_TPS` — 100000. Новые параметры действуют
для следующих минут; ранее опубликованные значения сохраняются.

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
docker compose exec -T postgres psql -X -U postgres -d monitor -c \
  "SELECT minute_end, quality, tps, covered_seconds FROM monitor.metric_minutes ORDER BY minute_end DESC LIMIT 5"
```

Четыре проверки агрегации прошли: дробление интервала на границе минуты,
различение нуля/разрыва/сброса/выброса, взвешенное время выполнения и смена
поколения счётчиков. На стенде с `pgbench -c 2 -j 2 -R 35 -T 76 workload`
полностью покрытая минута `2026-12-06 21:03:00Z` дала 15,22 TPS;
подтверждены ненулевые приращения фоновой записи и времени запросов.
