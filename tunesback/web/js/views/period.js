// What a recap is made of: its sources and its period. The same form is on the Library page and
// behind the calendar button in the top bar.
//
// Every source has a line on one timeline, with the period laid over all of them, so what a source
// doesn't have shows before the recap is made. Sources that log every listen (Last.fm, Plex, a Rockbox
// player's logs…) have any period they were there for. A library (iTunes, foobar2000) only has play
// counts from the days it was read, so it's recapped between two of its readings: the ones closest to
// the period's ends or, when it's the only source, any two you pick.

import { call } from "../api.js";
import { render as renderApp, runAnalysis, saveSettings, state } from "../app.js";
import { brandIcon } from "../brands.js";
import { dateRange, h, icon, list, number, plural, segmented, shortDate } from "../util.js";
import { NAMES, addSpotifyDownload } from "./services.js";
import { importExports, sourceLabel } from "./setup.js";

const DAY = 864e5;
const PRESETS = [["this_year", "This year"], ["last_year", "Last year"], ["last_12", "Last 12 months"], ["all", "All time"]];

// ---------- what's chosen ----------

const recap = () => state.settings.recap || {};
const isChosen = (source) => !(recap().without || []).includes(source.id);
const chosenSources = () => state.sources.filter(isChosen);

/** What a source is called here: just the app, unless there are more of it. */
const nameOf = (source) => (source.mode === "account" && state.sources.filter((s) => s.kind === source.kind).length === 1
  ? NAMES[source.kind] : sourceLabel(source));

/** Whether libraries send their plays to the scrobblers. (Beta 3 asked it another way, and saved `combine`.) */
const scrobbles = () => recap().scrobbles ?? recap().combine !== "separate";

const setRecap = (changes) => saveSettings({ recap: { ...recap(), ...changes } });

/** A library on its own is recapped between two readings you pick, unless you'd rather have dates. */
function usesReadings() {
  const [source, ...others] = chosenSources();
  return !!source?.counter && !others.length && (recap().by !== "dates" || recap().preset === "custom");
}

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The dates that are chosen: {start, end} as YYYY-MM-DD, null for all time. */
function chosenDates(preset = recap().preset) {
  const today = new Date();
  const year = today.getFullYear();
  switch (preset) {
    case "last_year": return { start: `${year - 1}-01-01`, end: `${year - 1}-12-31` };
    case "last_12": return { start: iso(new Date(year - 1, today.getMonth(), today.getDate() + 1)), end: iso(today) };
    case "all": return { start: null, end: null };
    case "custom": return { start: recap().start || `${year}-01-01`, end: recap().end || iso(today) };
    default: return { start: `${year}-01-01`, end: `${year}-12-31` };
  }
}

/** The library's readings, and the two that are chosen (start null: from the very beginning). Until you
 *  pick others: the newest one, and the one closest to a year before it. */
function chosenReadings() {
  const [source] = chosenSources();
  const readings = state.readings.filter((r) => r.source_id === source?.id);
  const end = readings.find((r) => r.id === state.endId) ?? readings.at(-1);
  const earlier = readings.filter((r) => r.date < end?.date);
  if (state.startId === null || !earlier.length) return { readings, earlier, start: null, end };
  const target = new Date(end.date);
  target.setUTCFullYear(target.getUTCFullYear() - 1);
  const distance = (r) => Math.abs(new Date(r.date) - target);
  const start = earlier.find((r) => r.id === state.startId) ?? earlier.reduce((a, b) => (distance(b) < distance(a) ? b : a));
  return { readings, earlier, start, end };
}

/** This year once it has a couple of months in it, else last year; all time if the listens are older still. */
function defaultPreset() {
  const today = new Date();
  const early = today.getMonth() < 2;
  const lastPlays = state.sources.filter((s) => !s.counter && s.last_play).map((s) => s.last_play * 1000);
  if (!lastPlays.length) return early ? "last_year" : "this_year";
  const newest = new Date(Math.max(...lastPlays)).getFullYear();
  if (newest === today.getFullYear() && !early) return "this_year";
  return newest >= today.getFullYear() - 1 ? "last_year" : "all";
}

