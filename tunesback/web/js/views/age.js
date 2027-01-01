// Listening age: the era your music comes from, worked out from everything you've ever played.
//
// The first time, pressing Calculate plays it: your music rises as bars, by the year each song came
// out, the five years you play most light up, and your age appears. The motion is in styles.css; from
// then on the page opens with the result, which is what the motion ends on.

import { navigate, reducedMotion, saveSettingsNow, state } from "../app.js";
import { h, icon, list, number } from "../util.js";
import { editCard } from "./wrapped.js";

const WINDOW = 5;
const FORMATIVE_AGE = 18;
const FEWEST_YEARS = 25; // on the chart, however few your music is from
const COUNT = { from: 1000, to: 1900 }; // ms: when the age counts up. The bars are up and your era lit by then.
const END = 2300;

export function render(root) {
  const age = state.report.listening_age;
  if (!age) {
    root.append(h("div.card.age-empty",
      h("span.invite-icon", icon("age")),
      h("h2", "No listening age yet"),
      h("p.muted", "It needs the release years of the songs you played. iTunes and Apple Music libraries usually have them; TunesBack fills them in for Last.fm, ListenBrainz and Spotify listens it can match to your library.")));
    return;
  }
  root.append(page(age));
}

function page(age) {
  const value = h("div.age-value", age.age);
  const live = h("span.sr-only", { "aria-live": "polite" });
  const replay = h("button.btn.btn-ghost.btn-small.age-replay", { type: "button", onclick: play }, icon("refresh"), "Replay");
  const why = `You play music from ${age.era_start}–${age.era_end} the most. If you were ${FORMATIVE_AGE} back then, you'd be ${age.age} now.`;
  const stage = h("div.age-stage",
    h("div.card.age-hero",
      h("div.age-head",
        h("div.age-intro",
          h("h2", "What era is your music from?"),
          h("p.muted", "TunesBack finds the five years of music you play most, and works out how old you'd be if you were 18 back then."),
          h("button.btn.btn-primary.btn-large", { type: "button", "data-autofocus": true, onclick: calculate }, "Calculate", icon("arrow"))),
        h("div.age-answer",
          h("span.label", "Your listening age"),
          value,
          h("p.age-why", why),
          h("p.age-from.muted", `From all ${number(age.plays)} plays in ${list(age.sources)}.`)),
        replay),
      chart(age), live),
    method(age),
    choices());
  const show = (act) => { stage.dataset.act = act; };

  function calculate() {
    saveSettingsNow({ age_calculated: true });
    play();
  }

  function play() {
    const done = () => {
      value.textContent = age.age;
      show("done");
      live.textContent = `Your listening age is ${age.age}. ${why}`;
      if (document.activeElement === document.body) replay.focus({ preventScroll: true }); // the button pressed is gone
    };
    if (reducedMotion()) return done();
    show("playing");
    let began = null;
    const step = (now) => {
      if (!stage.isConnected) return;
      began ??= now;
      const x = Math.min(1, Math.max(0, (now - began - COUNT.from) / (COUNT.to - COUNT.from)));
      value.textContent = Math.round(FORMATIVE_AGE + (1 - (1 - x) ** 3) * (age.age - FORMATIVE_AGE));
      if (now - began < END) requestAnimationFrame(step);
      else done();
    };
    requestAnimationFrame(step);
  }

  show(state.settings.age_calculated ? "done" : "intro");
  return stage;
}

/** Your plays by release year, with the five years of your era marked. */
function chart(age) {
  const plays = new Map(age.years.map((y) => [y.year, y.plays]));
  const last = Math.max(age.reference_year, age.era_end);
  const first = Math.min(age.era_start, ...plays.keys(), last - FEWEST_YEARS + 1);
  const years = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const most = Math.max(...plays.values());
  const at = (year) => `${((year - first + 0.5) / years.length) * 100}%`;
  const round = years.filter((y) => y % 10 === 0);
  return h("div.age-chart",
    h("div.age-bars", { role: "img", "aria-label": `Plays by release year, ${first} to ${last}. The most are from ${age.era_start} to ${age.era_end}.` },
      years.map((y, i) => h(`div.age-bar${y >= age.era_start && y <= age.era_end ? ".era" : ""}`, { title: `${y}: ${number(plays.get(y) || 0)} plays` },
        h("span", { style: `height: ${plays.get(y) ? Math.max(2, (plays.get(y) / most) * 100) : 0}%; --delay: ${Math.round((i / years.length) * 350)}ms` }))),
      h("b.age-era", { style: { left: at(age.era_start + Math.floor(WINDOW / 2)) } }, `${age.era_start}–${age.era_end}`)),
    h("div.age-ticks", (round.length > 1 ? round : [first, last]).map((y) => h("span", { style: { left: at(y) } }, y))));
}

/** How the number comes about, with your own numbers. */
function method(age) {
  const dated = age.years.reduce((sum, y) => sum + y.plays, 0);
  const inEra = age.years.reduce((sum, y) => sum + (y.year >= age.era_start && y.year <= age.era_end ? y.plays : 0), 0);
  const middle = age.era_start + Math.floor(WINDOW / 2);
  const steps = [
    ["Count your plays by release year", "Every play of a song counts toward the year it came out. Songs without a release year are left out.",
      `${number(dated)} plays across ${age.years.length} release years`],
    ["Find your busiest five years", "Of all five years in a row, the ones with the most plays are your era. If two tie, it's the earlier one.",
      `${age.era_start}–${age.era_end}, with ${Math.round((inEra / dated) * 100)}% of those plays`],
    ["Work out the age", "Say you were 18 in the middle of your era. Your listening age is how old that makes you now.",
      `${age.reference_year} − (${middle} − ${FORMATIVE_AGE}) = ${age.age}`],
  ];
  return h("details.card.age-method",
    h("summary.fold", h("b", "How it's calculated"), h("span.muted", "step by step, with your numbers"), icon("chevron")),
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
