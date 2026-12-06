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

Планировщик: `docker compose up -d --build scheduler`. После трёх
непрерывных пригодных минут он раз в минуту вызывает `monitor.forecast_tps`
и сохраняет 30 точек одним выпуском. Настройки: `SCHEDULER_INTERVAL_SECONDS`,
`MAX_ORIGIN_AGE_SECONDS`, `ALERT_THRESHOLD_TPS`, `MIN_EXCEEDANCE_MINUTES` и
`ALERT_MERGE_GAP_MINUTES`. `--once --origin <UTC>` позволяет повторить расчёт
для явно указанной закрытой минуты.

Веб-интерфейс и FastAPI: `docker compose up -d --build api`.
Страница открывается на <http://127.0.0.1:8000/> (порт `API_PORT`), документация —
на `/docs`. FastAPI читает готовые данные ролью `api_reader`. Свежесть настраивают
`SNAPSHOT_STALE_SECONDS` (30) и `FORECAST_STALE_SECONDS` (120).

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

### Нагрузочные сценарии (T09)

Команды выполняются из корня в окружении с Docker Compose и Python 3.11+.
Если таблицы нагрузки ещё не созданы, передайте `--init SCALE`. Пример
прогона на уже запущенном стенде:

```sh
python3 -m benchmarks.run S1 --run-id demo-s1 --duration 600 --phase-seconds 60
```

Для независимых длительных прогонов используйте разные проекты Compose,
порты и свободные подсети. Пример подготовки 315 минут реальной истории:

```sh
bash benchmarks/laboratory.sh pgforecast-s1 55441 172.30.121.0/24 \
  S1 --run-id primary-s1 --duration 18900 --phase-seconds 300 --init 1
```

Сценарии: `S1` — периодические пики, `S2` — ступенчатый рост заданной частоты,
`S3` — смена SQL-профиля при одинаковой заданной частоте, `S4` — одиночный
всплеск. Номер фазы всплеска можно зафиксировать через `--spike-phase`
(нумерация с нуля); по умолчанию она находится около ¾ прогона.

В `runs/<run_id>/` сохраняются манифест, журналы по фазам, исходные снимки
и минутные ряды. Итоговый манифест также указывает фактические времена фаз.
Путь к результатам регистрируется в `monitor.experiment_runs`.

`bash benchmarks/suite.sh local-01` запускает по основному и контрольному
прогону для каждого из четырёх сценариев (315 минут каждый). Восемь проектов
используют отдельные БД, порты 55441–55448 и подсети 172.30.121.0/24–172.30.128.0/24.
Они работают одновременно на одном хосте. Измерение накладных расходов
сборщика нужно проводить отдельной парой прогонов.

Короткая проверка T09: S1–S4 завершились соответственно с 2410, 441, 711 и
294 транзакциями. Манифесты, журналы и экспорты сформированы в
`runs/t09-smoke-s*/`; повтор S3 на отдельном стенде выполнил 715 транзакций.
Длительные горизонты проверяются по отдельным 315-минутным прогонам.

### Проверка T05 / A06–A07

```sh
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d monitor \
  < sql/checks/forecast.sql
docker compose run --rm --no-deps scheduler \
  python -m pg_load_forecast.forecasting --once --origin 2026-12-06T21:11:00Z
```

SQL-проверка исключила модель и точку из будущего и подтвердила отказ при
недостаточной истории. Два одновременных запуска за `21:11Z` вернули один
выпуск `e86b0f3f-063c-4b7b-bf8c-61cfd9ec2143` с 30 точками. После поступления
двух фактических минут они сопоставились по `target_at`, прогноз не изменился.

### Проверка T07

`python tests/http_smoke.py` на работающем стенде подтвердил чтение
реальной истории, переключение 15/30, стабильность архивного выпуска и
ответы 404/422 по контракту. Chrome в headless-режиме отрисовал SVG с 16
фактическими и 30 прогнозными точками через HTTP.

### Внешнее обучение (T06 / A08)

```sh
docker compose build trainer
docker compose run --rm --no-deps trainer python -m pg_load_forecast.forecasting.train \
  --model arima --model-version local-evaluation --train-minutes 18 --min-history 8
```

Команда обучает ARIMA на непрерывной закрытой истории. Доступны также
`sarima`, `naive` и `seasonal_naive`. `--publish` отдельно разрешает выпускать
прогнозы новой версией после момента её публикации; используйте эту опцию
после выбора модели на валидации. Prophet сравнивается внешней командой.
LSTM отложена: выбранные прогоны содержат часы, которых недостаточно для
отдельной оценки нейросетевой модели на длинных горизонтах.

Реальная проверка `local-evaluation` обучила ARIMA на 15 совместимых минутах
до `2026-12-06 21:22:00Z`. На отдельном контрольном ряду `tests/model_smoke.py`
ARIMA, SARIMA и сезонный базовый метод дали по 30 точек во внешнем процессе
и в PostgreSQL: максимальная разница составила 0 TPS при допуске `1e-9`.
Prophet 1.1.7 отдельно сформировал 30 допустимых прогнозных значений.
