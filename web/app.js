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
const files = {};               // the months that have been loaded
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
/** A line never ends between a figure and the word that belongs to it, or after a sign. */
const unbroken = (text) => text.replace(/ = (?=\d)/g, "\u00a0=\u00a0").replace(/([+−]) (?=\S)/g, "$1\u00a0").replace(/(\d) (?=[a-z])/g, "$1\u00a0");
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
const flagLabel = (flag) => el("span", { class: `flag ${flag.toLowerCase()}`, "data-live": "flag" }, capital(flag));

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

// ---------- motion ----------

const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");
const GLIDE = ROOT.getPropertyValue("--glide").trim();
/** Without motion a change is a short fade. A tab in the background shows the end result at once. */
const still = () => REDUCED.matches || document.hidden;
let heading = 1;                // 1 when the page moves on to a later month, -1 when it goes back

/** Bring a node in from another state to the one it has in the page. */
function play(node, from, duration, options = {}) {
  if (document.hidden) return null;
  return node.animate([{ ...(REDUCED.matches ? { opacity: 0 } : from), offset: 0 }], { duration, easing: "ease-out", fill: "backwards", ...options });
}
const enter = (node, delay = 0) => play(node, { opacity: 0, translate: "0 12px", filter: "blur(4px)" }, 300, { delay });

/** A window on a word or a figure: the new one rolls in and the old one rolls out. With a step, each character starts a little later. */
function wheel(before, after, up, { step = 0, from = {} } = {}) {
  const away = up ? 1 : -1;
  const line = (text, keyframes) => (step ? [...text] : [text]).map((part, i) => {
    const node = el("span", {}, part);
    node.animate(keyframes, { duration: 450, delay: i * step, easing: GLIDE, fill: "both" });
    return node;
  });
  return el("span", { class: "wheel" },
    el("span", {}, ...line(after, [{ translate: `0 ${away * 100}%`, opacity: 0 }, { opacity: 1, offset: 0.7 }, { translate: "0 0", opacity: 1 }])),
    el("span", { "aria-hidden": "true" }, ...line(before, [{ translate: "0 0", opacity: 1, ...from }, { opacity: 0, offset: 0.7 }, { translate: `0 ${-away * 100}%`, opacity: 0 }])));
}

/** Roll a figure from its first character that differs, upwards if the figure has grown. Only values that are in the data are ever shown. */
function roll(node, before) {
  const after = node.textContent;
  if (still()) return void play(node, { opacity: 0 }, 150);
  const value = (text) => parseFloat(text.replace(/[^\d.]/g, ""));
  const up = !(value(after) < value(before));
  let same = 0;
  while (same < after.length && after[same] === before[same]) same += 1;
  node.replaceChildren(after.slice(0, same), wheel(before.slice(same), after.slice(same), up, { step: 20 }));
  node.shows = after;                                          // while it rolls, the node also holds the old figure
  setTimeout(() => { if (node.shows === after) node.textContent = after; }, 500 + 20 * after.length);
}

/** How a part of the page goes from what it showed to what it shows now, by its data-live attribute. */
const MOVES = {
  roll: (node, was) => was.text !== node.textContent && roll(node, was.text),
  swap: (node, was) => was.text !== node.textContent && play(node, { opacity: 0, translate: `0 ${6 * heading}px` }, 250),
  flag: (node, was) => was.text !== node.textContent && play(node, { opacity: 0, scale: 0.8 }, 300, { easing: GLIDE }),
  tint: (node, was) => was.colour !== getComputedStyle(node).backgroundColor && node.animate([{ backgroundColor: was.colour, offset: 0 }], { duration: 300, easing: "ease-out" }),
};
const live = (box) => [...box.querySelectorAll("[data-live]")];

/** Fill a block. What was already there with another value moves to the new one; the rest of the block stays still. */
function put(box, children) {
  const before = live(box).map((node) => ({ text: node.shows ?? node.textContent, colour: node.dataset.live === "tint" ? getComputedStyle(node).backgroundColor : null }));
  box.replaceChildren(...children);
  if (before.length) live(box).forEach((node, i) => (before[i] ? MOVES[node.dataset.live](node, before[i]) : enter(node)));
}

