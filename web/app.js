// Static dashboard: reads the JSON files written by src/export_web.py and draws the page.
// Nothing is calculated here except formatting, so the figures are those of the pipeline.

const PRODUCTS = ["Term Life", "Whole Life", "Endowment"];
const CHANNELS = ["Agency", "Bancassurance", "Digital"];
const ALL = "All";
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
// The charts take their colours and their text size from the roles in style.css
const ROOT = getComputedStyle(document.documentElement);
const colour = (role) => ROOT.getPropertyValue(`--color-${role}`).trim();
const CAPTION = parseFloat(ROOT.getPropertyValue("--text-caption")) * parseFloat(ROOT.fontSize);      // rem to px
const COLOURS = { page: colour("bg-page"), ink: colour("text-primary"), muted: colour("text-secondary"), border: colour("border-label"),
  grid: colour("chart-grid"), axis: colour("chart-axis"), line: colour("chart-line"), band: colour("chart-interval"),
  reference: colour("chart-reference"), red: colour("chart-danger"), green: colour("chart-success"), grey: colour("chart-inactive"),
  total: colour("chart-total"), up: colour("chart-increase"), down: colour("chart-decrease") };
const NARROW = window.matchMedia("(max-width: 51.25em)");     // the same width as in style.css

const state = { month: null, study: "mortality", basis: "ytd", product: ALL, channel: ALL, period: "month" };
const charts = {};
let site, log, data;

// ---------- helpers ----------

const $ = (id) => document.getElementById(id);

/** Create an element. Text is always set as text, never as HTML. */
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value !== null && value !== undefined) node.setAttribute(name, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

const whole = (x) => Math.round(x).toLocaleString("en-US");
const decimal = (x, digits = 1) => x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const percent = (x) => (x === null ? "n/a" : `${decimal(x * 100)}%`);
const billion = (x) => decimal(x / 1e9);
const rupiah = (text) => `Rp\u00a0${text}`;              // a line never ends between Rp and its amount
/** The arithmetic of a check: a line never ends between a figure and its sign or its unit. */
const unbroken = (text) => text.replace(/ = (?=\d)/g, "\u00a0=\u00a0").replace(/([+−]) (?=\d)/g, "$1\u00a0").replace(/(\d) (?=[a-z])/g, "$1\u00a0");
const signed = (x) => `${x < 0 ? "\u2212" : "+"}${billion(Math.abs(x))}`;
const monthName = (month) => `${MONTH_NAMES[Number(month.slice(5)) - 1]} ${month.slice(0, 4)}`;
/** "January to March 2026", but only "January 2026" for the first month. */
const yearToDate = (month) => (month.endsWith("-01") ? monthName(month) : `January to ${monthName(month)}`);
const PLURAL = new Intl.PluralRules("en");
const unit = (n, one, other) => (PLURAL.select(n) === "one" ? one : other);
const counted = (n, one, other) => `${whole(n)} ${unit(n, one, other)}`;
const capital = (text) => text[0].toUpperCase() + text.slice(1);
/** Tell a screen reader what has changed. The focus stays where it is. */
const announce = (text) => { $("status").textContent = text; };
const flagLabel = (flag) => el("span", { class: `flag ${flag.toLowerCase()}` }, capital(flag));

function fileSize(bytes) {
  return bytes >= 1e6 ? `${decimal(bytes / 1e6)} MB` : `${whole(bytes / 1e3)} KB`;
}

/** "2026-12-29T03:01:59+07:00" -> "29 December 2026, 03:01 (UTC+7)", without shifting the time zone. */
function runTime(iso) {
  const [date, time] = iso.split("T");
  const [year, month, day] = date.split("-").map(Number);
  const zone = time.match(/([+-])(\d\d):(\d\d)$/);
  const offset = zone ? ` (UTC${zone[1]}${Number(zone[2])}${zone[3] === "00" ? "" : `:${zone[3]}`})` : "";
  return `${day} ${MONTH_NAMES[month - 1]} ${year}, ${time.slice(0, 5)}${offset}`;
}

/** All months of one cell, as objects: [{month, actual, expected, ae, ...}, ...]. */
function series(study, basis, product = ALL, channel = ALL) {
  const rows = data.cells[[study, basis, product, channel].join("|")];
  return rows && rows.map((row, i) => ({ month: data.months[i],
    ...Object.fromEntries(data.cell_columns.map((name, j) => [name, row[j]])) }));
}

const latest = (...cell) => series(...cell)?.at(-1);

// ---------- page sections ----------

function renderSteps() {
  const figures = {
    data: counted(log.months[state.month].policy_rows, "policy row", "policy rows"),
    checks: `${counted(data.checks.length, "check", "checks")}, ${counted(sumOf(data.checks), "row", "rows")} with a problem`,
    exposure: `${whole(latest("lapse", "ytd").exposure)} policy-years`,
    ae: `${counted(latest("mortality", "ytd").actual, "death", "deaths")}, ${counted(latest("lapse", "ytd").actual, "lapse", "lapses")}`,
    reserve: `Unexplained difference ${rupiah(whole(data.reserve_check))}`,
    report: "Excel, commentary, web",
  };
  for (const node of document.querySelectorAll("[data-step]")) node.textContent = figures[node.dataset.step];
}

const sumOf = (checks) => checks.reduce((total, check) => total + check.rows_affected, 0);

function renderRunLog() {
  const line = log.months[state.month];
  const items = [
    ["Finished", runTime(line.run_at)],
    ["Rows processed", `${counted(line.policy_rows, "policy row", "policy rows")}, ${counted(line.event_rows, "event row", "event rows")}`],
    ["Checks run", String(line.checks_run)],
    [`Run time for ${monthName(state.month)}`, `${decimal(line.seconds)} seconds`],
    [`Total run time (${counted(log.last_run.months, "month", "months")})`, `${decimal(log.last_run.seconds)} seconds`],
  ];
  $("run-log").replaceChildren(...items.map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, value))));
}

