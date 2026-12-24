"use strict";

const byId = (id) => document.getElementById(id);
const format = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
});
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const stamp = (value) => value ? format.format(new Date(value)) : "неизвестно";
const measured = (value, unit) => value === null ? "—" : `${number.format(value)} ${unit}`;
const states = {
  ready: "Прогноз актуален", warming_up: "Накапливается история",
  stale: "Прогноз устарел", unavailable: "Прогноз недоступен",
};
const sourceStates = { ready: "доступен", unavailable: "недоступен", unknown: "нет наблюдений" };
const api = "/api/v1";
const demo = window.activityDemo;
const pageParams = new URLSearchParams(location.search);
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
let generation = 0;
let history = [];
let live = null;
let archived = null;
let archiveError = "";
let modelForecast = null;
let previousModelForecast = null;
let selectedWinner = null;
let selectionScore = null;
let selectionBusy = false;
const modelLabels = {naive: "Последнее значение", seasonal_naive: "Сезонное повторение", arima: "ARIMA", sarima: "SARIMA", prophet: "Prophet"};
const candidates = ["seasonal_naive", "arima", "sarima", "prophet"];

function scorePrevious(previous, next, observations) {
  if (!previous) return null;
  const target = previous.targets[0];
  if (next.origin_at !== target) return null;
  const actual = observations.find((row) => row.minute_end === target && row.quality === "ok" && !row.suspect);
  if (!actual || actual.tps === null || Date.parse(previous.calculated_at) >= Date.parse(target)) return null;
  const scores = candidates.filter((name) => previous.forecasts[name] && next.forecasts[name])
    .map((name) => ({name, error: Math.abs(previous.forecasts[name][0] - actual.tps)}));
  scores.sort((a, b) => a.error - b.error || candidates.indexOf(a.name) - candidates.indexOf(b.name));
  return scores.length ? {winner: scores[0].name, score: {target, actual: actual.tps, error: scores[0].error}} : null;
}

// Comparison is deliberately per open page: no claim that these are archived releases.
async function updateModels() {
  const latest = history.at(-1);
  if (demo || selectionBusy || !latest || latest.quality !== "ok" || latest.suspect) return;
  if (modelForecast && modelForecast.origin_at === latest.minute_end) return;
  if (Date.now() - Date.parse(latest.minute_end) > 180000) return;
  selectionBusy = true;
  try {
    const next = await get("/forecast/compare", {steps: 30}, "POST");
    if (modelForecast && next.origin_at === modelForecast.origin_at) return;
    previousModelForecast = modelForecast;
    // The comparison endpoint may observe a newly closed minute after the history request.
    // Its own history is already restricted to consecutive quality=ok observations.
    const comparisonHistory = next.history.map((row) => ({...row, quality: "ok", suspect: false}));
    const scored = scorePrevious(previousModelForecast, next, comparisonHistory);
    selectedWinner = scored?.winner ?? null;
    selectionScore = scored?.score ?? null;
    modelForecast = next;
    show();
  } catch (error) {
    byId("selection-info").textContent = `Сравнение моделей пока недоступно: ${error.message}`;
  } finally { selectionBusy = false; }
}

function demoData(path, params) {
  switch (path) {
    case "/status": return demo.status;
    case "/metrics/history": return demo.history;
    case "/forecast/latest": return { forecast: null };
    case "/forecasts": return { runs: [demo.archives["30"].run] };
    case "/queries/top": return demo.queries;
    case `/forecasts/${demo.archives["30"].run.run_id}`: return demo.archives[params.horizon_minutes];
    default: throw new Error("Выпуск отсутствует в демонстрационном архиве.");
  }
}

async function get(path, params = {}, method = "GET") {
  if (demo) return demoData(path, params);
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`${api}${path}${query ? `?${query}` : ""}`, { method, cache: "no-store" });
  if (!response.ok) {
    const problem = await response.json();
    throw Object.assign(new Error(problem.message || "Запрос не выполнен"), { status: response.status });
  }
  return response.json();
}