/** After the sources were loaded: drop what's gone from the choice, and look again at what they have. */
export async function sourcesChanged() {
  const { source, ...r } = recap();
  const ids = state.sources.map((s) => s.id);
  // Up to Beta 3 it was one source, or all of them.
  let without = ids.includes(source) ? ids.filter((id) => id !== source) : (r.without || []).filter((id) => ids.includes(id));
  if (without.length === ids.length) without = [];
  const next = { ...r, without, preset: r.preset || defaultPreset() };
  if (JSON.stringify(next) !== JSON.stringify(recap())) saveSettings({ recap: next });
  covered.key = null;
  await loadCoverage();
}

// ---------- what the sources have of it ----------

const covered = { key: null, sources: {}, error: null }; // for the dates in `key`, by source id

async function loadCoverage() {
  if (!state.sources.length || usesReadings()) return;
  const period = chosenDates();
  const key = JSON.stringify(period);
  if (covered.key === key) return;
  const result = await call("coverage", { period });
  if (key !== JSON.stringify(chosenDates())) return; // chosen again meanwhile
  Object.assign(covered, { key, sources: result.sources || {}, error: result.error || null });
}

const coverageOf = (source) => (usesReadings() ? undefined : covered.sources[source.id]);
const hasNone = (source) => coverageOf(source)?.state === "none";
const hasGap = (source) => ["none", "part", "wide"].includes(coverageOf(source)?.state);

export function canGenerate() {
  const sources = chosenSources();
  if (!sources.length) return false;
  if (usesReadings()) return !!chosenReadings().end;
  return !covered.error && !sources.every(hasNone);
}

/** What analyze() needs for the current choice. */
export function analysisRequest() {
  const combine = scrobbles() ? "same" : "separate"; // for the listening age, also with one source
  if (usesReadings()) {
    const { start, end } = chosenReadings();
    return { start: start?.id ?? null, end: end?.id, combine };
  }
  return { sources: chosenSources().map((s) => s.id), period: chosenDates(), combine };
}

const midnight = (date) => Date.parse(`${date.slice(0, 10)}T00:00:00Z`);
const tomorrow = () => midnight(iso(new Date())) + DAY;
const dayOf = (seconds) => midnight(iso(new Date(seconds * 1000)));
const asDate = (ms) => new Date(ms).toISOString().slice(0, 10);
const range = ({ start, end }) => dateRange(asDate(start), asDate(end));

/** The period on the timeline: {start, end} in ms, start null for all time. */
function chosenSpan() {
  if (usesReadings()) {
    const { start, end } = chosenReadings();
    return { start: start && midnight(start.date), end: end ? midnight(end.date) : tomorrow() };
  }
  const { start, end } = chosenDates();
  return { start: start && midnight(start), end: Math.min(end ? midnight(end) + DAY : Infinity, tomorrow()) };
}

/** Everything a source has, on the timeline: {start, end}, or null. */
function wholeSpan(source) {
  const readings = state.readings.filter((r) => r.source_id === source.id).map((r) => midnight(r.date));
  if (source.counter) return readings.length ? { start: readings[0], end: readings.at(-1) } : null;
  if (!source.first_play) return null;
  const upToDate = source.mode === "account" || source.mode === "database";
  return { start: Math.min(dayOf(source.first_play), ...readings), end: upToDate ? tomorrow() : dayOf(source.last_play) + DAY };
}

/** The part of the period a source has: {start, end} in ms, or null. A library's are its two readings,
 *  which can lie outside the period. */
function usedSpan(source, period) {
  const has = coverageOf(source);
  if (usesReadings()) return period;
  if (!has || has.state === "none") return null;
  const start = has.start ? midnight(has.start) : null;
  const end = midnight(has.end);
  if (source.counter) return { start, end };
  return { start: Math.max(start, period.start ?? start), end: Math.min(end, period.end - DAY) };
}

