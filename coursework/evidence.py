"""Read local experiment artifacts; never substitute fixture data for observations."""

import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median


MODELS = {
    "naive": "Последнее значение",
    "seasonal_naive": "Сезонное повторение",
    "arima": "ARIMA",
    "prophet": "Prophet",
}
HORIZONS = (15, 30, 60, 120, 180)
SMOKE = {
    "windows": "t11-windows-wsl-verified",
    "arch": "t11-arch-wsl-verified",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def number(value, digits=2):
    return "—" if value in (None, "") else f"{float(value):.{digits}f}".replace(".", ",")


def table(caption, headings, entries):
    return "\n".join([
        caption, "", "| " + " | ".join(headings) + " |",
        "| " + " | ".join("---" for _ in headings) + " |",
        *("| " + " | ".join(str(value) for value in entry) + " |" for entry in entries),
    ])


def bench_transactions(folder):
    log_files = list(folder.glob("phase-*.log"))
    if not log_files:
        log_files = [folder / "pgbench.log"]
    expression = re.compile(r"number of transactions actually processed: (\d+)")
    return sum(int(match) for log in log_files for match in expression.findall(log.read_text(encoding="utf-8")))


def run_info(runs):
    checks = {}
    for name, run_id in SMOKE.items():
        directory = runs / run_id
        report = directory / "report.json"
        if report.is_file() and read_json(report)["result"] == "passed":
            checks[name] = read_json(report) | {"transactions": bench_transactions(directory)}
    return checks


def checks_text(checks):
    states = [
        ("Чистый запуск: Windows / WSL2 Debian", "windows", "pgbench → прогноз → предупреждение → архив; проверены простой сборщика, отключение БД и восстановление"),
        ("Контроль: Arch Linux / WSL2", "arch", "отдельные БД и порт; сквозной путь до прогноза, предупреждения и факта; Docker Engine общий"),
    ]
    output = []
    for name, key, checks_done in states:
        result = checks.get(key)
        detail = "Отчёт прогона ещё не получен"
        if result:
            detail = f"{checks_done}. Прогон {result['run_id']}, транзакций: {result['transactions']}."
        output.append((name, detail))
    result = table("Таблица 2.3 — Сквозные проверки", ("Среда", "Результат"), output)
    if windows := checks.get("windows"):
        archive = windows["archive"]
        alert = archive["alert"]
        result += (
            f"\n\nВ сквозном выпуске Windows порог составлял {number(alert['threshold_tps'])} TPS, "
            f"ожидаемый пик — {number(alert['peak_tps'])} TPS. Факт за первую целевую минуту — "
            f"{number(archive['points'][0]['actual_tps'])} TPS. Эта проверка подтверждает работу "
            "публикации, предупреждения и архивного сопоставления."
        )
    return result


def forecast_results(runs, prefix):
    folder = runs / f"{prefix}-summary"
    summary = read_json(folder / "summary.json")
    metrics = [row for row in rows(folder / "forecast_metrics.csv") if row["split"] == "test"]
    alerts = rows(folder / "alert_metrics.csv")
    scenarios = []
    surge_details = []
    for run_id in summary["runs"]:
        directory = runs / run_id
        manifest = read_json(directory / "manifest.json")
        if manifest["state"] != "complete":
            raise ValueError(f"The real run {run_id} is not complete")
        scenarios.append((
            manifest["parameters"]["scenario"], manifest["parameters"]["label"],
            len(rows(directory / "metric_minutes.csv")), bench_transactions(directory),
        ))
        if manifest["parameters"]["scenario"] == "S4":
            phase = next(phase for phase in manifest["phases"] if phase["event"] == "surge")
            first_minute = datetime.fromisoformat(phase["started_at"]).replace(second=0, microsecond=0)
            finish = datetime.fromisoformat(phase["ended_at"])
            events = [
                row for row in rows(directory / "evaluation" / "alert_events.csv")
                if row["horizon_minutes"] == "30" and row["actual_start"]
                and first_minute <= datetime.fromisoformat(row["actual_start"]) < finish
            ]
            matches = sorted({
                MODELS[row["model"]] for row in events if row["outcome"] == "matched"
            })
            result = "засчитано: " + ", ".join(matches) if matches else (
                "засчитанных предупреждений нет" if events else "сопоставимый эпизод отсутствует"
            )
            kind = "основной прогон" if manifest["parameters"]["label"] == "primary" else "контрольный прогон"
            surge_details.append(f"{kind} — {result}")

    grouped = defaultdict(list)
    for row in metrics:
        grouped[(row["model"], int(row["horizon_minutes"]))].append(row)
    totals = []
    for name, model in MODELS.items():
        values = []
        for horizon in HORIZONS:
            comparable = [row for row in grouped[(name, horizon)] if row["mae_tps"]]
            if not comparable:
                values.append("—")
                continue
            mae = mean(float(row["mae_tps"]) for row in comparable)
            rmse = mean(float(row["rmse_tps"]) for row in comparable)
            values.append(f"{number(mae)} / {number(rmse)}")
        totals.append((model, *values))

    pair_table = []
    for horizon in HORIZONS:
        counts = [int(row["common_pairs"]) for row in grouped[("naive", horizon)]]
        if counts:
            pair_table.append((f"{horizon}", f"{min(counts)}–{max(counts)}", sum(counts)))

    comparison = rows(folder / "baseline_comparison.csv")
    wins = {}
    for model in ("arima", "prophet"):
        comparable = [row for row in comparison if row["model"] == model]
        improved = [
            row for row in comparable
            if float(row["mae_minus_naive_tps"]) < 0 and float(row["mae_minus_seasonal_naive_tps"]) < 0
        ]
        wins[model] = (len(improved), len(comparable))
    winner = MODELS.get(summary["preferred_supported_model_on_validation"])
    validation_choice = (
        f"По валидации среди моделей, применяемых в PostgreSQL, рекомендован метод «{winner}»."
        if winner else "Доступных валидационных данных недостаточно для рекомендации рабочей модели."
    )
    result_phrase = (
        f"ARIMA дала меньшую MAE, чем оба базовых метода, в {wins['arima'][0]} из {wins['arima'][1]} "
        f"сопоставлений; Prophet — в {wins['prophet'][0]} из {wins['prophet'][1]}. "
        + validation_choice
    )
    if any(improved for improved, _ in wins.values()):
        hypothesis = "Преимущество сложного метода подтверждено для части проверенных сочетаний сценария и горизонта."
    else:
        hypothesis = "В проверенных сочетаниях сценария и горизонта преимущество над обоими базовыми методами не подтверждено."
    if summary["missing_test_horizons"]:
        result_phrase += " Для некоторых сочетаний не наблюдалось общих валидных пар; они отмечены в сводке."

    wide_alerts = []
    for row in alerts:
        if row["scenario"] != "S4" or row["horizon_minutes"] != "30":
            continue
        wide_alerts.append((
            "Основной" if row["trial"] == "primary" else "Контроль", MODELS[row["model"]], row["events"],
            row["true_positive"], row["false_warnings"], number(row["median_lead_minutes"]),
        ))
    arima_alerts = [
        row for row in alerts if row["scenario"] == "S4" and row["horizon_minutes"] == "30" and row["model"] == "arima"
    ]
    matching = sum(int(row["true_positive"]) for row in arima_alerts)
    warning_count = sum(int(row["warnings"]) for row in arima_alerts)
    event_count = sum(int(row["events"]) for row in arima_alerts)
    alert_summary = f"S4, 30 мин: ARIMA обнаружила {matching} из {event_count} событий; ложных предупреждений — {warning_count - matching}."
    table_text = [
        table("Таблица 2.5 — Реальные прогоны и объём наблюдений",
              ("Сценарий", "Вариант", "Минуты", "Транзакции"), [
                  (scenario, "Основной" if trial == "primary" else "Контроль", minutes, transactions)
                  for scenario, trial, minutes, transactions in scenarios
              ]),
        "При развёртывании контрольного окружения возник перерыв сбора из-за общей сети WSL. "
        "Исходные наблюдения сохранены; отсутствующие минуты исключены по признакам качества, "
        "а время фактической доступности вычисленных минут сохранено в ready_at.",
        "В таблице 2.6 приведены MAE и RMSE в TPS, усреднённые по прогонам с доступными общими парами. "
        "Горизонт означает ошибку в конечной точке соответствующего шага. Таблица 2.7 содержит размер общей выборки.",
        table("Таблица 2.6 — Средние MAE / RMSE по горизонтам",
              ("Модель", "15 мин", "30 мин", "60 мин", "120 мин", "180 мин"), totals),
        table("Таблица 2.7 — Размер общей выборки",
              ("Горизонт, мин", "Пар на прогон (мин.–макс.)", "Пар во всех прогонах"), pair_table),
        result_phrase,
        table("Таблица 2.8 — Предупреждения о внезапном всплеске S4, горизонт 30 мин",
              ("Вариант", "Модель", "События", "Найдено", "Ложные", "Упреждение, мин¹"), wide_alerts),
        "¹ Медиана только для засчитанных предупреждений. Прочерк означает отсутствие засчитанных предупреждений. "
        "Precision, recall и отдельные эпизоды сохранены в CSV.",
        alert_summary
        + f" Объединённая точность: {number(matching / warning_count if warning_count else None)}; "
        + f"полнота: {number(matching / event_count if event_count else None)}.",
        "Число пороговых эпизодов включает естественные колебания нагрузки. Отдельно "
        "проверено совпадение с фактическим эпизодом, начавшимся в фазе запрограммированного всплеска "
        "с точностью до минуты: " + "; ".join(surge_details) + ".",
    ]
    graph = runs / f"{prefix}-primary-s4" / "evaluation" / "forecast.png"
    if graph.is_file():
        table_text.append(f"![Рисунок 2.5 — Факт и прогноз: реальный прогон {prefix}-primary-s4](forecast.png)")
    return {
        "load": "\n\n".join(table_text), "conclusion": result_phrase + " " + hypothesis,
        "spoken": result_phrase, "graph": graph if graph.is_file() else None, "summary": summary,
        "slide_rows": totals, "wins": wins, "preferred": winner, "alert_summary": alert_summary,
    }


def preliminary_results(runs, prefix):
    smoke = runs / f"{prefix}-primary-s1-preview" / "evaluation-checked"
    results = []
    if (smoke / "forecast_metrics.csv").is_file():
        for row in rows(smoke / "forecast_metrics.csv"):
            if row["split"] == "test" and row["horizon_minutes"] == "3":
                results.append((MODELS[row["model"]], row["common_pairs"], number(row["mae_tps"])))
    paragraphs = [
        "Полная экспериментальная серия выполняется. Результаты качества на рабочих и длинных горизонтах "
        "будут добавлены после завершения измерений; техническая проверка 180-минутного пути на контрольном ряду "
        "не является эмпирическим результатом.",
    ]
    if results:
        paragraphs.append(table(
            "Таблица 2.5 — Промежуточная проверка реального S1, горизонт 3 мин",
            ("Модель", "Общие пары", "MAE, TPS"), results,
        ))
        paragraphs.append(
            "Это короткий отрезок реального профиля S1 и проверка вычислительного конвейера. "
            "При таком размере выборки сравнение не подтверждает преимущество какой-либо модели."
        )
    return {
        "load": "\n\n".join(paragraphs),
        "conclusion": "Реализация подтверждена сквозными проверками; исследовательская гипотеза ожидает итоговой оценки реальной серии.",
        "spoken": "Сравнение моделей выполнено на коротком реальном отрезке. Полные таблицы ожидают завершения длинной серии.",
        "graph": smoke / "forecast.png" if (smoke / "forecast.png").is_file() else None,
        "summary": None, "slide_rows": [], "wins": {}, "preferred": None, "alert_summary": None,
    }


def resources_text(runs, prefix, require_full):
    overhead = runs / "t10-overhead-full"
    full = (overhead / "resources.csv").is_file()
    if not full:
        if require_full:
            raise FileNotFoundError(overhead / "resources.csv")
        overhead = runs / "t10-overhead-smoke"
    samples = rows(overhead / "resources.csv") if (overhead / "resources.csv").is_file() else []
    groups = defaultdict(list)
    for sample in samples:
        groups[int(sample["sampling_seconds"])].append(sample)
    medians = {}
    for cadence in sorted(groups):
        values = groups[cadence]
        medians[cadence] = (
            len(values), median(float(val["tps"]) for val in values),
            median(float(val["latency_ms"]) for val in values),
        )
    if require_full and (set(medians) != {0, 5, 10} or any(value[0] < 3 for value in medians.values())):
        raise ValueError("The resource comparison needs three measured repetitions per cadence")
    paragraph = table(
        "Таблица 2.9 — Накладные расходы сбора" if full else "Таблица 2.6 — Пробный замер накладных расходов сбора",
        ("Опрос", "Повторы", "Медиана TPS", "Медиана задержки, мс"),
        [("Отключён" if seconds == 0 else f"{seconds} с", count, number(tps), number(latency, 3))
         for seconds, (count, tps, latency) in medians.items()],
    ) if medians else "Замеры накладных расходов ещё не получены."

    sql_file = runs / "t10-sql-resources.csv"
    sql = rows(sql_file) if sql_file.is_file() else []
    sql_message = ""
    if sql:
        timing = median(float(row["sql_execution_ms"]) for row in sql)
        sql_message = (
            f" Медиана выполнения SQL-прогноза для 30 точек базовой модели — "
            f"{number(timing)} мс, {len(sql)} повторов после прогрева."
        )
    overview = (
        "Опрос каждые 10 с оставлен как компромисс: около шести наблюдений на минуту при меньшем числе чтений "
        "статистики, чем при 5 с. Контроль TPS и задержек относится к использованной тестовой нагрузке."
        if full else
        "Пробная серия включала по одному повтору в каждом режиме, одновременно на хосте шли длительные "
        "эксперименты. Этот замер подтверждает работоспособность инструмента, но не обосновывает выбор частоты."
    )
    collector_memory_mib = []
    for sample in groups.get(10, []):
        measurements = read_json(overhead / sample["memory_file"])
        for measurement in measurements:
            if measurement["Name"].endswith("-collector-1"):
                amount = measurement["MemUsage"].split("/", 1)[0].strip()
                value = re.fullmatch(r"([\d.]+)\s*(B|KiB|MiB|GiB)", amount)
                if value:
                    collector_memory_mib.append(
                        float(value[1]) * {"B": 2 ** -20, "KiB": 2 ** -10, "MiB": 1, "GiB": 1024}[value[2]]
                    )
    memory_note = (
        f" Медиана снимков памяти контейнера сборщика при опросе каждые 10 с — "
        f"{number(median(collector_memory_mib))} MiB." if collector_memory_mib else ""
    )
    fit_file = runs / f"{prefix}-summary" / "resources.csv"
    fit_text = ""
    if fit_file.is_file():
        fit_rows = rows(fit_file)
        joined = []
        for model, label in MODELS.items():
            samples = [r for r in fit_rows if r["model"] == model]
            if samples:
                fit_times = [float(r["fit_seconds"]) for r in samples]
                inference = [float(r["median_external_inference_ms"]) for r in samples if r["median_external_inference_ms"]]
                memory = [float(r["worker_peak_rss_kib"]) / 1024 for r in samples]
                joined.append((label, number(median(fit_times), 3), number(median(inference)) if inference else "—", number(max(memory), 1)))
        fit_text = "\n\n" + table(
            "Таблица 2.10 — Время и память внешнего расчёта",
            ("Модель", "Обучение, с", "Расчёт, мс", "Пик памяти процесса, MiB"), joined,
        ) + "\n\nПик RSS — показатель общего процесса к завершению обучения соответствующей модели."
    if full:
        resource_note = "Нагрузочные замеры выполнены отдельно от серии сравнения прогнозов."
    else:
        resource_note = "Показатели затрат предварительные."
    return {
        "text": paragraph + "\n\n" + overview + sql_message + memory_note + fit_text,
        "spoken": resource_note + sql_message,
        "median": medians,
        "full": full,
    }