function write(node, text) {
  const was = { text: node.textContent };
  if (was.text === text) return;
  node.textContent = text;
  if (was.text) MOVES.swap(node, was);
}

/** Build something as it is in another month. */
function inMonth(month, build) {
  const now = [state.month, data];
  [state.month, data] = [month, files[month]];
  try { return build(); } finally { [state.month, data] = now; }
}

/** Put an invisible copy of every version behind a block. The block is then as tall as its tallest version, and nothing below it moves. */
function hold(id, versions) {
  const node = $(id);
  for (const ghost of node.parentElement.querySelectorAll(":scope > .ghost")) ghost.remove();
  node.after(...versions.map((children) => {
    const ghost = node.cloneNode(false);
    for (const name of ["id", "aria-labelledby"]) ghost.removeAttribute(name);
    ghost.classList.add("ghost");
    ghost.setAttribute("aria-hidden", "true");
    ghost.append(...children);
    return ghost;
  }));
}
const everyMonth = (build) => site.months.filter((month) => files[month]).map((month) => inMonth(month, build));

function holdMonths() {
  hold("cards", everyMonth(cards));
  hold("commentary", everyMonth(commentary));
  hold("run-log", everyMonth(runLog));
  hold("reserve-check", everyMonth(reserveCheck));
  hold("checks", everyMonth(checkTable));
}

/** Keep a node where it is on the screen while the content above it changes height. */
function pin(node, change, duration = 0) {
  const root = document.documentElement;
  const top = node.getBoundingClientRect().top;
  const back = () => scrollBy({ top: node.getBoundingClientRect().top - top, behavior: "instant" });
  root.style.overflowAnchor = "none";                          // the browser's own correction would count twice
  change();
  back();
  const end = performance.now() + (still() ? 0 : duration);
  const stop = new AbortController();                          // a reader who scrolls takes over
  for (const type of ["wheel", "touchmove", "keydown"]) addEventListener(type, () => stop.abort(), { signal: stop.signal, passive: true });
  const follow = () => {
    if (!stop.signal.aborted && performance.now() < end) { back(); requestAnimationFrame(follow); return; }
    if (!stop.signal.aborted) back();
    stop.abort();
    root.style.overflowAnchor = "";
  };
  requestAnimationFrame(follow);
}

/** The block in the middle of the screen: what the reader is looking at. */
const inView = () => [...document.querySelectorAll(".poster, main section > *")].find((node) => node.getBoundingClientRect().bottom > innerHeight * 0.45) ?? document.body;

// ---------- page sections ----------

/** The name of the month rolls; the year only moves over to its new place. */
function renderTitle() {
  const box = document.querySelector(".month-name");
  const [name, year] = monthName(state.month).split(" ");
  const [oldName, oldYear] = box.children;
  if (oldName?.shows === name) return;
  const word = el("span", {}, name);
  word.shows = name;
  const number = el("span", { class: "year" }, year);
  if (!oldName) {
    box.replaceChildren(word, " ", number);
    enter(box);
    return;
  }
  const left = oldYear.getBoundingClientRect().left;
  const { translate, opacity } = getComputedStyle(oldName.querySelector(".wheel span span") ?? oldName);     // it may still be rolling
  box.replaceChildren(word, " ", number);
  if (still()) return void play(box, { opacity: 0 }, 150);
  word.replaceChildren(wheel(oldName.shows, name, heading > 0, { from: { translate: translate === "none" ? "0 0" : translate, opacity } }));
  setTimeout(() => { if (word.isConnected) word.textContent = name; }, 500);
  number.animate([{ translate: `${left - number.getBoundingClientRect().left}px 0`, offset: 0 }], { duration: 450, easing: GLIDE });
}

function renderSteps() {
  const figures = {
    data: counted(log.months[state.month].policy_rows, "policy row", "policy rows"),
    checks: `${counted(data.checks.length, "check", "checks")}, ${counted(sumOf(data.checks), "row", "rows")} with a problem`,
    exposure: `${whole(latest("lapse", "ytd").exposure)} policy-\u2060years`,      // the word joiner keeps the word on one line
    ae: `${counted(latest("mortality", "ytd").actual, "death", "deaths")}, ${counted(latest("lapse", "ytd").actual, "lapse", "lapses")}`,
    reserve: `Unexplained difference ${rupiah(whole(data.reserve_check))}`,
    report: "Excel, commentary, web",
  };
  for (const node of document.querySelectorAll("[data-step]")) write(node, figures[node.dataset.step]);
}

