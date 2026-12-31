// Listening age: the era your music comes from, worked out from everything you've ever played.
//
// The page is one picture from beginning to end: your plays by the year each song came out. The
// first time, pressing Calculate plays the working-out on it (reveal() below), while the steps
// underneath light up. From then on it opens with the result. What's on screen at any moment only
// depends on the time (scene()), and the result is simply the last moment, so the page you come
// back to is the one the animation ended on.

import { navigate, reducedMotion, saveSettingsNow, state } from "../app.js";
import { h, icon, list, number } from "../util.js";
import { editCard } from "./wrapped.js";

const WINDOW = 5;
const HALF = Math.floor(WINDOW / 2);
const FORMATIVE_AGE = 18;
const FEWEST_YEARS = 25; // on the chart, however few your music is from
const STUB = 0.25; // how much of the bars shows before the first time

export function render(root) {
  const age = state.report.listening_age;
  if (!age) {
    root.append(h("div.card.age-empty",
      h("span.invite-icon", icon("age")),
      h("h2", "No listening age yet"),
      h("p.muted", "It needs the release years of the songs you played. iTunes and Apple Music libraries usually have them; TunesBack fills them in for Last.fm, ListenBrainz and Spotify listens it can match to your library.")));
    return;
  }
  const stage = page(numbers(age));
  root.append(stage.element);
  stage.show(state.settings.age_calculated ? "done" : "intro");
}

/** Everything the page shows, worked out from the listening age. */
function numbers(age) {
  const plays = new Map(age.years.map((y) => [y.year, y.plays]));
  const today = age.reference_year;
  const last = Math.max(today, age.era_end);
  const first = Math.min(age.era_start, ...plays.keys(), last - FEWEST_YEARS + 1);
  const years = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const counts = years.map((y) => plays.get(y) || 0);
  const windows = years.slice(0, -WINDOW + 1).map((_, i) => counts.slice(i, i + WINDOW).reduce((a, b) => a + b, 0));
  // The busiest window so far, at each step of the search. (Years before your first don't take part.)
  const best = [];
  windows.forEach((sum, i) => best.push(first + i < Math.min(...plays.keys(), age.era_start) ? undefined
    : windows[best[i - 1]] >= sum ? best[i - 1] : i));
  const dated = counts.reduce((a, b) => a + b, 0);
  const era = age.era_start - first;
  const middle = age.era_start + HALF;
  return {
    age: age.age, label: age.era_label, plays: age.plays, sources: age.sources, eraStart: age.era_start, eraEnd: age.era_end,
    years, first, last, today, counts, windows, best, dated, era, middle, born: middle - FORMATIVE_AGE,
    share: Math.round((windows[era] / dated) * 100), peak: years[counts.indexOf(Math.max(...counts))],
    from: Math.min(...plays.keys()), releaseYears: plays.size,
  };
}

// ---------- the page ----------

function page(n) {
  const head = h("div.age-head");
  const chart = drawChart(n);
  const live = h("span.sr-only", { "aria-live": "polite" });
  const element = h("div.age-stage",
    h("div.card.age-hero", head, chart.element, live),
    method(n),
    choices());
  const text = { label: h("span.label"), value: h("div.age-value"), line: h("div.age-line") };
  const button = h("button.btn.btn-ghost.btn-small", { type: "button" });
  let playing = null; // the animation under way

  /** Everything as it is at one moment. */
  function draw(moment) {
    element.dataset.act = moment.act;
    if (moment.act === "intro") {
      head.replaceChildren(h("div",
        h("h2", "What era is your music from?"),
        h("p.muted", "Most people love the music of their late teens for life. TunesBack finds the five years of releases you play most, then works out how old you'd be if you were 18 back then."),
        h("button.btn.btn-primary.btn-large", { type: "button", "data-autofocus": true, onclick: start }, "Calculate", icon("arrow"))));
    } else if (!text.value.isConnected) {
      head.replaceChildren(h("div", text.label, text.value, text.line,
        h("p.age-from.muted", `Musically, you were born in ${n.born}. Worked out from all ${number(n.plays)} plays in ${list(n.sources)}.`)), button);
    }
    for (const [key, part] of Object.entries(text)) {
      if (moment[key] !== undefined && part.textContent !== moment[key]) part.textContent = moment[key];
    }
    chart.draw(moment);
  }

  function show(act) {
    cancelAnimationFrame(playing);
    playing = null;
    draw(act === "intro" ? { act, bars: () => STUB } : scene(n, Infinity));
    button.replaceChildren(icon("refresh"), "Replay");
    button.onclick = () => reveal();
  }

  function start() {
    saveSettingsNow({ age_calculated: true });
    reveal();
    button.focus();
  }

  function reveal() {
    cancelAnimationFrame(playing);
    element.classList.remove("landed");
    if (reducedMotion()) return end();
    element.closest(".content")?.scrollTo({ top: 0, behavior: "smooth" });
    button.replaceChildren("Skip");
    button.onclick = end;
    let began = null;
    const step = (now) => {
      if (!element.isConnected) return;
      began ??= now;
      const moment = scene(n, now - began);
      if (moment.act === "done") return end();
      draw(moment);
      playing = requestAnimationFrame(step);
    };
    step(performance.now());
  }

  function end() {
    show("done");
    element.classList.add("landed");
    live.textContent = `Your listening age is ${n.age}. ${text.line.textContent}.`;
  }

  return { element, show };
}