// ---------- the form ----------

/** `label`: what the button says. `compact`: for the top bar's panel. `start`: called when it's pressed. */
export function recapForm({ label, compact = false, start = runAnalysis }) {
  const choice = h("div.recap-dates");
  const lines = h("div");
  let shown = { sources: null, update: null }; // the timeline, and the sources it's of
  const verdict = h("div.recap-verdict");
  const go = h("button.btn.btn-primary.btn-large.btn-block", { type: "button", onclick: start }, label);
  const form = h(`div.recap-form${compact ? ".compact" : ""}`, h("div.recap-body", choice, lines, verdict), go);

  let presets = null;
  let presetsFor = null;

  /** Redraw what depends on the choice. While dates are being typed, their fields are left alone. */
  function draw({ typing = false } = {}) {
    const focused = form.contains(document.activeElement) ? document.activeElement.id : null;
    const [only, ...others] = chosenSources();
    const last = only?.counter && !others.length ? ["custom", "Two readings"] : ["custom", "Custom"];
    const preset = usesReadings() ? "custom" : recap().preset;
    if (presetsFor !== last[1]) {
      presets = segmented([...PRESETS, last], preset, choosePreset, "Period");
      presetsFor = last[1];
    } else {
      presets.setValue(preset);
    }
    if (!typing) choice.replaceChildren(presets, usesReadings() ? readingFields(change) : dateFields(change));
    if (shown.sources !== state.sources) {
      const { element, update } = timeline(compact, include);
      shown = { sources: state.sources, update };
      lines.replaceChildren(element);
    }
    shown.update();
    verdict.replaceChildren(...[missing(change), addingUp(change)].filter(Boolean));
    go.disabled = !canGenerate();
    if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
  }

  async function change(changes, options) {
    if (changes) setRecap(changes);
    await loadCoverage();
    draw(options);
  }

  function include(source, on) {
    const without = (recap().without || []).filter((id) => id !== source.id);
    // Unticking the others mustn't turn the dates into readings.
    change({ without: on ? without : [...without, source.id], ...(usesReadings() ? {} : { by: "dates" }) });
  }

  function choosePreset(preset) {
    const [only, ...others] = chosenSources();
    if (preset === "custom" && only?.counter && !others.length) return change({ by: "readings" });
    const dates = preset === "custom" ? chosenDates() : {}; // start from the dates there are
    change({ preset, by: "dates", ...(dates.start ? dates : {}) });
  }

  draw();
  return form;
}

function dateFields(change) {
  const { start, end } = chosenDates();
  if (recap().preset !== "custom") {
    return h("p.recap-when", start ? dateRange(start, end) : "Everything your sources have");
  }
  const field = (title, key, value) => h("div.field",
    h("label", { for: `date-${key}` }, title),
    h("input.input", { id: `date-${key}`, type: "date", value, max: iso(new Date()),
      onchange: (e) => change({ [key]: e.target.value }, { typing: true }) }));
  return h("div.recap-fields", field("From", "start", start), field("To", "end", end));
}

/** A library on its own: from one of its readings (or the beginning) to another. */
function readingFields(change) {
  const { readings, earlier, start, end } = chosenReadings();
  const select = (title, key, options, chosen) => h("div.field",
    h("label", { for: `select-${key}` }, title),
    h("select.select", { id: `select-${key}`, onchange: (e) => { state[`${key}Id`] = e.target.value ? Number(e.target.value) : null; change(); } },
      options.map((r) => h("option", { value: r?.id ?? "", selected: r?.id === chosen?.id },
        r ? `${shortDate(r.date)} · ${number(r.total_plays)} plays` : "The beginning"))));
  return h("div.recap-fields",
    select("From", "start", [null, ...earlier], start),
    select("To", "end", readings, end));
}