const sumOf = (checks) => checks.reduce((total, check) => total + check.rows_affected, 0);

function runLog() {
  const line = log.months[state.month];
  const items = [
    ["Finished", runTime(line.run_at)],
    ["Rows processed", `${counted(line.policy_rows, "policy row", "policy rows")}, ${counted(line.event_rows, "event row", "event rows")}`],
    ["Checks run", String(line.checks_run)],
    [`Run time for ${monthName(state.month)}`, `${decimal(line.seconds)} seconds`],
    [`Total run time (${counted(log.last_run.months, "month", "months")})`, `${decimal(log.last_run.seconds)} seconds`],
  ];
  return items.map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", { "data-live": "swap" }, value)));
}

function card(title, big, flag, ...small) {
  return el("div", {}, el("dt", {}, title),
    el("dd", { class: "big" }, el("span", { "data-live": "roll" }, big), flag ? flagLabel(flag) : null),
    ...small.map((text) => el("dd", { class: "small", "data-live": "swap" }, text)));
}

function cards() {
  const { inforce } = data;
  const change = inforce.closing - inforce.opening;
  const list = [card("Policies in force", whole(inforce.closing), null,
    `${change < 0 ? "\u2212" : "+"}${whole(Math.abs(change))} during the month`,
    unbroken(`${whole(inforce.new)} new, ${whole(inforce.lapse)} lapsed, ${whole(inforce.death + inforce.maturity)} died or matured`))];
  for (const study of ["mortality", "lapse"]) {
    const ytd = latest(study, "ytd");
    const month = latest(study, "month");
    list.push(card(`${capital(study)} A/E, year to date`, percent(ytd.ae), ytd.flag,
      `95% interval ${percent(ytd.ci_low)} to ${percent(ytd.ci_high)}`,
      `${percent(ytd.ae_amount)} by sum assured`,
      `${percent(month.ae)} in the month alone (${month.flag})`));
  }
  const statuses = data.checks.map((check) => check.status);
  const worst = ["FAIL", "WARN", "PASS"].find((status) => statuses.includes(status));
  // C01-C05 exclude the rows they find; C06 and C07 only report a difference, which somebody has to look at
  const open = data.checks.filter((check) => ["C06", "C07"].includes(check.code) && check.status !== "PASS").map((check) => check.code);
  list.push(card("Rows with a data problem", whole(sumOf(data.checks)), worst,
    `${statuses.filter((s) => s === "PASS").length} of ${statuses.length} checks passed`,
    open.length ? `Not reconciled: ${open.join(", ")}. See Data quality below` : "Problem rows are excluded from the calculation"));
  return list;
}

const commentary = () => data.commentary.map((text) => el("li", { "data-live": "swap" }, unbroken(text)));

function renderSummary() {
  const first = !$("cards").children.length;
  put($("cards"), cards());
  if (first) [...$("cards").children].forEach((node, i) => enter(node, 100 + i * 100));
  // On a narrow screen the commentary keeps its own height, because an empty space for five findings would fill the screen
  const box = $("commentary-box");
  const from = box.getBoundingClientRect().height;
  box.getAnimations().forEach((animation) => animation.cancel());
  put($("commentary"), commentary());
  const { top, bottom, height } = box.getBoundingClientRect();
  if (first || still() || from === height || bottom < 0 || top > innerHeight) return;
  box.animate([{ height: `${from}px`, overflow: "clip" }, { height: `${height}px`, overflow: "clip" }], { duration: 400, easing: GLIDE });
}