function card(title, big, flag, ...small) {
  return el("div", {}, el("dt", {}, title),
    el("dd", { class: "big" }, big, flag ? flagLabel(flag) : null),
    ...small.map((text) => el("dd", { class: "small" }, text)));
}

function renderSummary() {
  const { inforce } = data;
  const change = inforce.closing - inforce.opening;
  const cards = [card("Policies in force", whole(inforce.closing), null,
    `${change < 0 ? "\u2212" : "+"}${whole(Math.abs(change))} during the month`,
    `${whole(inforce.new)} new, ${whole(inforce.lapse)} lapsed, ${whole(inforce.death + inforce.maturity)} died or matured`)];
  for (const study of ["mortality", "lapse"]) {
    const ytd = latest(study, "ytd");
    const month = latest(study, "month");
    cards.push(card(`${capital(study)} A/E, year to date`, percent(ytd.ae), ytd.flag,
      `95% interval ${percent(ytd.ci_low)} to ${percent(ytd.ci_high)}`,
      `${percent(ytd.ae_amount)} by sum assured`,
      `${percent(month.ae)} in the month alone (${month.flag})`));
  }
  const statuses = data.checks.map((check) => check.status);
  const worst = ["FAIL", "WARN", "PASS"].find((status) => statuses.includes(status));
  // C01-C05 exclude the rows they find; C06 and C07 only report a difference, which somebody has to look at
  const open = data.checks.filter((check) => ["C06", "C07"].includes(check.code) && check.status !== "PASS").map((check) => check.code);
  cards.push(card("Rows with a data problem", whole(sumOf(data.checks)), worst,
    `${statuses.filter((s) => s === "PASS").length} of ${statuses.length} checks passed`,
    open.length ? `Not reconciled: ${open.join(", ")}. See Data quality below` : "Problem rows are excluded from the calculation"));
  $("cards").replaceChildren(...cards);
  $("commentary").replaceChildren(...data.commentary.map((text) => el("li", {}, text)));
}