/** How the sources' plays are put together. A library doesn't say when its plays were, so whether a
 *  scrobbler has them too is the one thing to ask. */
function addingUp(change) {
  const used = chosenSources().filter((s) => !hasNone(s));
  const names = (sources) => [...new Set(sources.map((s) => NAMES[s.kind] ?? s.name))];
  if (names(used).length < 2) return null;
  const [libraries, scrobblers] = [names(used.filter((s) => s.counter)), names(used.filter((s) => s.scrobbler))];
  if (!libraries.length || !scrobblers.length) {
    return h("p.hint.adding-up", `Plays from ${list(names(used))} add up.`,
      used.some((s) => !s.counter) && " A play that's in more than one of them counts once.");
  }
  const one = libraries.length === 1;
  return h("div.combine.adding-up",
    h("div",
      h("b", `${one ? "Does" : "Do"} ${list(libraries)} send ${one ? "its" : "their"} plays to ${list(scrobblers, "disjunction")}?`),
      h("p", scrobbles() ? "Then a play that's in both counts once." : "Then their plays add up.")),
    segmented([["yes", "Yes"], ["no", "No"]], scrobbles() ? "yes" : "no",
      (answer) => change({ scrobbles: answer === "yes" }), "Scrobbles"));
}

// ---------- the timeline ----------

function timeline(compact, include) {
  const band = h("div.tl-band");
  const axis = h("div.tl-axis", { "aria-hidden": "true" });
  const rows = state.sources.map((source) => row(source, compact, include));
  const element = h("div.timeline", rows.map((r) => r.element),
    h("div.tl-over", { "aria-hidden": "true" }, band), axis);

  function update() {
    const period = chosenSpan();
    const spans = state.sources.map(wholeSpan).filter(Boolean);
    const today = tomorrow();
    const first = Math.min(today - 30 * DAY, ...spans.map((s) => s.start));
    // A period from before any of it still shows, but not so far back that the rest shrinks to nothing.
    const from = Math.min(first, Math.max(period.start ?? first, first - (today - first)));
    const at = (ms) => Math.min(Math.max((ms - from) / (today - from), 0), 1) * 100;
    place(band, at, { start: period.start ?? from, end: period.end });
    axis.replaceChildren(...ticks(from, today, compact ? 5 : 8).map(([ms, text]) =>
      h("span", { style: { left: `${at(ms)}%` } }, text)));
    const chosen = chosenSources();
    for (const r of rows) r.update({ period, from, at, only: chosen.length === 1 && chosen[0] === r.source });
  }
  return { element, update };
}

const place = (el, at, span) => {
  const left = span ? at(span.start) : 0;
  el.hidden = !span || at(span.end) <= left;
  Object.assign(el.style, { left: `${left}%`, width: `${span ? at(span.end) - left : 0}%` });
};

function row(source, compact, include) {
  const box = state.sources.length > 1
    && h("input", { type: "checkbox", id: `source-${source.id}`, onchange: (e) => include(source, e.target.checked) });
  const status = h("small");
  const [has, uses, before, after, early, late] = ["has", "uses", "gap", "gap", "extra", "extra"].map((kind) => h(`span.tl-${kind}`));
  const dots = source.counter ? state.readings.filter((r) => r.source_id === source.id).map((r) => [midnight(r.date), h("span.tl-reading")]) : [];
  const track = h("span.tl-track", { "aria-hidden": "true" }, has, uses, before, after, early, late, dots.map(([, dot]) => dot));
  const element = h("label.source-row", box, brandIcon(source.kind, compact ? 26 : 34),
    h("span.source-text", h("b", { title: source.server ?? source.path }, nameOf(source)), status), track);

  function update({ period, from, at, only }) {
    const on = isChosen(source);
    const used = on ? usedSpan(source, period) : null;
    element.classList.toggle("out", !on);
    element.classList.toggle("gap", on && hasGap(source));
    if (box) {
      box.checked = on;
      box.disabled = only;
      element.title = only ? "A recap needs at least one source" : "";
    }
    status.textContent = on ? statusText(source, period, compact) : "Not in this recap";
    place(has, at, wholeSpan(source));
    const start = period.start ?? from;
    place(uses, at, used && { start: used.start ?? from, end: used.end });
    const flagged = on && hasGap(source);
    const missing = flagged && period.start !== null;
    place(before, at, missing && { start, end: used ? used.start ?? start : period.end });
    place(after, at, flagged && used && { start: Math.max(used.end, start), end: period.end });
    // Counted, but from outside the period.
    place(early, at, flagged && used && { start: used.start ?? from, end: start });
    place(late, at, flagged && used && { start: period.end, end: used.end });
    for (const [ms, dot] of dots) dot.style.left = `${at(ms)}%`;
    const span = wholeSpan(source); // readings too close together to tell apart as dots are thin lines
    track.classList.toggle("dense", dots.length > 1 && (at(span.end) - at(span.start)) / (dots.length - 1) < (compact ? 5 : 2.2));
  }
  return { source, element, update };
}