/** Plays by release year, with the window over them and the line from 18 to today under them. */
function drawChart(n) {
  const slot = 100 / n.years.length;
  const bars = n.counts.map((plays, i) => h("div.age-bar", { title: `${n.years[i]}: ${number(plays)} plays` },
    h("span", { style: { height: `${Math.max(plays ? 2 : 0, (plays / Math.max(...n.counts)) * 100)}%` } })));
  const tag = h("span");
  const beam = h("div.age-window", { style: { width: `${WINDOW * slot}%` } }, tag);
  const round = n.years.filter((y) => y % 10 === 0);
  const ticks = round.length > 1 ? round : [n.first, n.last];
  const at = (year) => `${(year - n.first + 0.5) * slot}%`;

  const line = h("div.age-line-gone", { style: { left: at(n.middle), width: `${(n.today - n.middle) * slot}%` } });
  const now = h("small");
  const dot = h("div.age-now", { style: { left: `${(n.middle - n.first) * slot}%`, width: `${slot}%` } }, h("i"), now);
  // Where today is so close that its name would run into this one, this one goes to the left of its dot.
  const beside = (n.today - n.middle) * slot < 17 ? ".beside" : "";
  const life = h("div.age-life", line,
    h(`div.age-then${beside}`, { style: { left: at(n.middle) } }, h("i"), h("small", `${FORMATIVE_AGE} in ${n.middle}`)), dot);
  const element = h("div.age-chart",
    h("div.age-bars", { role: "img", "aria-label": `Plays by release year, ${n.first} to ${n.last}. Your era: ${n.eraStart} to ${n.eraEnd}.` }, bars, beam),
    h("div.age-ticks", ticks.map((y) => h("span", { style: { left: at(y) } }, y))),
    life);

  const inWindow = (i, start) => i >= start && i < start + WINDOW;
  function draw({ bars: grown, window, lit, best, tag: words, gone }) {
    bars.forEach((bar, i) => {
      bar.firstChild.style.transform = `scaleY(${grown(i)})`;
      bar.classList.toggle("lit", inWindow(i, lit));
      bar.classList.toggle("best", inWindow(i, best));
    });
    if (window !== undefined) beam.style.transform = `translateX(${(window / WINDOW) * 100}%)`;
    if (words !== undefined && tag.textContent !== words) tag.textContent = words;
    if (gone !== undefined) {
      line.style.transform = `scaleX(${gone})`;
      dot.style.transform = `translateX(${gone * (n.today - n.middle) * 100}%)`;
      now.textContent = String(Math.round(n.middle + gone * (n.today - n.middle)));
      now.style.opacity = beside || gone * (n.today - n.middle) * slot > 11 ? 1 : 0; // clear of the first one's name
    }
  }
  return { element, draw };
}

// ---------- the animation ----------

const clamp = (x) => Math.min(1, Math.max(0, x));
const smooth = (x) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2);
const glide = (x) => (1 - Math.cos(Math.PI * x)) / 2;
const spring = (x) => 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2; // a little too far, then back

/** What's on screen `t` ms in: the bars pile up, a window looks through every year for the busiest
 *  five and goes back to them, and a dot goes from there to today while your age counts up from 18. */