/** An empty cell keeps the room of its figures, so that the table has the same shape with one total as with all segments. */
function matrixCell(cell, empty = false) {
  const detail = { class: "detail", "aria-hidden": empty ? "true" : null };
  return el("td", { class: empty ? "none" : cell.flag, "data-live": "tint" },
    el("span", { class: "ratio" }, el("span", { "data-live": "roll" }, empty ? "\u2013" : percent(cell.ae)), " ",
      el("small", { "data-live": "swap", "aria-hidden": detail["aria-hidden"] }, capital(cell.flag))),
    empty ? el("span", { class: "visually-hidden" }, "Not shown") : null,
    el("span", { ...detail, "data-live": "swap" }, el("span", {}, `${percent(cell.ci_low)} to`), " ", el("span", {}, percent(cell.ci_high))),
    el("span", { ...detail, class: "detail counts", "data-live": "swap" }, el("span", {}, `A ${whole(cell.actual)}`), " ", el("span", {}, `E ${decimal(cell.expected)}`)),
    el("span", { ...detail, "data-live": "swap" }, `Z ${decimal(cell.z, 2)}`));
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
  const title = (name, period) => `${capital(name)} A/E by number of policies, ${period}`;
  write($("matrix-title"), title(study, basis === "ytd" ? yearToDate(state.month) : monthName(state.month)));
  hold("matrix-title", site.months.map((month) => [title("mortality", yearToDate(month))]));      // the longest titles
  const onlyTotal = study === "mortality" && basis === "month";
  const columns = [...CHANNELS, ALL];
  const rows = [...PRODUCTS, ALL];
  const channelName = (c) => (c === ALL ? "All channels" : c === "Bancassurance" ? "Banc\u00adassurance" : c);
  put($("matrix"), [
    el("colgroup", {}, el("col"), ...columns.map(() => el("col"))),
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Product"),
      ...columns.map((c) => el("th", { scope: "col" }, channelName(c))))),
    el("tbody", {}, ...rows.map((p) => el("tr", {},
      el("th", { scope: "row" }, p === ALL ? "All products" : p),
      ...columns.map((c) => (onlyTotal && (p !== ALL || c !== ALL) ? matrixCell(latest(study, "ytd", p, c), true)
        : matrixCell(latest(study, basis, p, c)))))))]);
  keepTable($("matrix"));
  write($("matrix-note"), onlyTotal
    ? "One month has too few deaths to split by product or channel, so only the whole portfolio is shown. Choose Year to date for the full table."
    : "Each cell shows A/E, its 95% interval, actual (A) and expected (E) events, and credibility Z. A total can be red because of one segment inside it.");
}

// ---------- trend chart ----------