/** What a source has, in a few words; what it lacks when it doesn't have the whole period. */
function statusText(source, period, compact) {
  const used = usedSpan(source, period);
  const how = coverageOf(source)?.state;
  if (how === "none") return wholeSpan(source) ? "Nothing from this period" : "Nothing yet";
  const dates = (word) => (compact ? "" : `${word} `) + range(used); // the panel only has room for the dates
  if (how === "part") return used.start === null || period.start === null ? `Only up to ${shortDate(asDate(used.end))}` : dates("Only");
  if (!source.counter) {
    const listens = `${number(source.play_count || 0)} listens`;
    return compact ? listens : `${listens} since ${shortDate(asDate(dayOf(source.first_play)))}`;
  }
  if (!used) return plural(source.reading_count, "reading");
  if (used.start === null) return `Up to ${shortDate(asDate(used.end))}`;
  return how === "wide" ? dates("Counts") : range(used);
}

/** Labels for the timeline: years, or months when it's short. */
function ticks(from, to, most) {
  const first = new Date(from);
  const months = (to - from) / DAY / 30.44;
  const step = [1, 2, 3, 6, 12, 24, 36, 60, 120].find((s) => months / s <= most) ?? 240;
  const name = (d) => (step < 12 && d.getUTCMonth()
    ? d.toLocaleDateString(undefined, { month: "short", timeZone: "UTC" }) : String(d.getUTCFullYear()));
  const list = [];
  const start = step >= 12 ? 0 : Math.floor(first.getUTCMonth() / step) * step;
  for (let i = 0; i < 100; i += 1) {
    const d = new Date(Date.UTC(first.getUTCFullYear(), start + i * step, 1));
    if (d >= to) break;
    if (d >= from) list.push([d.getTime(), name(d)]);
  }
  return list.filter(([ms]) => (to - ms) / (to - from) > 0.05); // no room for a label at the very end
}

// ---------- what's missing ----------

/** The chosen sources that don't have the whole period: what's missing, and what to do about it. */
function missing(change) {
  if (usesReadings()) return null;
  if (covered.error) return h("div.recap-alert", { role: "status" }, icon("info"), h("div", h("p", covered.error)));
  const sources = chosenSources();
  const gaps = sources.filter(hasGap);
  if (!gaps.length) return null;
  const period = chosenSpan();
  const left = !sources.every(hasNone);
  const whole = sources.filter((s) => !hasGap(s));
  const fit = commonDates(sources, period);
  const exports = gaps.some((s) => s.counter && ["itunes", "foobar2000"].includes(s.kind)) && state.info.desktop;
  const download = gaps.some((s) => s.kind === "spotify") && state.info.desktop;
  const after = async (done) => { await done; renderApp(); change(); };
  return h("div.recap-alert", { role: "status" }, icon("info"),
    h("div",
      gaps.map((s) => h("p", h("b", nameOf(s)), ` ${missingText(s, period)}${left && hasNone(s) ? " This recap leaves it out." : ""}`)),
      whole.length > 0 && gaps.some((s) => coverageOf(s).state === "part") && h("p", `The rest comes from ${list(whole.map(nameOf))}.`),
      (fit || exports || download) && h("div.recap-fixes",
        fit && h("button.btn.btn-small", { type: "button", onclick: () => useDates(fit, change) }, `Use ${range(fit)}`),
        exports && h("button.btn.btn-small", { type: "button", onclick: () => after(importExports()) }, "Import older exports…"),
        download && h("button.btn.btn-small", { type: "button", onclick: () => after(addSpotifyDownload()) }, "Add newer download…"))));
}