function scene(n, t) {
  const lastWindow = n.windows.length - 1;
  const [pile, rise, look, back, rest] = [650, 600, Math.min(2000, Math.max(1000, lastWindow * 34)), n.era === lastWindow ? 0 : 600, 1100];
  const travel = Math.min(1900, 900 + (n.today - n.middle) * 40);
  const full = () => 1;

  if (t < pile + rise) {
    const grown = (i) => {
      const x = clamp((t - (i / n.years.length) * pile) / rise);
      return x ? Math.max(STUB, spring(x)) : STUB;
    };
    const share = n.counts.reduce((sum, plays, i) => sum + plays * clamp(grown(i)), 0) / n.dated;
    return { act: "count", label: "Everything you've played", value: number(Math.round(n.plays * share)),
      line: "plays, by the year each song came out", bars: grown };
  }
  t -= pile + rise;

  if (t < look + back) {
    const position = t < look ? glide(t / look) * lastWindow : lastWindow + smooth((t - look) / back) * (n.era - lastWindow);
    const start = Math.round(position);
    return { act: "search", label: "Looking for your era", value: `${n.first + start}–${n.first + start + WINDOW - 1}`,
      line: "Which five years do you play most?", bars: full, window: position, lit: start,
      best: n.best[t < look ? start : lastWindow], tag: number(n.windows[start]) };
  }
  t -= look + back;

  const found = { bars: full, window: n.era, lit: n.era, tag: `${n.eraStart}–${n.eraEnd}` };
  if (t < rest) {
    return { ...found, act: "era", label: "Your era", value: found.tag, line: `${n.share}% of your plays are songs from these five years` };
  }
  t -= rest;

  if (t < travel) {
    const gone = smooth(t / travel);
    return { ...found, act: "age", label: "Your listening age", value: String(Math.round(FORMATIVE_AGE + gone * (n.age - FORMATIVE_AGE))),
      line: `If you were ${FORMATIVE_AGE} back then…`, gone };
  }
  return { ...found, act: "done", label: "Your listening age", value: String(n.age), line: `Into the music of the ${n.label}`, gone: 1 };
}

// ---------- below it ----------

/** How the number comes about, with your own numbers. */
function method(n) {
  const steps = [
    ["Count your plays by release year", "Every play of a song counts toward the year it came out. Songs without a release year are left out.",
      `${number(n.dated)} plays across ${n.releaseYears} release years, most from ${n.peak}`],
    ["Slide a five-year window", "A five-year window moves along those years one year at a time, adding up the plays inside it.",
      `From ${n.from} to ${n.last}`],
    ["Find the busiest five years", "The window with the most plays is your era. If two windows tie, the earlier one wins.",
      `${n.eraStart}–${n.eraEnd}, with ${n.share}% of those plays`],
    ["Work out the age", "The middle year of your era is when you'd have been 18. Your listening age is how old that makes you now.",
      `${n.today} − (${n.middle} − ${FORMATIVE_AGE}) = ${n.age}`],
  ];
  return h("div.card.age-method",
    h("div.card-title", "How it's calculated"),
    h("p.muted.age-method-lead", "Psychologists call it the reminiscence bump: the music of our teens and early twenties stays with us more than any other. "
      + "Listening age runs that backwards. From the music you play, it guesses when you were 18."),
    h("ol.age-steps", steps.map(([title, text, yours], i) => h("li",
      h("span.age-step-num", i + 1),
      h("div", h("b", title), h("p.muted", text), h("div.age-step-example", `You: ${yours}`))))),
    h("p.hint", "It's about everything you've ever played, in all of your sources, whatever period your recap is about. "
      + "Re-releases and compilations count in the year of the copy you played. It's a bit of fun, not a diagnosis."));
}

/** Where else the age may appear: nowhere until you say so. */
function choices() {
  const s = state.settings;
  const toggle = (key, title, desc, after) => h("label.switch.setting",
    h("div", h("div", { style: { fontWeight: 600 } }, title), h("div.desc", desc)),
    h("input", {
      type: "checkbox", role: "switch", checked: s[key] === true,
      onchange: async (e) => { await saveSettingsNow({ [key]: e.target.checked }); after?.(); },
    }));
  return h("div.card.age-choices",
    h("div.card-title", "Use your listening age", h("span.muted", "only where you want it")),
    toggle("age_overview", "Show on the Overview", "A card with your age and era, next to Genres."),
    toggle("age_cards", "Listening age cards in Wrapped", "Two designs to share: Big number and Timeline.",
      () => { state.deck = null; }),
    h("div.age-actions",
      h("button.btn.btn-primary", {
        onclick: async () => {
          if (!state.settings.age_cards) await saveSettingsNow({ age_cards: true });
          state.deck = null;
          navigate("wrapped");
          editCard("listening_age");
        },
      }, icon("wrapped"), "Make a card")));
}
