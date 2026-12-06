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
let generation = 0;
let history = [];
let live = null;
let archived = null;

async function get(path, params = {}) {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`${api}${path}${query ? `?${query}` : ""}`, { cache: "no-store" });
  if (!response.ok) {
    const problem = await response.json();
    throw new Error(problem.message || "Запрос не выполнен");
  }
  return response.json();
}

function element(name, attrs, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  byId("chart").append(node);
}

function draw(fact, predicted, threshold) {
  byId("chart").replaceChildren();
  const all = [...fact, ...predicted];
  if (!all.length) {
    element("text", { x: 60, y: 160, class: "chart-text" }, "Пока нет наблюдений для графика");
    return;
  }
  const left = 65, right = 937, top = 24, bottom = 275;
  const start = Math.min(...all.map((point) => point[0]));
  const finish = Math.max(start + 60000, ...all.map((point) => point[0]));
  const max = Math.max(1, threshold ?? 0, ...all.map((point) => point[1] ?? 0)) * 1.1;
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

function renderStatus(status) {
  const last = stamp(status.last_successful_snapshot_at);
  byId("status").textContent = `${states[status.forecast_state]}. Последний успешный снимок: ${last}.`
    + (status.storage_state === "unavailable" ? " Хранилище недоступно; показаны последние загруженные данные." : "");
  byId("status").classList.toggle("warning", status.forecast_state === "stale" || status.storage_state === "unavailable");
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
  select.replaceChildren(new Option("Последний прогноз", ""), ...options);
  select.value = selected;
}

function show() {
  const viewingArchive = Boolean(byId("archive").value);
  const view = viewingArchive ? archived : live?.forecast;
  const fact = viewingArchive
    ? (view?.points ?? []).map((point) => [Date.parse(point.target_at), point.actual_tps])
    : history.map((point) => [Date.parse(point.minute_end), point.tps]);
  const predicted = (view?.points ?? []).map((point) => [Date.parse(point.target_at), point.predicted_tps]);
  draw(fact, predicted, view?.run.threshold_tps ?? null);
  byId("forecast-info").textContent = view
    ? `${view.run.model} · ${view.run.model_version_id} · выпуск ${stamp(view.run.issued_at)} · ${view.horizon_minutes} мин`
    : "Сохранённый прогноз пока недоступен.";
  const last = history.at(-1);
  byId("metrics").textContent = last && !viewingArchive
    ? `Последняя минута: чтение ${measured(last.blocks_read, "блоков")}, временные файлы ${measured(last.temp_bytes, "байт")}, среднее время запросов ${measured(last.statement_avg_ms, "мс")}.`
    : "";
  const alert = view?.alert;
  byId("alert").textContent = alert
    ? `Ожидается превышение ${measured(alert.threshold_tps, "TPS")} с ${stamp(alert.first_crossing_at)}. Пик: ${measured(alert.peak_tps, "TPS")} в ${stamp(alert.peak_at)}.`
    : (view ? "Длительного превышения порога не ожидается." : "");
  byId("alert").classList.toggle("warning", Boolean(alert));
  const window = live?.quiet_window;
  byId("quiet-window").textContent = viewingArchive || !view
    ? ""
    : (window
      ? `Окно для фоновой задачи: ${stamp(window.start_at)} — ${stamp(window.end_at)}, в среднем ${measured(window.mean_predicted_tps, "TPS")}.`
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
  if (archiveView.status === "fulfilled") archived = archiveView.value;
  if (top.status === "fulfilled") showTop(top.value.queries);
  show();
}

byId("horizon").addEventListener("change", refresh);
byId("duration").addEventListener("change", refresh);
byId("archive").addEventListener("change", () => {
  archived = null;
  refresh();
});
refresh();
setInterval(refresh, 10000);