/** The vertical line at the month under the pointer. It moves together with the tooltip. */
const crosshair = {
  id: "crosshair",
  afterDatasetsDraw(chart) {
    const { tooltip, ctx, chartArea } = chart;
    if (!tooltip?.opacity) return;
    ctx.save();
    ctx.globalAlpha = tooltip.opacity;
    ctx.strokeStyle = COLOURS.muted;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(tooltip.caretX, chartArea.top);
    ctx.lineTo(tooltip.caretX, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

/** The interval and the line reach only as far as the last month, so they grow and shrink with it. */
const [MARKS, LINE] = [1, 2];
const reveal = {
  id: "reveal",
  beforeDatasetsDraw(chart) {
    const { ctx, chartArea: { left, top, width, height }, scales: { x, y }, now } = chart;
    if (!now) return;
    const months = now.high.flatMap((high, i) => (high === null ? [] : [i]));
    ctx.save();
    ctx.fillStyle = COLOURS.band;
    ctx.beginPath();
    ctx.rect(left, top, width, height);
    ctx.clip();
    // January alone is one point, too few for a band, so its interval is a bar. It gets thinner as the band opens
    const bar = 16 * (1 - between(now.reach, 0, 1));
    const [high, low] = [y.getPixelForValue(now.high[0]), y.getPixelForValue(now.low[0])];
    ctx.fillRect(x.getPixelForValue(0) - bar / 2, high, bar, low - high);
    ctx.beginPath();
    ctx.rect(left, top, x.getPixelForValue(now.reach) - left, height);
    ctx.clip();
    ctx.beginPath();
    for (const i of months) ctx.lineTo(x.getPixelForValue(i), y.getPixelForValue(now.high[i]));
    for (const i of months.reverse()) ctx.lineTo(x.getPixelForValue(i), y.getPixelForValue(now.low[i]));
    ctx.fill();
    ctx.restore();
  },
  beforeDatasetDraw(chart, { index }) {
    if (index !== LINE) return;
    const { ctx, chartArea: { left, top, height }, scales: { x } } = chart;
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top - 10, x.getPixelForValue(chart.now?.reach ?? 0) - left, height + 20);
    ctx.clip();
  },
  afterDatasetDraw(chart, { index }) {
    if (index === LINE) chart.ctx.restore();
  },
};

const TOOLTIP = { backgroundColor: COLOURS.page, titleColor: COLOURS.ink, bodyColor: COLOURS.ink, borderColor: COLOURS.border,
  borderWidth: 1, padding: 10, displayColors: false, titleFont: { weight: 600 }, bodySpacing: 4 };
const between = (x, low, high) => Math.min(high, Math.max(low, x));
const POINTS = { red: { style: "rectRot", radius: 7, colour: COLOURS.red }, green: { style: "triangle", radius: 6, colour: COLOURS.green },
  grey: { style: "circle", radius: 4, colour: COLOURS.grey }, normal: { style: "circle", radius: 4, colour: COLOURS.line } };

const CUT_OFF = "The interval is cut off at 400%; the table has the full figures.";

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
  const titleOf = (name, period) => `${capital(name)} trend, ${segment}: A/E ${period === "ytd" ? "year to date" : "of each month"}`;
  const title = titleOf(study, basis);
  write($("trend-title"), title);
  hold("trend-title", ["ytd", "month"].map((period) => [titleOf("mortality", period)]));          // the longer titles

  // The first months of a small segment can have very wide intervals; they are cut off at 400%
  const highest = Math.max(1.25, ...points.map((p) => p.ci_high ?? 0));
  const lowest = Math.min(0.75, ...points.map((p) => p.ci_low ?? 1));
  const step = highest - lowest > 1.25 ? 0.5 : 0.25;          // both steps have a tick at 100%
  const top = Math.min(4, Math.ceil(highest / step) * step);
  const bottom = Math.floor(lowest / step) * step;
  write($("trend-note"), [
    basis === "ytd" ? "Each point covers January up to that month." : "Each point covers one month.",
    locked ? "Monthly mortality is shown for the whole portfolio only." : "",
    highest > top ? CUT_OFF : ""].filter(Boolean).join(" "));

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
  const chart = draw("trend", () => ({
    type: "line",
    data: { labels, datasets: [                    // a lower "order" is drawn on top
      { order: 2, data: labels.map(() => 1), borderColor: COLOURS.reference, borderWidth: 1.5, borderDash: [5, 4], pointRadius: 0, pointHoverRadius: 0 },
      { order: 0, showLine: false, pointBorderColor: COLOURS.page, pointBorderWidth: 1.5 },
      { order: 1, borderColor: COLOURS.line, borderWidth: 2, pointRadius: 0, pointHoverRadius: 0 },
    ] },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { offset: true, grid: { display: false }, border: { color: COLOURS.axis }, ticks: { color: COLOURS.muted, maxRotation: 0 } },
        y: { border: { display: false }, grid: { color: COLOURS.grid },
          ticks: { color: COLOURS.muted, includeBounds: false, callback: (value) => `${Math.round(value * 100)}%` } },
      },
      plugins: { legend: { display: false }, tooltip: { ...TOOLTIP, animation: { duration: 120, easing: "easeOutQuart" }, filter: (item) => item.datasetIndex === MARKS,
        callbacks: {
          title: (items) => (items.length ? monthName(items[0].chart.points[items[0].dataIndex].month) : ""),
          label: (item) => {
            const p = item.chart.points[item.dataIndex];
            return [`A/E ${percent(p.ae)} (${p.flag})`, `95% interval ${percent(p.ci_low)} to ${percent(p.ci_high)}`,
              `Actual ${whole(p.actual)}, expected ${decimal(p.expected)}`];
          },
        } } },
    },
    plugins: [reveal, crosshair],
  }));
  if (!chart) return;
  chart.points = points;
  chart.options.scales.y.ticks.stepSize = step;
  glide("trend", { bottom, top, low: at("ci_low"), high: at("ci_high"), ae: at("ae"), flags: at("flag"), reach: labels.findLastIndex((_, i) => at("ae")[i] !== null) },
    paintTrend, { reach: 0 });
}

