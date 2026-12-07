# ПРИЛОЖЕНИЕ А. Запуск программы

В Linux-окружении с Docker Engine и Compose откройте корень репозитория. Поднимите PostgreSQL, примените миграции и запустите приложение:

```
docker compose up -d --build --wait postgres
bash sql/migrate.sh
docker compose up -d --build --wait collector scheduler api
```

Тестовая база — workload, служебная — monitor. По умолчанию PostgreSQL доступен на 127.0.0.1:55432, а приложение — по адресу http://127.0.0.1:8000/. Описание HTTP-методов доступно на /docs и в файле docs/openapi.yaml.

Проверка SQL-прогноза выполняется из служебной базы: планировщик вызывает monitor.forecast_tps с идентификатором источника, датой исходной минуты, версией модели и числом шагов. Для запуска отдельного выпуска используется команда:

```
docker compose run --rm --no-deps scheduler \
  python -m pg_load_forecast.forecasting --once
```

# ПРИЛОЖЕНИЕ Б. Воспроизведение эксперимента

Для реальной истории запускается набор из четырёх основных и четырёх контрольных сценариев. Во время замера накладных расходов эта нагрузка уже должна быть остановлена.

```
bash benchmarks/suite.sh repeat-01
bash benchmarks/evaluate_suite.sh repeat-01
python3 -m benchmarks.sql_resources runs/sql-resources-repeat.csv
```

Таблицы по каждому запуску находятся в runs/<run_id>/evaluation/. Сводка находится в runs/repeat-01-summary/. В манифесте фиксируются команды, случайные начальные значения, продолжительность фаз, версия исходного кода и экспериментальная среда. Источник демонстрационного графика указан в его подписи.

{{DEMONSTRATION}}