/** Choose the dates that were suggested. For a library on its own they're two of its readings. */
function useDates({ start, end }, change) {
  const reading = (ms) => chosenReadings().readings.find((r) => midnight(r.date) === ms)?.id;
  Object.assign(state, { startId: reading(start), endId: reading(end) });
  change({ preset: "custom", by: "dates", start: asDate(start), end: asDate(end) });
}

function missingText(source, period) {
  const has = wholeSpan(source);
  const used = usedSpan(source, period);
  if (!has) return source.counter ? "hasn't been read yet." : "has no listens yet.";
  if (used) {
    if (coverageOf(source).state === "wide") return `counts what you played ${range(used)}, which is more than this period.`;
    if (period.start === null) return `only goes up to ${shortDate(asDate(used.end))}.`;
    if (used.start < period.start || used.end > period.end) return `counts what you played ${range(used)}, not exactly this period.`;
    return `only has ${range(used)} of this period.`;
  }
  if (!source.counter) return `has nothing from this period. Its listens are from ${range({ ...has, end: has.end - DAY })}.`;
  if (has.start === has.end) {
    return `has a single reading, from ${shortDate(asDate(has.start))}. It takes two to tell what you played in between.`;
  }
  if (has.start < period.end && has.end > period.start) return "wasn't read often enough around then to tell what you played in this period.";
  return `has nothing from this period. Its readings are from ${range(has)}.`;
}

/** The dates that every chosen source with a part of the period has: {start, end}, or null. */
function commonDates(sources, period) {
  if (period.start === null) return null;
  const parts = sources.filter((s) => ["part", "wide"].includes(coverageOf(s)?.state)).map((s) => usedSpan(s, period));
  const spans = parts.length || !sources.every(hasNone) ? parts
    : sources.filter((s) => wholeSpan(s)).map((s) => ({ ...wholeSpan(s), end: wholeSpan(s).end - (s.counter ? 0 : DAY) }));
  if (!spans.length) return null;
  const start = Math.max(...spans.map((s) => s.start));
  const end = Math.min(...spans.map((s) => s.end));
  return end > start ? { start, end } : null;
}

// ---------- the calendar button ----------

/** What the calendar button says about the recap that's open. */
export function periodSummary(report) {
  const text = report.mode === "compare" ? `${shortDate(report.start_date)} → ${shortDate(report.end_date)}` : `All time up to ${shortDate(report.end_date)}`;
  const used = report.sources.filter((s) => s.coverage?.state !== "none");
  const gaps = report.sources.filter((s) => s.coverage && s.coverage.state !== "full");
  const shown = used.slice(0, used.length > 4 ? 3 : 4); // the button has to fit the smallest window
  const incomplete = gaps.length > 0 && `Not the whole period: ${list(gaps.map((s) => s.name))}`;
  return {
    title: incomplete || "Change the period or the sources",
    parts: [icon("calendar"), h("span.period-text", text),
      state.sources.length > 1 && h("span.period-sources", { title: list(used.map((s) => s.name)) },
        shown.map((s) => brandIcon(s.kind, 18)), used.length > shown.length && `+${used.length - shown.length}`),
      incomplete && h("span.period-gap", { role: "img", "aria-label": incomplete }),
      icon("chevron")].filter(Boolean),
  };
}