function draw(fact, predicted, threshold, chart = byId("chart"), comparison = null) {
  function element(name, attrs, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    chart.append(node);
  }
  chart.replaceChildren();
  const all = [...fact, ...predicted];
  if (!all.length) {
    element("text", { x: 60, y: 160, class: "chart-text" }, "Пока нет наблюдений для графика");
    return;
  }
  const left = 65, right = 937, top = 24, bottom = 275;
  const start = Math.min(...all.map((point) => point[0]));
  const finish = Math.max(start + 60000, ...all.map((point) => point[0]));
  const max = Math.max(1, threshold ?? 0, comparison?.max ?? 0, ...all.map((point) => point[1] ?? 0)) * 1.1;
  const x = (time) => left + (right - left) * (time - start) / (finish - start);
  const y = (value) => bottom - (bottom - top) * value / max;
  const clock = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });

  for (let index = 0; index <= 4; index += 1) {
    const value = max * index / 4;
    element("line", { x1: left, x2: right, y1: y(value), y2: y(value), class: "grid" });
    element("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end", class: "chart-text" }, number.format(value));
    const time = start + (finish - start) * index / 4;
    element("text", { x: x(time), y: bottom + 22, "text-anchor": "middle", class: "chart-text" }, clock.format(time));
  }
  element("text", { x: 12, y: 17, class: "chart-text" }, "TPS");
  element("text", { x: right, y: 316, "text-anchor": "end", class: "chart-text" }, "Время (местное)");
  if (threshold !== null) {
    element("line", { x1: left, x2: right, y1: y(threshold), y2: y(threshold), class: "threshold" });
  }
  if (comparison) {
    const boundary = x(comparison.origin);
    element("line", { x1: boundary, x2: boundary, y1: top, y2: bottom, class: "forecast-origin" });
    element("text", { x: boundary + 5, y: 17, class: "chart-text" }, "Начало прогноза");
  }

  for (const [points, style] of [[fact, "fact"], [predicted, "predicted"]]) {
    let path = "";
    let previous = null;
    for (const [time, value] of points) {
      if (value === null) {
        previous = null;
        continue;
      }
      const join = previous !== null && time - previous <= 60000;
      path += `${join ? "L" : "M"}${x(time)},${y(value)} `;
      element("circle", { cx: x(time), cy: y(value), r: 2, class: `point-${style}` });
      previous = time;
    }
    element("path", { d: path.trim(), class: style });
  }
}

function initComparison() {
  const panel = byId("comparison");
  const calculate = byId("calculate");
  const message = byId("comparison-status");
  const buttons = [...panel.querySelectorAll("[data-model]")];
  let selected = buttons[0];
  let data;

  function render() {
    const values = data.forecasts[selected.dataset.model];
    if (!values) {
      byId("comparison-summary").textContent = `${selected.textContent}: недостаточно истории или ошибка расчёта (SARIMA требует не менее 15 минут).`;
      return;
    }
    const fact = data.history.map(({ minute_end, tps }) => [Date.parse(minute_end), tps]);
    const predicted = data.targets.map((target, index) => [Date.parse(target), values[index]]);
    const chart = byId("comparison-chart");
    chart.setAttribute("aria-label", `Факт и прогноз: ${selected.textContent}`);
    draw(fact, predicted, null, chart, {
      origin: Date.parse(data.origin_at), max: Math.max(...Object.values(data.forecasts).filter(Boolean).flat()),
    });
    for (const button of buttons) button.setAttribute("aria-pressed", String(button === selected));
    const detail = selected.dataset.model === "seasonal_naive" ? ` (цикл ${data.season_minutes} мин)` : "";
    byId("comparison-summary").textContent = `${selected.textContent}${detail}: через 1 мин — `
      + `${measured(values[0], "TPS")}, через ${values.length} мин — ${measured(values.at(-1), "TPS")}.`;
  }

  for (const button of buttons) button.addEventListener("click", () => {
    selected = button;
    render();
  });
  calculate.addEventListener("click", async () => {
    calculate.disabled = true;
    message.classList.remove("warning");
    message.textContent = "Читаем TPS из PostgreSQL и рассчитываем четыре модели…";
    try {
      data = await get("/forecast/compare", {}, "POST");
      const calculated = new Date(data.calculated_at).toLocaleTimeString("ru-RU");
      message.textContent = `Рассчитано в ${calculated}. Данные: ${data.history.length} мин до ${stamp(data.origin_at)}.`;
      render();
      byId("comparison-result").hidden = false;
      for (const button of buttons) button.disabled = false;
    } catch (error) {
      message.textContent = `${error.message}${data ? " Показан предыдущий расчёт." : ""}`;
      message.classList.add("warning");
    } finally {
      calculate.disabled = false;
    }
  });
  panel.hidden = false;
}

function renderStatus(status) {
  const last = stamp(status.last_successful_snapshot_at);
  const label = demo ? "Записанное состояние стенда" : states[status.forecast_state];
  byId("status").textContent = `${label}. Последний успешный снимок: ${last}.`
    + (status.storage_state === "unavailable" ? " Хранилище недоступно; показаны последние загруженные данные." : "");
  byId("status").classList.toggle("warning", !demo && (status.forecast_state === "stale" || status.storage_state === "unavailable"));
  byId("sources").replaceChildren(...status.sources.map((source) => {
    const entry = document.createElement("li");
    entry.textContent = `${source.name}: ${sourceStates[source.state]} · ${stamp(source.last_success_at)}`;
    return entry;
  }));
}