/** Draw the trend at one moment between two choices. */
function paintTrend(chart, now, from, share) {
  const [, marks, line] = chart.data.datasets;
  marks.data = line.data = now.ae;
  const styles = now.flags.map((flag) => POINTS[flag ?? "normal"]);
  // A marker appears when the line reaches it. One that gets another flag shrinks, and grows again in its new shape
  const sizes = styles.map((style, i) => style.radius * between(1 + (now.reach - i) / 0.4, 0, 1) *
    (from.flags[i] && now.next.flags[i] && from.flags[i] !== now.next.flags[i] ? Math.abs(1 - 2 * share) : 1));
  Object.assign(marks, { pointStyle: styles.map((s) => s.style), pointBackgroundColor: styles.map((s) => s.colour), pointRadius: sizes, pointHoverRadius: sizes.map((r) => r && r + 2) });
  chart.now = now;
  Object.assign(chart.options.scales.y, { min: now.bottom, max: now.top });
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
      ctx.globalAlpha = chart.data.datasets[0].shares[i];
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
  const title = (name) => `Net premium reserve in Rp billion, ${name}`;
  write($("reserve-chart-title"), title(period));
  hold("reserve-chart-title", site.months.map((month) => [title(yearToDate(month))]));            // the longer titles
  $("waterfall").setAttribute("aria-label", `Reserve movement in Rp billion, ${period}: ` +
    MOVEMENTS.map(([key, name]) => `${name} ${(isTotal(key) ? billion : spoken)(values[key])}`).join(", ") + ".");
  const axis = horizontal ? "y" : "x";
  const chart = draw("waterfall", () => {
    const valueAxis = { border: { display: false }, grid: { color: COLOURS.grid },
      ticks: { color: COLOURS.muted, maxTicksLimit: horizontal ? 4 : 7, includeBounds: false, callback: (v) => whole(v / 1e9) } };
    const nameAxis = { grid: { display: false }, border: { color: COLOURS.axis }, ticks: { color: COLOURS.ink, autoSkip: false } };
    return {
      type: "bar",
      data: { labels: MOVEMENTS.map(([, name]) => name), datasets: [{
        borderSkipped: false, borderRadius: 3, barPercentage: 0.72, categoryPercentage: 0.9, minBarLength: 2,
      }] },
      options: {
        indexAxis: axis,
        layout: { padding: { right: 0 } },
        scales: horizontal ? { x: valueAxis, y: nameAxis } : { x: nameAxis, y: valueAxis },
        events: [],                                  // every bar already shows its value, so there is no tooltip
        plugins: { legend: { display: false } },
      },
      plugins: [valueLabels],
    };
  }, axis);
  if (chart) glide("waterfall", { floor, ceiling, room: horizontal ? labelSpace(labels) : 0, bars: bars.map(([from, to]) => [from ?? floor, to]),
    values: MOVEMENTS.map(([key]) => values[key]), built: bars.length }, paintReserves, { built: 0 });
  put($("reserve-check"), reserveCheck());
}

/** Draw the movements at one moment between two choices. The value beside a bar is the value of the bar at that moment. */
function paintReserves(chart, now) {
  const shares = now.bars.map((_, i) => between(now.built - i, 0, 1));                  // at first the bars are built one after the other
  Object.assign(chart.data.datasets[0], { shares,
    data: now.bars.map(([from, to], i) => (shares[i] ? [from, from + (to - from) * shares[i]] : null)),
    labels: MOVEMENTS.map(([key], i) => (isTotal(key) ? billion : signed)(now.values[i])),
    backgroundColor: MOVEMENTS.map(([key], i) => (isTotal(key) ? COLOURS.total : now.values[i] < 0 ? COLOURS.down : COLOURS.up)) });
  Object.assign(chart.options.scales[chart.options.indexAxis === "y" ? "x" : "y"], { min: now.floor, max: now.ceiling });
  chart.options.layout.padding.right = now.room;
}

