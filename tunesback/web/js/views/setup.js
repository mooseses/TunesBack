// Library: what each source has, and the recap to make from them. Reading, syncing and removing
// them one by one is on the Services page.

import { call, forgetArtwork } from "../api.js";
import { navigate, render as renderApp, state } from "../app.js";
import { confirmAction, h, icon, number, shortDate, toast } from "../util.js";
import { recapForm, sourcesChanged } from "./period.js";

const showIds = () => !!state.settings.flags?.show_ids;

/** Reload sources and readings from the server. */
export async function loadLibrary() {
  const result = await call("library");
  if (result.error) return toast(result.error, { error: true });
  state.sources = result.sources;
  state.readings = result.readings;
  await sourcesChanged();
}

/** Read every library again and fetch new listens from online accounts. */
export async function refresh({ quiet = false } = {}) {
  const result = await call("refresh_readings");
  if (result.error) {
    if (!quiet) toast(result.error, { error: true });
    return result;
  }
  state.readProblems = new Map(result.problems.map((p) => [p.source, p]));
  for (const problem of result.problems) toast(problem.error, { error: true, timeout: 6000 });
  if (result.listens) result.newListens = result.listens;
  if (!quiet && state.sources.some((s) => s.mode === "account")) {
    toast("Checking for new listens…");
    const synced = await sync({ quiet: true });
    if (synced.new) result.newListens = (result.newListens || 0) + synced.new;
  }
  if (!quiet || result.new || result.newListens) {
    const parts = [];
    if (result.new) parts.push(`${result.new} new reading${result.new === 1 ? "" : "s"}`);
    if (result.newListens) parts.push(`${number(result.newListens)} new listens`);
    toast(parts.length ? `Got ${parts.join(" and ")}` : "Nothing new since last time");
  }
  await loadLibrary();
  return result;
}

/** Fetch new listens from Last.fm / ListenBrainz (all accounts, or one). */
export async function sync({ sourceId = null, quiet = false } = {}) {
  const result = await call("sync_sources", { source_id: sourceId, quiet });
  if (result.error) {
    toast(result.error, { error: true });
    return { new: 0 };
  }
  for (const problem of result.problems || []) toast(`${problem.source}: ${problem.error}`, { error: true, timeout: 7000 });
  return result;
}

export async function importExports() {
  const picked = await call("pick_folder");
  if (!picked.path) return;
  const result = await call("import_exports", { folder: picked.path });
  if (result.error) return toast(result.error, { error: true });
  toast(`Added ${result.imported} reading${result.imported === 1 ? "" : "s"}`);
  await loadLibrary();
  if (state.view === "setup") renderApp();
}

// ---------- the page ----------

export function render(root) {
  root.append(h("div.setup", recapCard(), readingsCard()));
}

function recapCard() {
  if (!state.sources.length) {
    return h("div.card",
      h("div.card-title", "Your recap", addSource()),
      h("div.empty", "Nothing here yet. Add your iTunes library, another music app, a Rockbox player, Last.fm, ListenBrainz, Plex or your Spotify history."));
  }
  return h("div.card",
    h("div.card-title", "Your recap",
      h("div.card-actions",
        h("button.btn.btn-ghost", { type: "button", onclick: () => navigate("services") }, icon("cloud"), "Manage sources"),
        addSource())),
    recapForm({ label: "Generate recap" }));
}

const addSource = () => h("button.btn", { type: "button", onclick: () => state.openSetup({ start: "apps", cancellable: true }) }, icon("plus"), "Add source");

/** What a source is called on the Library and Services pages. */
export const sourceLabel = (s) => s.kind === "itunes" ? (s.mode === "folder" ? "iTunes exports" : "iTunes library")
  : s.kind === "foobar2000" ? (s.mode === "folder" ? "foobar2000 exports" : "foobar2000 statistics")
    : s.kind === "rockbox" ? (s.player?.target ? `Rockbox · ${s.player.target}` : "Rockbox player")
      : s.person ? `${s.name} · ${s.person}` : s.name;

/** Read from a file or a player here, rather than synced or imported. */
export const isReadable = (s) => s.counter || s.mode === "device" || s.mode === "database";

/** Ask, then stop reading a library or player and forget what came from it. */
export async function removeLibrary(s) {
  const ok = await confirmAction(`Remove ${sourceLabel(s)}?`, s.mode === "device"
    ? `TunesBack will stop reading the player and forget its listens and readings. Nothing on the player is touched.`
    : `TunesBack will stop reading ${s.path} and forget ${s.counter ? "its readings" : "the listens from it"}. Your music and the file itself aren't touched.`, "Remove");
  if (!ok) return;
  const r = await call("remove_library", { source_id: s.id });
  if (r.error) return toast(r.error, { error: true });
  forgetArtwork();
  state.sources = r.sources; state.readings = r.readings;
  await sourcesChanged();
  if (!state.sources.length) state.openSetup({ start: "welcome" }); else renderApp();
}

/** Every reading of the libraries: the dots on the timeline, with what was in them. */
function readingsCard() {
  const { readings } = state;
  if (!readings.length) return null;
  const counters = new Set(readings.map((x) => x.source_id));
  const name = (x) => (x.kind === "itunes" ? "iTunes" : state.sources.find((s) => s.id === x.source_id)?.name);
  const where = (x) => (counters.size > 1 ? `${name(x)} ` : "") +
    (x.mode === "folder" ? "exports" : x.mode === "device" ? "player" : "library");
  return h("details.card.readings",
    h("summary.fold", h("b", "Readings"), h("span.muted", `${number(readings.length)} so far. Each one is a library's play counts on that day.`), icon("chevron")),
    state.info.desktop && state.sources.some((s) => s.kind === "itunes" || s.kind === "foobar2000")
      && h("button.btn", { type: "button", onclick: importExports }, icon("calendar"), "Import older exports…"),
    h("div.snapshot-list", { role: "list" }, [...readings].reverse().map((x) => h("div.snapshot-row", { role: "listitem" },
      h("span.date", shortDate(x.date)),
      h("span.file", `${number(x.track_count)} songs · ${number(x.total_plays)} plays`,
        h("span.badge", x.origin === "imported" ? "imported" : "automatic"), showIds() && h("span.badge", `#${x.id}`)),
      h("span.meta", { title: x.file_path }, where(x))))));
}