function updateArchive(runs) {
  const select = byId("archive");
  const selected = select.value;
  const existing = select.selectedOptions[0];
  const options = runs.map((run) => new Option(`${stamp(run.issued_at)} · ${run.model}`, run.run_id));
  if (selected && !runs.some((run) => run.run_id === selected)) options.push(existing);
  select.replaceChildren(new Option(demo ? "История наблюдений" : "Последний прогноз", ""), ...options);
  select.value = selected;
}

function show() {
  const viewingArchive = Boolean(byId("archive").value);
  const modelChoice = byId("live-model").value;
  byId("live-model").disabled = viewingArchive || Boolean(demo);
  const modelName = modelChoice === "auto" ? selectedWinner : modelChoice;
  const modelValues = !viewingArchive && modelChoice !== "published" && modelName
    && modelForecast && Date.now() - Date.parse(modelForecast.origin_at) <= 180000 && modelForecast.forecasts[modelName];
  const view = viewingArchive ? archived : live?.forecast;
  const fact = viewingArchive
    ? (view?.points ?? []).map((point) => [Date.parse(point.target_at), point.actual_tps])
    : history.map((point) => [Date.parse(point.minute_end), point.tps]);
  const predicted = modelValues
    ? modelForecast.targets.slice(0, Number(byId("horizon").value)).map((target, i) => [Date.parse(target), modelValues[i]])
    : ((modelChoice === "published" || viewingArchive || (modelChoice === "auto" && !selectedWinner))
      ? (view?.points ?? []).map((point) => [Date.parse(point.target_at), point.predicted_tps]) : []);
  draw(fact, predicted, view?.run.threshold_tps ?? null);
  byId("forecast-info").textContent = view
    ? `${view.run.model} · ${view.run.model_version_id} · выпуск ${stamp(view.run.issued_at)} · ${view.horizon_minutes} мин`
    : archiveError || (demo ? "Исторические наблюдения лабораторного прогона." : "Сохранённый прогноз пока недоступен.");
  if (!viewingArchive && modelChoice !== "published") {
    if (modelValues) {
      byId("forecast-info").textContent = `${modelLabels[modelName]} · расчёт ${stamp(modelForecast.calculated_at)} · временный прогноз, не архивный выпуск`;
      byId("selection-info").textContent = modelChoice === "auto" && selectionScore
        ? `Автовыбор по одной минуте: факт ${measured(selectionScore.actual, "TPS")}, ошибка победителя ${measured(selectionScore.error, "TPS")}. Это демонстрационная оценка, не гарантия лучшей модели.`
        : "Расчёт обновляется при открытой странице; архив плановых выпусков хранится отдельно.";
    } else if (modelChoice === "auto" && !selectedWinner) {
      byId("selection-info").textContent = "Ожидаем факт первой минуты для сравнения моделей. Пока показан плановый прогноз naive.";
    } else {
      byId("forecast-info").textContent = `${modelLabels[modelName] ?? "Модель"}: прогноз пока недоступен или устарел.`;
      byId("selection-info").textContent = "SARIMA требует минимум 15 пригодных минут; при ошибке модели попробуйте позже.";
    }
  } else {
    byId("selection-info").textContent = viewingArchive ? "Показан сохранённый выпуск; выбор модели относится только к текущему расчёту." : "";
  }
  const last = history.at(-1);
  byId("metrics").textContent = last && !viewingArchive
    ? `Последняя минута: чтение ${measured(last.blocks_read, "блоков")}, временные файлы ${measured(last.temp_bytes, "байт")}, среднее время запросов ${measured(last.statement_avg_ms, "мс")}.`
    : "";
  const alert = (modelValues || (!viewingArchive && modelChoice !== "published" && modelChoice !== "auto")) ? null : view?.alert;
  byId("alert").textContent = modelValues ? "Предупреждения и тихое окно доступны для планового выпуска." : alert
    ? `Ожидается превышение ${measured(alert.threshold_tps, "TPS")} с ${stamp(alert.first_crossing_at)}. Пик: ${measured(alert.peak_tps, "TPS")} в ${stamp(alert.peak_at)}.`
    : (view ? "Длительного превышения порога не ожидается." : "");
  byId("alert").classList.toggle("warning", Boolean(alert));
  const quiet = modelValues || (!viewingArchive && modelChoice !== "published" && modelChoice !== "auto") ? null : (demo?.quiet_example?.quiet_window ?? live?.quiet_window);
  byId("quiet-window").textContent = modelValues || (!viewingArchive && modelChoice !== "published" && modelChoice !== "auto") ? "" : !demo && (viewingArchive || !view)
    ? ""
    : (quiet
      ? `${demo ? "Пример из другого сохранённого выпуска" : "Окно для фоновой задачи"}: ${stamp(quiet.start_at)} — ${stamp(quiet.end_at)}, в среднем ${measured(quiet.mean_predicted_tps, "TPS")}.`
      : "Подходящего окна для фоновой задачи сейчас нет.");
}