const reserveCheck = () => (data.reserve_check === 0
  ? [flagLabel("PASS"), ` Opening plus all movements minus closing: ${rupiah(0)}, in every month up to ${monthName(state.month)}.`]
  : [flagLabel("FAIL"), ` The reserve movement does not reconcile. The differences for ${yearToDate(state.month)} add up to ` +
    `${rupiah(whole(data.reserve_check))}. Do not use the reserve figures until this is resolved.`]);

// ---------- charts ----------

/** The chart in a canvas. It is made once, and again only if its shape changes, so that it can move from one choice to the next. */
function draw(id, config, shape = "") {
  const missing = !window.Chart;                    // the library comes from a CDN
  $(id).parentElement.hidden = missing;
  $(`${id}-missing`).hidden = !missing;
  if (missing) return null;
  if (charts[id]?.shape === shape) return charts[id];
  charts[id]?.destroy();
  const { options, ...rest } = config();
  // Only the marker and the tooltip under the pointer are animated by the library; glide() does the rest
  charts[id] = new Chart($(id), { ...rest, options: { responsive: true, maintainAspectRatio: false,
    animation: REDUCED.matches ? false : { duration: 0 }, transitions: { active: { animation: { duration: 120 } } }, ...options } });
  charts[id].shape = shape;
  return charts[id];
}

/** A value part of the way from a to b. What has no value on one side keeps the value of the other side until the end. */
function mix(a, b, share) {
  if (a === null || b === null) return a ?? b;
  if (typeof b === "number") return a + (b - a) * share;
  if (Array.isArray(b)) return b.map((x, i) => mix(a[i], x, share));
  if (typeof b === "object") return Object.fromEntries(Object.entries(b).map(([name, x]) => [name, mix(a[name], x, share)]));
  return share < 0.5 ? a : b;
}

const views = {};                 // for each chart: what it shows now, what it goes to, and whether it has been in view

/** Move a chart to new figures. If it is still moving, it goes on from where it is. Until it is first seen it waits at its beginning. */
function glide(id, next, paint, beginning) {
  const view = views[id] ??= { now: { ...next, ...beginning }, seen: false };
  Object.assign(view, { next, paint });
  if (still()) view.seen = true;
  if (view.seen) run(id, 500);
  else show(id, { ...next, ...beginning }, next, 0);
}

function show(id, now, from, share) {
  const view = views[id];
  view.now = now;
  view.paint(charts[id], { ...now, next: view.next }, from, share);
  charts[id].update("none");
}

function run(id, duration, power = 4) {
  const view = views[id];
  const from = view.now;
  const start = performance.now();
  cancelAnimationFrame(view.frame);
  const frame = (time) => {
    const passed = still() ? 1 : between((time - start) / duration, 0, 1);
    const share = 1 - (1 - passed) ** power;
    show(id, passed === 1 ? view.next : mix(from, view.next, share), from, share);
    if (passed < 1) view.frame = requestAnimationFrame(frame);
  };
  if (still()) frame(start); else view.frame = requestAnimationFrame(frame);
}

/** A chart draws itself the first time it comes into view. */
const watcher = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    const view = views[target.id];
    if (!isIntersecting || !view || view.seen) continue;
    view.seen = true;
    run(target.id, 1200, 2);
  }
}, { threshold: 0.4 });

/** A printout or a screenshot of the whole page needs the finished charts. */
function finish() {
  for (const [id, view] of Object.entries(views)) {
    cancelAnimationFrame(view.frame);
    view.seen = true;
    show(id, view.next, view.next, 1);
  }
}

// ---------- data quality, data, methodology ----------

function checkTable() {
  return [
    el("thead", {}, el("tr", {}, ...["Code", "Check", "Rows", "Status", "Result", "Example policies"].map((name) =>
      el("th", { scope: "col", class: name === "Rows" ? "count" : null }, name)))),
    el("tbody", {}, ...data.checks.map((check) => el("tr", {},
      el("th", { scope: "row" }, check.code), el("td", {}, check.check),
      el("td", { class: "count", "data-unit": unit(check.rows_affected, "row affected", "rows affected"), "data-live": "swap" }, whole(check.rows_affected)), el("td", {}, flagLabel(check.status)),
      el("td", { class: "what", "data-live": "swap" }, unbroken(check.detail)), el("td", { class: "ids", "data-live": "swap" }, check.example_policy_ids.slice(0, 3).join(", ")))))];
}