function matrixCell(cell) {
  return el("td", { class: cell.flag },
    el("span", { class: "ratio" }, percent(cell.ae), " ", el("small", {}, capital(cell.flag))),
    el("span", { class: "detail" }, `${percent(cell.ci_low)} to ${percent(cell.ci_high)}`),
    el("span", { class: "detail" }, el("span", {}, `A ${whole(cell.actual)}`), " ", el("span", {}, `E ${decimal(cell.expected)}`)),
    el("span", { class: "detail" }, `Z ${decimal(cell.z, 2)}`));
}

/** On a phone the rows are laid out as a list; the roles keep the table readable for a screen reader. */
function keepTable(table) {
  const roles = { THEAD: "rowgroup", TBODY: "rowgroup", TR: "row", TD: "cell" };
  table.setAttribute("role", "table");
  for (const node of table.querySelectorAll("thead, tbody, tr, td")) node.setAttribute("role", roles[node.tagName]);
  for (const node of table.querySelectorAll("th")) node.setAttribute("role", node.scope === "col" ? "columnheader" : "rowheader");
}

function renderMatrix() {
  const { study, basis } = state;
  const period = basis === "ytd" ? yearToDate(state.month) : monthName(state.month);
  $("matrix-title").textContent = `${capital(study)} A/E by number of policies, ${period}`;
  const onlyTotal = study === "mortality" && basis === "month";
  const columns = onlyTotal ? [ALL] : [...CHANNELS, ALL];
  const rows = onlyTotal ? [ALL] : [...PRODUCTS, ALL];
  const channelName = (c) => (c === ALL ? "All channels" : c === "Bancassurance" ? "Banc\u00adassurance" : c);
  $("matrix").replaceChildren(
    el("colgroup", {}, el("col"), ...columns.map(() => el("col"))),
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Product"),
      ...columns.map((c) => el("th", { scope: "col" }, channelName(c))))),
    el("tbody", {}, ...rows.map((p) => el("tr", {},
      el("th", { scope: "row" }, p === ALL ? "All products" : p),
      ...columns.map((c) => matrixCell(latest(study, basis, p, c)))))));
  keepTable($("matrix"));
  $("matrix-note").textContent = onlyTotal
    ? "One month has too few deaths to split by product or channel, so only the whole portfolio is shown. Choose Year to date for the full table."
    : "Each cell shows A/E, its 95% interval, actual (A) and expected (E) events, and credibility Z. A total can be red because of one segment inside it.";
}

// ---------- trend chart ----------