function showTop(queries) {
  byId("query-info").textContent = queries.length ? "" : "За этот интервал нет сопоставимой статистики запросов.";
  byId("queries").replaceChildren(...queries.map((query) => {
    const row = document.createElement("tr");
    for (const value of [
      query.query_id, query.user_id, query.toplevel ? "да" : "нет", number.format(query.calls),
      number.format(query.total_exec_ms), query.mean_exec_ms === null ? "—" : number.format(query.mean_exec_ms),
    ]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    return row;
  }));
}

async function refresh() {
  const version = ++generation;
  const horizon = byId("horizon").value;
  const selected = byId("archive").value;
  const duration = byId("duration");
  duration.max = horizon;
  duration.value = Math.min(Number(horizon), Math.max(1, Math.round(duration.valueAsNumber || 5)));
  const end = new Date();
  const start = new Date(end.getTime() - 60 * 60000);
  const interval = { from: start.toISOString(), to: end.toISOString() };
  const results = await Promise.allSettled([
    get("/status"),
    get("/metrics/history", interval),
    get("/forecast/latest", { horizon_minutes: horizon, task_duration_minutes: duration.value }),
    get("/forecasts", { limit: 20 }),
    selected ? get(`/forecasts/${selected}`, { horizon_minutes: horizon }) : Promise.resolve(null),
    get("/queries/top", interval),
  ]);
  if (version !== generation) return;
  const [state, metrics, forecast, releases, archiveView, top] = results;
  if (state.status === "fulfilled") renderStatus(state.value);
  else {
    byId("status").textContent = "Обновление прервалось. Показаны последние загруженные данные.";
    byId("status").classList.add("warning");
  }
  if (metrics.status === "fulfilled") history = metrics.value.database_points;
  if (forecast.status === "fulfilled") live = forecast.value;
  if (releases.status === "fulfilled") updateArchive(releases.value.runs);
  if (archiveView.status === "fulfilled") {
    archived = archiveView.value;
    archiveError = "";
    if (archived && byId("archive").value === archived.run.run_id) {
      byId("archive").selectedOptions[0].textContent = `${stamp(archived.run.issued_at)} · ${archived.run.model}`;
    }
  } else if (selected && (archived?.run.run_id !== selected || archiveView.reason.status === 404)) {
    archived = null;
    archiveError = archiveView.reason.message;
  }
  if (top.status === "fulfilled") showTop(top.value.queries);
  show();
  updateModels();
}

function changeView() {
  if (!demo) {
    const url = new URL(location.href);
    const selected = byId("archive").value;
    if (selected) url.searchParams.set("run_id", selected);
    else url.searchParams.delete("run_id");
    url.searchParams.set("horizon", byId("horizon").value);
    window.history.replaceState(null, "", url);
  }
  refresh();
}

const initialRun = demo?.archives["30"].run.run_id ?? pageParams.get("run_id");
if (initialRun && uuid.test(initialRun)) {
  byId("archive").add(new Option("Архивный выпуск", initialRun, true, true));
}
if (["15", "30"].includes(pageParams.get("horizon"))) byId("horizon").value = pageParams.get("horizon");
if (demo) {
  byId("demo-banner").textContent = `Архивное демо · ${demo.provenance.label}. Реальные измерения; подключение к базе не требуется.`;
  byId("demo-banner").hidden = false;
  byId("api-docs").hidden = true;
  byId("duration").disabled = true;
  byId("queries-title").textContent = "Запросы сохранённого прогона";
}

byId("live-model").addEventListener("change", show);
byId("horizon").addEventListener("change", changeView);
byId("duration").addEventListener("change", refresh);
byId("archive").addEventListener("change", () => {
  archived = null;
  archiveError = "";
  changeView();
});
refresh();
if (!demo) {
  initComparison();
  setInterval(refresh, 10000);
}