function renderDownloads() {
  const report = `Monthly_Monitoring_${state.month}.xlsx`;
  const button = (file, title, main) => el("a", { class: main ? "download main" : "download", href: `downloads/${file}`, download: file }, el("span", { "data-live": "swap" }, title),
    el("small", { "data-live": "swap" }, `${file}, ${fileSize(site.downloads[file])}`));
  put($("downloads"), [button(report, `Excel report, ${monthName(state.month)}`, true),
    button("data_example.csv", "Example data, full year")]);
}

function renderFixed(preview) {
  const repeats = preview.rows_total - preview.policies;
  $("data-size").textContent = `${counted(preview.policies, "policy", "policies")}, one row per policy with its event. ` +
    "The file is the raw input, so it still contains the inserted errors, " +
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

async function loadMonth(month) {
  files[month] ??= await getJson(month);
  return files[month];
}

function renderMonth() {
  renderTitle();
  write(document.querySelector(".period-name"), yearToDate(state.month));
  renderSteps();
  renderSummary();
  put($("run-log"), runLog());
  renderMatrix();
  renderTrend();
  renderReserves();
  put($("checks"), checkTable());
  keepTable($("checks"));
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
    const loaded = await loadMonth(month);
    if (state.month !== month) return;             // another month was chosen in the meantime
    heading = data && data.month > month ? -1 : 1;
    data = loaded;
    pin(inView(), renderMonth, 400);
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
        heading = 1;
        renders.forEach((render) => render());
        announce($(title).textContent);
      });
    }
  }
  for (const name of ["product", "channel"]) {
    $(name).addEventListener("change", (event) => {
      state[name] = event.target.value;
      heading = 1;
      renderTrend();
      announce($("trend-title").textContent);
    });
  }
  const flow = $("flow");
  const steps = [...flow.querySelectorAll("button")];
  steps.forEach((button, i) => {
    button.style.setProperty("--column", i + 1);
    button.addEventListener("click", () => {
      const open = button.getAttribute("aria-expanded") === "true";
      const change = () => {
        for (const other of steps) other.setAttribute("aria-expanded", String(other === button && !open));
        if (open) { flow.removeAttribute("data-open"); return; }
        flow.style.setProperty("--step", i);
        void flow.offsetWidth;                         // from closed, the marker appears at the new step; it does not travel there
        flow.setAttribute("data-open", "");
      };
      // On a narrow screen a panel above this button may close; the button stays under the finger
      if (NARROW.matches) pin(button, change, 400); else change();
    });
  });
  // The tooltip covers part of the chart; Escape removes it without moving the pointer
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !charts.trend) return;
    charts.trend.tooltip.setActiveElements([], { x: 0, y: 0 });
    charts.trend.setActiveElements([]);
    charts.trend.update();
  });
  NARROW.addEventListener("change", () => data && renderReserves());
  addEventListener("beforeprint", finish);
  for (const id of ["trend", "waterfall"]) watcher.observe($(id));
}

async function start() {
  try {
    let preview;
    [site, log, preview] = await Promise.all([getJson("index"), getJson("run_log"), getJson("preview")]);
    $("month").replaceChildren(...site.months.map((month) => el("option", { value: month }, monthName(month))));
    renderFixed(preview);
    connectControls();
    const asked = new URLSearchParams(location.search).get("month");
    const first = site.months.includes(asked) ? asked : site.months.at(-1);
    await loadMonth(first).catch(() => {});                    // showMonth below tells the reader if it failed
    // Then the other months: a change of month is immediate, and every block knows how tall it can become.
    // On a slow connection the first month does not wait for them.
    const all = Promise.allSettled(site.months.filter((month) => month !== first).map(loadMonth));
    await Promise.race([all, new Promise((resolve) => setTimeout(resolve, 500))]);
    hold("trend-note", [["Each point covers one month. Monthly mortality is shown for the whole portfolio only."],
      [`Each point covers January up to that month. ${CUT_OFF}`]]);
    holdMonths();
    if (site.months.some((month) => !files[month])) all.then(holdMonths);
    await showMonth(first);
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