const crosshair = {
  id: "crosshair",
  afterDatasetsDraw(chart) {
    const active = chart.tooltip?.getActiveElements?.()[0];
    if (!active) return;
    const { ctx, chartArea } = chart;
    ctx.save();
    ctx.strokeStyle = COLOURS.muted;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(active.element.x, chartArea.top);
    ctx.lineTo(active.element.x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

const TOOLTIP = { backgroundColor: COLOURS.page, titleColor: COLOURS.ink, bodyColor: COLOURS.ink, borderColor: COLOURS.border,
  borderWidth: 1, padding: 10, displayColors: false, titleFont: { weight: 600 }, bodySpacing: 4 };
const POINTS = { red: { style: "rectRot", radius: 7, colour: COLOURS.red }, green: { style: "triangle", radius: 6, colour: COLOURS.green },
  grey: { style: "circle", radius: 4, colour: COLOURS.grey }, normal: { style: "circle", radius: 4, colour: COLOURS.line } };

function renderTrend() {
  const { study, basis } = state;
  const locked = study === "mortality" && basis === "month";
  $("product").disabled = $("channel").disabled = locked;
  $("product").value = locked ? ALL : state.product;
  $("channel").value = locked ? ALL : state.channel;
  const product = $("product").value;
  const channel = $("channel").value;
  const points = series(study, basis, product, channel);
  const segment = product === ALL && channel === ALL ? "whole portfolio"
    : [product === ALL ? "all products" : product, channel === ALL ? "all channels" : channel].join(", ");
  const title = `${capital(study)} trend, ${segment}: A/E ${basis === "ytd" ? "year to date" : "of each month"}`;
  $("trend-title").textContent = title;

  // The first months of a small segment can have very wide intervals; they are cut off at 400%
  const highest = Math.max(1.25, ...points.map((p) => p.ci_high ?? 0));
  const lowest = Math.min(0.75, ...points.map((p) => p.ci_low ?? 1));
  const step = highest - lowest > 1.25 ? 0.5 : 0.25;          // both steps have a tick at 100%
  const top = Math.min(4, Math.ceil(highest / step) * step);
  const bottom = Math.floor(lowest / step) * step;
  $("trend-note").textContent = [
    basis === "ytd" ? "Each point covers January up to that month." : "Each point covers one month.",
    locked ? "Monthly mortality is shown for the whole portfolio only." : "",
    highest > top ? "The interval is cut off at 400%; the table has the full figures." : ""].filter(Boolean).join(" ");

  for (const key of document.querySelectorAll("[data-flag]")) key.hidden = !points.some((p) => p.flag === key.dataset.flag);

  const last = points.at(-1);
  const canvas = $("trend");
  canvas.setAttribute("aria-label", `${title}. ${monthName(last.month)}: ${percent(last.ae)}, 95% interval ` +
    `${percent(last.ci_low)} to ${percent(last.ci_high)}, ${last.flag}. All figures are in the table below.`);
  $("trend-table").replaceChildren(
    el("thead", {}, el("tr", {}, ...["Month", "Actual", "Expected", "A/E", "95% low", "95% high", "Flag"].map((name, i) =>
      el("th", { scope: "col", class: i === 0 ? "text" : null }, name)))),
    el("tbody", {}, ...points.map((p) => el("tr", {}, el("th", { scope: "row", class: "text" }, monthName(p.month)),
      ...[whole(p.actual), decimal(p.expected), percent(p.ae), percent(p.ci_low), percent(p.ci_high)].map((t) => el("td", {}, t)),
      el("td", {}, flagLabel(p.flag))))));

  const year = state.month.slice(0, 4);
  const labels = MONTH_NAMES.map((name) => name.slice(0, 3));
  const at = (name) => labels.map((_, i) => points.find((p) => p.month === `${year}-${String(i + 1).padStart(2, "0")}`)?.[name] ?? null);
  const flags = at("flag").map((flag) => POINTS[flag ?? "normal"]);
  draw("trend", {
    type: "line",
    data: { labels, datasets: [                    // a lower "order" is drawn on top
      { order: 3, data: at("ci_low"), borderWidth: 0, pointRadius: 0, pointHoverRadius: 0, fill: false },
      { order: 3, data: at("ci_high"), borderWidth: 0, pointRadius: 0, pointHoverRadius: 0, fill: "-1", backgroundColor: COLOURS.band },
      { order: 2, data: labels.map(() => 1), borderColor: COLOURS.reference, borderWidth: 1.5, borderDash: [5, 4], pointRadius: 0, pointHoverRadius: 0 },
      { order: 1, data: at("ae"), borderColor: COLOURS.line, borderWidth: 2, pointStyle: flags.map((f) => f.style),
        pointRadius: flags.map((f) => f.radius), pointHoverRadius: flags.map((f) => f.radius + 2),
        pointBackgroundColor: flags.map((f) => f.colour), pointBorderColor: COLOURS.page, pointBorderWidth: 1.5 },
      // January alone is one point, too few for a band, so its interval is a bar
      ...(points.length === 1 ? [{ type: "bar", order: 3, data: [[last.ci_low, last.ci_high]], backgroundColor: COLOURS.band, barThickness: 16 }] : []),
    ] },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { offset: true, grid: { display: false }, border: { color: COLOURS.axis }, ticks: { color: COLOURS.muted, maxRotation: 0 } },
        y: { min: bottom, max: top, border: { display: false }, grid: { color: COLOURS.grid },
          ticks: { color: COLOURS.muted, stepSize: step, callback: (value) => `${Math.round(value * 100)}%` } },
      },
      plugins: { legend: { display: false }, tooltip: { ...TOOLTIP, filter: (item) => item.datasetIndex === 3,
        callbacks: {
          title: (items) => (items.length ? monthName(points[items[0].dataIndex].month) : ""),
          label: (item) => {
            const p = points[item.dataIndex];
            return [`A/E ${percent(p.ae)} (${p.flag})`, `95% interval ${percent(p.ci_low)} to ${percent(p.ci_high)}`,
              `Actual ${whole(p.actual)}, expected ${decimal(p.expected)}`];
          },
        } } },
    },
    plugins: [crosshair],
  });
}

// ---------- reserve waterfall ----------

const MOVEMENTS = [["opening", "Opening"], ["new_business", "New business"], ["in_force_change", "In-force change"],
  ["death", "Deaths"], ["lapse", "Lapses"], ["maturity", "Maturities"], ["closing", "Closing"]];

const LABEL_GAP = 6;
const labelFont = () => `600 ${CAPTION}px ${getComputedStyle(document.body).fontFamily}`;

/** The space a value needs beside a horizontal bar. It is the same on every screen, so it cannot be a share of the axis. */
function labelSpace(labels) {
  const ctx = $("waterfall").getContext("2d");
  ctx.save();
  ctx.font = labelFont();
  const widest = Math.max(...labels.map((text) => ctx.measureText(text).width));
  ctx.restore();
  return LABEL_GAP + Math.ceil(widest);
}

const valueLabels = {
  id: "valueLabels",
  afterDatasetsDraw(chart) {
    const { ctx } = chart;
    const horizontal = chart.options.indexAxis === "y";
    ctx.save();
    ctx.fillStyle = COLOURS.ink;
    ctx.font = labelFont();
    ctx.textAlign = horizontal ? "left" : "center";
    ctx.textBaseline = horizontal ? "middle" : "bottom";
    chart.getDatasetMeta(0).data.forEach((bar, i) => {
      const text = chart.data.datasets[0].labels[i];
      if (horizontal) ctx.fillText(text, Math.max(bar.x, bar.base) + LABEL_GAP, bar.y);
      else ctx.fillText(text, bar.x, Math.min(bar.y, bar.base) - 5);
    });
    ctx.restore();
  },
};

/** For a screen reader, which may skip a minus sign. */
const spoken = (x) => `${x < 0 ? "minus" : "plus"} ${billion(Math.abs(x))}`;
const isTotal = (key) => key === "opening" || key === "closing";

function renderReserves() {
  const values = data.reserves[state.period];
  const horizontal = NARROW.matches;
  let level = 0;
  const bars = MOVEMENTS.map(([key]) => {
    if (isTotal(key)) {
      level = values[key];
      return [null, level];
    }
    const from = level;
    level += values[key];
    return [from, level];
  });
  const levels = bars.flat().filter((x) => x !== null);
  const range = Math.max(...levels) - Math.min(...levels);
  const step = 10 ** Math.floor(Math.log10(range));
  const floor = Math.floor((Math.min(...levels) - range * 0.25) / step) * step;
  const ceiling = Math.max(...levels) + (horizontal ? 0 : range * 0.12);
  const labels = MOVEMENTS.map(([key]) => (isTotal(key) ? billion : signed)(values[key]));

  const period = state.period === "ytd" ? yearToDate(state.month) : monthName(state.month);
  $("reserve-chart-title").textContent = `Net premium reserve in Rp billion, ${period}`;
  $("waterfall").setAttribute("aria-label", `Reserve movement in Rp billion, ${period}: ` +
    MOVEMENTS.map(([key, name]) => `${name} ${(isTotal(key) ? billion : spoken)(values[key])}`).join(", ") + ".");
  const valueAxis = { min: floor, max: ceiling, border: { display: false }, grid: { color: COLOURS.grid },
    ticks: { color: COLOURS.muted, maxTicksLimit: horizontal ? 4 : 7, includeBounds: false, callback: (v) => whole(v / 1e9) } };
  const nameAxis = { grid: { display: false }, border: { color: COLOURS.axis }, ticks: { color: COLOURS.ink, autoSkip: false } };
  draw("waterfall", {
    type: "bar",
    data: { labels: MOVEMENTS.map(([, name]) => name), datasets: [{
      data: bars.map(([from, to]) => [from ?? floor, to]),
      labels,
      backgroundColor: MOVEMENTS.map(([key]) => (isTotal(key) ? COLOURS.total
        : values[key] < 0 ? COLOURS.down : COLOURS.up)),
      borderSkipped: false, borderRadius: 3, barPercentage: 0.72, categoryPercentage: 0.9, minBarLength: 2,
    }] },
    options: {
      indexAxis: horizontal ? "y" : "x",
      layout: { padding: { right: horizontal ? labelSpace(labels) : 0 } },
      scales: horizontal ? { x: valueAxis, y: nameAxis } : { x: nameAxis, y: valueAxis },
      events: [],                                  // every bar already shows its value, so there is no tooltip
      plugins: { legend: { display: false } },
    },
    plugins: [valueLabels],
  });
  $("reserve-check").replaceChildren(...(data.reserve_check === 0
    ? [flagLabel("PASS"), ` Opening plus all movements minus closing: ${rupiah(0)}, in every month up to ${monthName(state.month)}.`]
    : [flagLabel("FAIL"), ` The reserve movement does not reconcile. The differences for ${yearToDate(state.month)} add up to ` +
      `${rupiah(whole(data.reserve_check))}. Do not use the reserve figures until this is resolved.`]));
}

function draw(id, config) {
  charts[id]?.destroy();
  const missing = !window.Chart;                    // the library comes from a CDN
  $(id).parentElement.hidden = missing;
  $(`${id}-missing`).hidden = !missing;
  if (missing) return;
  // No animation: the charts are redrawn at every click, and the tooltip has to keep up with the crosshair
  config.options = { responsive: true, maintainAspectRatio: false, animation: false, ...config.options };
  charts[id] = new Chart($(id), config);
}

// ---------- data quality, data, methodology ----------

function renderChecks() {
  $("checks").replaceChildren(
    el("thead", {}, el("tr", {}, ...["Code", "Check", "Rows", "Status", "Result", "Example policies"].map((name) =>
      el("th", { scope: "col", class: name === "Rows" ? "count" : null }, name)))),
    el("tbody", {}, ...data.checks.map((check) => el("tr", {},
      el("th", { scope: "row" }, check.code), el("td", {}, check.check),
      el("td", { class: "count", "data-unit": unit(check.rows_affected, "row affected", "rows affected") }, whole(check.rows_affected)), el("td", {}, flagLabel(check.status)),
      el("td", { class: "what" }, unbroken(check.detail)), el("td", { class: "ids" }, check.example_policy_ids.slice(0, 3).join(", "))))));
  keepTable($("checks"));
}

function renderDownloads() {
  const report = `Monthly_Monitoring_${state.month}.xlsx`;
  const button = (file, title, main) => el("a", { class: main ? "download main" : "download", href: `downloads/${file}`, download: file }, title,
    el("small", {}, `${file}, ${fileSize(site.downloads[file])}`));
  $("downloads").replaceChildren(button(report, `Excel report, ${monthName(state.month)}`, true),
    button("data_example.csv", "Example data, full year"));
}

function renderFixed(preview) {
  const repeats = preview.rows_total - preview.policies;
  $("data-size").textContent = `${counted(preview.policies, "policy", "policies")}, one row per policy with its event. ` +
    "The event columns are empty while a policy is in force. The file is the raw input, so it still contains the inserted errors, " +
    `including ${counted(repeats, "duplicate row", "duplicate rows")}.`;
  const numeric = preview.columns.map((_, j) => preview.rows.some((row) => typeof row[j] === "number"));
  const kind = (j) => (numeric[j] ? null : "text");
  $("preview").replaceChildren(
    el("thead", {}, el("tr", {}, ...preview.columns.map((c, j) => el("th", { scope: "col", class: kind(j) }, c.name)))),
    el("tbody", {}, ...preview.rows.map((row) => el("tr", {}, ...row.map((value, j) => el(j ? "td" : "th", { class: kind(j), scope: j ? null : "row" },
      value === null ? "" : typeof value === "number" ? whole(value) : value))))));
  $("dictionary").replaceChildren(...preview.columns.flatMap((c) => [el("dt", {}, c.name), el("dd", {}, c.meaning)]));

  $("deviations").replaceChildren(...site.deviations.map((d) =>
    el("li", {}, `${d.segment} ${d.study}: ${decimal(d.multiplier, 2)} times the assumption from ${monthName(d.from_month)}`)));
  $("data-errors").replaceChildren(...site.data_errors.map((d) =>
    el("li", {}, `${capital(d.error)}: ${counted(d.rows, "row", "rows")} in the full year, found by check ${d.found_by}`)));
  $("assumptions").replaceChildren(...Object.entries(site.assumptions).flatMap(([name, text]) => [el("dt", {}, name), el("dd", {}, text)]));
  $("methods").replaceChildren(...site.methodology.map(([topic, parts]) => el("details", { open: topic === "Limitations" ? "" : null },
    el("summary", {}, topic), el("p", {}, ...parts.map((part) => typeof part === "string" ? part :
      el("span", { class: part.own_line ? "formula" : null, "data-tex": part.tex }, part.text))))));
  typeset();

  $("author").textContent = site.author ? `${site.author}. ` : "";
  $("updated").textContent = `Updated ${runTime(log.last_run.run_at)}`;
  if (/^https:\/\//.test(site.repository)) {
    $("repository").href = site.repository;
    $("repository").hidden = false;
  }
}

// ---------- formulas ----------

const KATEX = "https://cdn.jsdelivr.net/npm/katex@0.19.4/dist/katex.min";
const added = (tag, attributes) => new Promise((resolve, reject) => {
  const node = el(tag, { ...attributes, crossorigin: "anonymous" });
  node.onload = resolve;
  node.onerror = reject;
  document.head.append(node);
});
// The page does not wait for KaTeX. If its script or its styles do not arrive, the formulas stay as plain text.
const katexReady = Promise.all([
  added("link", { rel: "stylesheet", href: `${KATEX}.css`, integrity: "sha384-nlzWi9YwcXO4IOKWHnKc+U6Uh754Ql8KWUBUwJPgFpqCR0ChfpE448iLCZAkLg3z" }),
  added("script", { src: `${KATEX}.js`, integrity: "sha384-thazbaCpP+I6tVPDyFZFqjnu9Pqd1h2QBusTc8yYsmRgA5X1x4igiZRq5vt5BxU5" }),
]);

/** Draw every formula on the page. One on its own line has full-size fractions and still wraps on a phone. */
function typeset() {
  katexReady.then(() => document.querySelectorAll("[data-tex]").forEach((node) =>
    katex.render((node.classList.contains("formula") ? "\\displaystyle " : "") + node.dataset.tex, node, { throwOnError: false })), () => {});
}

// ---------- loading and controls ----------

async function getJson(name) {
  const response = await fetch(`data/${name}.json`);
  if (!response.ok) throw new Error(`data/${name}.json: ${response.status}`);
  return response.json();
}

function renderMonth() {
  document.querySelectorAll(".month-name").forEach((node) => { node.textContent = monthName(state.month); });
  document.querySelectorAll(".period-name").forEach((node) => { node.textContent = yearToDate(state.month); });
  renderSteps();
  renderRunLog();
  renderSummary();
  renderMatrix();
  renderTrend();
  renderReserves();
  renderChecks();
  renderDownloads();
}

function pickMonth(month) {
  state.month = month;
  const position = site.months.indexOf(month);
  $("month").value = month;
  // Not "disabled": the button would lose the focus as soon as the first or the last month is reached
  $("previous").setAttribute("aria-disabled", position === 0);
  $("next").setAttribute("aria-disabled", position === site.months.length - 1);
}

async function showMonth(month) {
  pickMonth(month);
  const main = document.querySelector("main");
  main.classList.add("loading");
  $("problem").textContent = "";                   // so that the same problem is announced again
  try {
    const loaded = await getJson(month);
    if (state.month !== month) return;             // another month was chosen in the meantime
    data = loaded;
    renderMonth();
    announce(`Showing ${monthName(month)}`);
    history.replaceState(null, "", `?month=${month}${location.hash}`);
  } catch (error) {
    if (state.month !== month) return;
    showProblem(error, month);
    if (data) pickMonth(data.month);               // the picker must name the month whose figures are on the page
  }
  main.classList.remove("loading");
}

function showProblem(error, month) {
  console.error(error);
  let text = "The data could not be loaded. Check your connection and reload the page.";
  if (location.protocol === "file:") {
    text = "The page cannot read its data when it is opened as a file. Run \u201cpython -m http.server\u201d in the web folder and open http://localhost:8000.";
  } else if (data && data.month !== month) {
    text = `${monthName(month)} could not be loaded, so the page still shows ${monthName(data.month)}. Check your connection and choose the month again.`;
  }
  $("problem").textContent = text;
  document.body.classList.toggle("empty", !data);
}

function connectControls() {
  $("month").addEventListener("change", (event) => showMonth(event.target.value));
  const move = (by) => () => {
    const month = site.months[site.months.indexOf(state.month) + by];
    if (month) showMonth(month);
  };
  $("previous").addEventListener("click", move(-1));
  $("next").addEventListener("click", move(1));

  const redraw = { study: ["matrix-title", renderMatrix, renderTrend], basis: ["matrix-title", renderMatrix, renderTrend],
    period: ["reserve-chart-title", renderReserves] };
  for (const [name, [title, ...renders]] of Object.entries(redraw)) {
    for (const input of document.querySelectorAll(`input[name="${name}"]`)) {
      input.checked = input.value === state[name];     // browsers may restore an earlier choice on reload
      input.addEventListener("change", () => {
        state[name] = input.value;
        renders.forEach((render) => render());
        announce($(title).textContent);
      });
    }
  }
  for (const name of ["product", "channel"]) {
    $(name).addEventListener("change", (event) => {
      state[name] = event.target.value;
      renderTrend();
      announce($("trend-title").textContent);
    });
  }
  const steps = [...document.querySelectorAll("#flow button")];
  for (const button of steps) {
    button.addEventListener("click", () => {
      const open = button.getAttribute("aria-expanded") === "true";
      for (const other of steps) {
        const expanded = other === button && !open;
        other.setAttribute("aria-expanded", String(expanded));
        $(other.getAttribute("aria-controls")).hidden = !expanded;
      }
    });
  }
  // The tooltip covers part of the chart; Escape removes it without moving the pointer
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !charts.trend) return;
    charts.trend.tooltip.setActiveElements([], { x: 0, y: 0 });
    charts.trend.setActiveElements([]);
    charts.trend.update();
  });
  NARROW.addEventListener("change", () => data && renderReserves());
}

async function start() {
  try {
    let preview;
    [site, log, preview] = await Promise.all([getJson("index"), getJson("run_log"), getJson("preview")]);
    $("month").replaceChildren(...site.months.map((month) => el("option", { value: month }, monthName(month))));
    renderFixed(preview);
    connectControls();
    const asked = new URLSearchParams(location.search).get("month");
    await showMonth(site.months.includes(asked) ? asked : site.months.at(-1));
  } catch (error) {
    showProblem(error);
  }
}

if (window.Chart) {
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = CAPTION;
  // A canvas keeps the font it was drawn with, so the charts are drawn again when the page's own font has arrived
  document.fonts.load(labelFont()).then(() => {
    if (!data) return;
    renderTrend();
    renderReserves();
  }, () => {});
}
start();
