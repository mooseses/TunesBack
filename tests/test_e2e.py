"""End to end: TunesBack in browser mode against the fake services (tests/fake_app.py), driven by
Playwright the way a person would use it: set-up with iTunes, Last.fm, ListenBrainz and Spotify,
then every page.

Skipped unless Playwright is installed (pip install playwright && playwright install chromium).
TUNESBACK_E2E_CHROMIUM=path uses another Chromium; TUNESBACK_E2E_SHOTS=folder keeps a screenshot
of each step (CI uploads them).
"""
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from .conftest import track, write_library  # noqa: E402
from .fake_app import END, START, USER  # noqa: E402
from .fakes import listening  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# The browser's date in the tests that share one app. TunesBack opens on the last year or two, and the fake services' listening ends with 2025 (fake_app.END).
TODAY = datetime(2026, 10, 1, 12)
TIMEOUT = 90_000  # ms: an import, a sync or an analysis


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    with running(tmp_path_factory.mktemp("home")) as app:
        yield app


@contextlib.contextmanager
def running(home, *options):
    """The app on a free port with fake services, in a home of its own: (url, fake_app.json)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = (home / "app.log").open("w")
    process = subprocess.Popen([sys.executable, "-m", "tests.fake_app", "--home", str(home), "--port", str(port), "--no-open", *options],
                               cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(240):
            if process.poll() is not None:
                break
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("TunesBack didn't start")
        if process.poll() is not None:
            pytest.fail(f"TunesBack stopped:\n{(home / 'app.log').read_text()}")
        yield url, json.loads((home / "fake_app.json").read_text())
    finally:
        process.terminate()
        process.wait(10)
        log.close()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        chromium = os.environ.get("TUNESBACK_E2E_CHROMIUM")
        browser = p.chromium.launch(executable_path=chromium) if chromium else p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def page(app, browser):
    return open_page(browser, app[0], today=TODAY)


def open_page(browser, url, today=None):
    shots = os.environ.get("TUNESBACK_E2E_SHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    context = browser.new_context(viewport={"width": 1228, "height": 800})
    context.set_default_timeout(TIMEOUT)
    if today:
        context.clock.set_fixed_time(today)
    page = context.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and page.problems.append(f"console: {m.text}"))
    page.on("response", lambda r: r.status >= 500 and page.problems.append(f"{r.status} from {r.url}"))
    page.shot = lambda name: shots and page.screenshot(path=str(Path(shots) / f"{name}.png"))
    page.goto(url)
    # Started: a test that opens a screen itself mustn't get the Welcome page on top of it.
    page.evaluate("""async () => { window.appState = (await import("/js/app.js")).state; }""")
    page.wait_for_function("window.appState.info")
    return page


def count(text: str) -> int:
    """The first number in text: "2,203 scrobbles since…" -> 2203."""
    return int(re.search(r"\d[\d,]*", text).group().replace(",", ""))


def plays_in(listens: list, year: int) -> int:
    start = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp()
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp()
    return sum(start <= l.ts < end for l in listens)


def test_set_up_every_source(page, app):
    _, info = app
    page.get_by_role("button", name="Get started").click()

    # Which apps: iTunes is picked already; add the other three.
    for name in ("Last.fm", "ListenBrainz", "Spotify"):
        page.locator(".oobe-tile", has_text=name).click()
    page.shot("01-apps")
    page.get_by_role("button", name="Continue").click()

    # iTunes: on this computer, found in ~/Music without help.
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="Use this library").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    page.shot("02-itunes")
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="Skip for now").click()

    # Last.fm: a user who doesn't exist first, then the real one.
    page.locator("#oobe-lastfm-user").fill("nobody")
    page.get_by_role("button", name="Connect").click()
    expect = sync_api.expect
    expect(page.locator(".oobe-result.error")).to_contain_text("no Last.fm user")
    page.locator("#oobe-lastfm-user").fill(USER)
    page.get_by_role("button", name="Connect").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    assert count(page.locator(".oobe-lead").inner_text()) == info["plays"]["lastfm"]
    page.shot("03-lastfm")
    page.get_by_role("button", name="Continue").click()

    # ListenBrainz
    page.locator("#oobe-listenbrainz-user").fill(USER)
    page.get_by_role("button", name="Connect").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    assert count(page.locator(".oobe-lead").inner_text()) == info["plays"]["listenbrainz"]
    page.get_by_role("button", name="Continue").click()

    # Spotify: the browser can't pick files, so type the download's path.
    page.get_by_label("Spotify download").fill(info["spotify"])
    page.get_by_role("button", name="Import").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    assert count(page.locator(".oobe-lead").inner_text()) == info["plays"]["spotify"]
    page.get_by_role("button", name="Continue").click()

    expect(page.locator(".oobe-summary li")).to_have_count(4)
    page.shot("04-done")
    page.get_by_role("button", name="See my stats").click()
    assert not page.problems, page.problems


def test_overview_counts_each_listen_once(page, app):
    page.locator(".widgets .kpi").first.wait_for()
    page.wait_for_load_state("networkidle")
    page.shot("05-overview")
    # The recap opens on the latest year with listening. Spotify, Last.fm and ListenBrainz overlap
    # there, but every listen happened once.
    year = int(re.findall(r"\b20\d\d\b", page.locator(".period-text").first.inner_text())[-1])
    plays = page.locator(".kpi", has=page.locator(".label", has_text=re.compile("^Plays$", re.I)))
    expected = plays_in(listening(info_count(app), START, END), year)
    assert count(plays.locator(".value").inner_text()) == expected
    for title in ("Top artist", "Top song", "Time of day", "Day of the week"):
        expect_visible(page, title)
    assert not page.problems, page.problems


# What a tile looks like: its size, and where everything you can see in it is, without the editing
# toolbar and the icon that shows until a cover has loaded.
SHAPE = """(tile) => {
  const box = tile.getBoundingClientRect();
  const place = (r, from) => [r.left - from.left, r.top - from.top, r.width, r.height].map((v) => v.toFixed(1)).join(" ");
  return [place(box, box), ...[...tile.querySelectorAll("*")]
    .filter((e) => !e.closest(".widget-edit, .art > *") && e.getClientRects().length)
    .map((e) => `${e.tagName}.${e.classList[0] ?? ""}: ${place(e.getBoundingClientRect(), box)}`)];
}"""


@pytest.mark.parametrize("size", ["M", "L", "XL"])
def test_tiles_look_the_same_while_editing(page, size):
    page.locator('.nav-item[data-view="overview"]').click()
    before = page.evaluate("""async (size) => {
      const [{ state, render }, { WIDGETS, shows }] = [await import("/js/app.js"), await import("/js/views/widgets.js")];
      const before = state.settings.overview_tiles;
      state.settings.overview_tiles = Object.keys(WIDGETS).filter((id) => shows(id, state.report) && WIDGETS[id].sizes.includes(size))
        .map((id) => ({ id, size }));
      render();
      return before;
    }""", size)

    def tiles():
        page.wait_for_function("""document.getAnimations().every(
          (a) => a.playState !== "running" || a.effect.getTiming().iterations === Infinity)""")
        return page.evaluate(f"""() => {{
          const grid = document.querySelector("#content .widgets").getBoundingClientRect();
          return Object.fromEntries([...document.querySelectorAll("#content .widgets > .w")].map((tile) => {{
            const box = tile.getBoundingClientRect();
            return [tile.dataset.id, [`at ${{box.left - grid.left}} ${{box.top - grid.top}}`, ...({SHAPE})(tile)]];
          }}));
        }}""")

    normal = tiles()
    assert len(normal) > 5
    page.get_by_role("button", name="Customize").click()
    editing = tiles()
    page.shot(f"05-editing-{size}")
    pressed = {}
    for tile in normal:
        card = page.locator(f'#content .w[data-id="{tile}"]')
        card.evaluate("(card) => card.scrollIntoView({ block: 'center' })")
        box = card.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        pressed[tile] = page.locator(".w-ghost").evaluate(SHAPE)
        page.mouse.up()
        sync_api.expect(page.locator(".w-ghost")).to_have_count(0)
    page.get_by_role("button", name="Done").click()
    page.evaluate("""async (before) => {
      const { state, render } = await import("/js/app.js");
      state.settings.overview_tiles = before;
      render();
    }""", before)

    assert [tile for tile in normal if editing[tile] != normal[tile]] == [], "different in edit mode"
    assert [tile for tile in normal if pressed[tile] != normal[tile][1:]] == [], "different while pressed"
    assert not page.problems, page.problems


@pytest.mark.parametrize("calculated, says", [(False, "What era is your music from?"), (True, "Show your listening age on the Overview?")])
def test_the_listening_age_waits_in_its_tile(page, calculated, says):
    """Until it's worked out, and then until you've said whether it's shown there."""
    page.locator('.nav-item[data-view="overview"]').click()
    before = page.evaluate("""async (calculated) => {
      const { state, render } = await import("/js/app.js");
      const { overview_tiles, age_calculated, age_overview } = state.settings;
      Object.assign(state.settings, { overview_tiles: null, age_calculated: calculated, age_overview: null });
      render();
      return { overview_tiles, age_calculated, age_overview };
    }""", calculated)
    tile = page.locator('#content .w[data-id="age"]')
    sync_api.expect(tile.get_by_text(says)).to_be_visible()
    box, grid = tile.bounding_box(), page.locator("#content .widgets").bounding_box()
    others = [tile.bounding_box() for tile in page.locator('#content .w:not([data-id="age"])').all()]
    page.evaluate("""async (before) => {
      const { state, render } = await import("/js/app.js");
      Object.assign(state.settings, before);
      render();
    }""", before)
    assert box["x"] >= grid["x"] and box["y"] > grid["y"] + 200, "further down in the grid"
    assert (box["width"], box["height"]) in {(other["width"], other["height"]) for other in others}, "as big as its size says"
    assert not any(box["x"] < o["x"] + o["width"] and o["x"] < box["x"] + box["width"]
                   and box["y"] < o["y"] + o["height"] and o["y"] < box["y"] + box["height"] for o in others), "over no other tile"
    assert not page.problems, page.problems


def test_widget_previews_show_one_text(page):
    page.locator('.nav-item[data-view="overview"]').click()
    page.get_by_role("button", name="Customize").click()
    page.locator('#content .w[data-id="age"]').get_by_role("button", name="Remove").click()
    page.get_by_role("button", name="Add widget").first.click()
    drawer = page.get_by_role("dialog", name="Add widgets")
    sync_api.expect(drawer.locator(".widget-preview .long").first).to_be_visible()
    sync_api.expect(drawer.locator(".widget-preview .short:visible")).to_have_count(0)
    drawer.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Undo").first.click()
    page.get_by_role("button", name="Done").click()
    assert not page.problems, page.problems


@pytest.mark.parametrize("size, songs, albums", [("M", 3, 4), ("L", 3, 4), ("XL", 5, 9)])
def test_lists_fill_their_tiles(page, size, songs, albums):
    page.locator('.nav-item[data-view="overview"]').click()
    before = page.evaluate("""async (size) => {
      const { state, render } = await import("/js/app.js");
      const before = state.settings.overview_tiles;
      state.settings.overview_tiles = [{ id: "top-songs", size }, { id: "top-albums", size }];
      render();
      return before;
    }""", size)
    tile = page.locator('#content .w[data-id="top-songs"]')
    sync_api.expect(tile.locator(".mini-row:visible")).to_have_count(songs)
    bottom = tile.evaluate("(tile) => tile.getBoundingClientRect().bottom")
    last = tile.locator(".mini-row:visible").last.evaluate("(row) => row.getBoundingClientRect().bottom")
    assert 10 <= bottom - last <= 24, "the last song sits just above the tile's edge"

    wall = page.locator('#content .w[data-id="top-albums"]')
    covers = wall.locator(".cover:visible")
    sync_api.expect(covers).to_have_count(albums)
    boxes = [covers.nth(i).bounding_box() for i in range(albums)]
    assert all(abs(box["width"] - box["height"]) < 1.5 for box in boxes), "covers are square"
    if size == "XL":  # edge to edge
        outside = wall.bounding_box()
        assert max(box["y"] + box["height"] for box in boxes) > outside["y"] + outside["height"] - 2
        assert max(box["x"] + box["width"] for box in boxes) > outside["x"] + outside["width"] - 2
    page.evaluate("""async (before) => {
      const { state, render } = await import("/js/app.js");
      state.settings.overview_tiles = before;
      render();
    }""", before)
    assert not page.problems, page.problems


@pytest.mark.parametrize("size", ["M", "L", "XL"])
def test_bars_are_as_tall_as_their_numbers(page, size):
    page.locator('.nav-item[data-view="overview"]').click()
    charts = page.evaluate("""async (size) => {
      const [{ state, render }, { WIDGETS }] = [await import("/js/app.js"), await import("/js/views/widgets.js")];
      const before = [state.settings.overview_tiles, state.report];
      // A chart whose bars are all tall, and one that's empty in places.
      const plays = [0, 1947, 1200, 900, 0, 300, 1700];
      const timeline = { ...state.report.timeline, peak_hour: 1, peak_weekday: 1,
        weekdays: { plays }, hours: { plays: Array.from({ length: 24 }, (_, i) => plays[i % 7] + i) },
        months: plays.map((n, i) => ({ month: `2026-0${i + 1}`, plays: n, top_artist: n ? "Radiohead" : null })) };
      const years = plays.map((n, i) => ({ title: String(1950 + i * 10), plays: n })).filter((y) => y.plays);
      state.report = { ...state.report, timeline, years };
      state.settings.overview_tiles = ["decades", "time-of-day", "weekdays", "months"]
        .filter((id) => WIDGETS[id].sizes.includes(size)).map((id) => ({ id, size }));
      render();
      const charts = Object.fromEntries([...document.querySelectorAll("#content .w .columns")].map((chart) => [
        chart.closest(".w").dataset.id, {
          plays: [...chart.getAttribute("aria-label").matchAll(/: ([0-9,]+)/g)].map((m) => Number(m[1].replaceAll(",", ""))),
          bars: [...chart.querySelectorAll(".bar")].map((bar) => bar.getBoundingClientRect()).map((b) => [b.height, b.bottom]),
        }]));
      [state.settings.overview_tiles, state.report] = before;
      render();
      return charts;
    }""", size)
    assert len(charts) == (4 if size == "XL" else 3)
    for name, chart in charts.items():
        tallest, most = max(height for height, _ in chart["bars"]), max(chart["plays"])
        assert len(chart["bars"]) == len(chart["plays"]) and tallest > 20
        for plays, (height, _) in zip(chart["plays"], chart["bars"]):
            assert height == pytest.approx(max(2, tallest * plays / most), abs=1), f"{name}: {plays} of {most}"
        bottoms = [bottom for _, bottom in chart["bars"]]
        assert max(bottoms) - min(bottoms) < 1, f"{name}: on one line"
    assert not page.problems, page.problems


def test_widget_previews_show_covers(page, browser):
    fresh = open_page(browser, page.url, today=TODAY)  # hasn't loaded any covers, and the standard layout has no Top albums
    fresh.get_by_role("button", name="Customize").click()
    fresh.get_by_role("button", name="Add widget").first.click()
    drawer = fresh.get_by_role("dialog", name="Add widgets")
    sync_api.expect(drawer.locator(".widget-preview .cover .art.loaded").first).to_be_visible()
    assert not fresh.problems, fresh.problems
    fresh.context.close()


def test_every_page(page):
    for view, ready in [("charts", ".rows > *"), ("age", "h1, h2"), ("services", ".service-card")]:
        page.locator(f'.nav-item[data-view="{view}"]').click()
        page.locator(ready).first.wait_for()
        page.wait_for_load_state("networkidle")
        page.shot(f"06-{view}")
    assert not page.problems, page.problems


def test_services_show_each_source_and_sync_again(page, app):
    _, info = app
    page.locator('.nav-item[data-view="services"]').click()
    cards = page.locator(".service-card")
    sync_api.expect(cards).to_have_count(4)  # the iTunes library, Last.fm and ListenBrainz accounts, the Spotify download
    listens = sorted(count(stat.inner_text()) for stat in page.locator(".service-stat", has_text="Listens").all())
    assert listens == sorted([info["plays"]["lastfm"], info["plays"]["listenbrainz"], info["plays"]["spotify"]])

    itunes = cards.filter(has_text="iTunes library")
    assert count(itunes.locator(".service-stat", has_text="Plays").inner_text()) > 0
    path = itunes.locator(".service-name span")
    assert path.evaluate("el => getComputedStyle(el).display") == "block"  # "…" ends a long path only in a block
    library = Path(path.inner_text())
    library.rename(library.with_suffix(".away"))
    itunes.get_by_role("button", name="Read now").click()
    sync_api.expect(itunes.locator(".status-pill")).to_have_text("Couldn't be read")
    sync_api.expect(itunes.locator(".service-error")).to_be_visible()
    library.with_suffix(".away").rename(library)
    itunes.get_by_role("button", name="Read now").click()
    sync_api.expect(itunes.locator(".status-pill")).to_have_text("Up to date")
    sync_api.expect(itunes.locator(".service-error")).to_have_count(0)
    itunes.get_by_role("button", name="Remove").click()
    confirm = page.locator("dialog[open]")
    sync_api.expect(confirm).to_contain_text("Your music and the file itself aren't touched")
    confirm.get_by_role("button", name="Cancel").click()

    lastfm = cards.filter(has_text="Last.fm")
    lastfm.get_by_role("button", name="Sync now").click()
    sync_api.expect(lastfm.get_by_role("button", name="Sync now")).to_be_enabled()
    assert not lastfm.locator(".service-error").count()
    assert count(lastfm.locator(".service-stat", has_text="Listens").inner_text()) == info["plays"]["lastfm"]
    assert not page.problems, page.problems


# What an app's logo is drawn from: shapes, or a picture that has to be there.
LOGOS = """tiles => Promise.all(tiles.map(async tile => {
  const svg = tile.querySelector(".brand-icon svg");
  const pictures = [...svg?.querySelectorAll("image") ?? []].map(i => i.getAttribute("href"));
  const loaded = await Promise.all(pictures.map(src => new Promise(done => {
    const img = new Image();
    img.onload = () => done(img.naturalWidth > 0);
    img.onerror = () => done(false);
    img.src = src;
  })));
  return [tile.querySelector("b").textContent, !!svg?.querySelector("path, polygon, image") && loaded.every(Boolean)];
}))"""


def test_connect_more_apps_from_services(page):
    expect = sync_api.expect
    page.locator('.nav-item[data-view="services"]').click()
    page.get_by_role("button", name="Connect more…").click()
    tiles = page.locator(".oobe-tile")
    expect(tiles).to_have_count(8)
    page.shot("07-connect-more")

    assert [name for name, logo in tiles.evaluate_all(LOGOS) if not logo] == []
    assert not any(t.is_disabled() for t in tiles.all())  # nothing's shown that can't be connected

    # Nothing is picked for you, and you can see what's connected already.
    expect(page.locator(".oobe-tile.picked")).to_have_count(0)
    connected = [t.locator("b").inner_text() for t in tiles.filter(has_text="Connected").all()]
    assert connected == ["iTunes / Apple Music", "Last.fm", "ListenBrainz", "Spotify"]

    # It isn't a first run: no welcome to go back to.
    page.get_by_role("button", name="Cancel").click()
    expect(page.locator("#onboarding")).to_be_hidden()
    expect(page.locator(".service-card")).to_have_count(4)
    assert not page.problems, page.problems


def test_wrapped_draws_every_card(page):
    page.locator('.nav-item[data-view="wrapped"]').click()
    page.locator(".card-tile img").first.wait_for()
    page.wait_for_function("[...document.querySelectorAll('.card-tile img')].length >= 10")
    # Scroll through so every card loads, then check none came back broken.
    page.evaluate("document.querySelector('.card-tile:last-of-type')?.scrollIntoView()")
    page.wait_for_function("[...document.querySelectorAll('.card-tile img')].every((i) => i.complete && i.naturalWidth > 0)")
    page.shot("07-wrapped")
    assert not page.problems, page.problems


def card_images(page) -> dict[str, str]:
    """Each card on the Wrapped page as (a hash of) the image that is on screen."""
    page.wait_for_function("""() => { const all = [...document.querySelectorAll('.card-tile')];
        return all.length >= 5 && all.every((t) => !t.classList.contains('loading') && !t.classList.contains('updating')
          && t.querySelector('img')?.naturalWidth > 0); }""")
    return page.evaluate("""async () => {
        const out = {};
        for (const img of document.querySelectorAll('.card-tile img')) {
          const canvas = Object.assign(document.createElement('canvas'), { width: 60, height: 106 });
          canvas.getContext('2d').drawImage(img, 0, 0, 60, 106);
          out[img.alt] = canvas.toDataURL();
        }
        return out;
      }""")


def test_a_cards_own_options(page):
    """What a layout lets you choose: on the preview at once, in the gallery and the next time; Reset undoes it."""
    expect, dialog = sync_api.expect, page.locator("#card-dialog")
    page.locator('.nav-item[data-view="wrapped"]').click()
    before = card_images(page)

    def edit(card, layout):
        page.get_by_role("button", name=f"Edit the {card} card").click()
        dialog.locator(".layout-option", has_text=layout).click()
        expect(dialog.locator(".layout-option", has_text=layout)).to_have_attribute("aria-pressed", "true")

    def shown():
        """The image in the editor, once it has loaded."""
        preview = dialog.locator(".editor-preview:not(.loading):not(.updating) img")
        preview.wait_for()
        return preview.get_attribute("src")

    edit("Top albums", "Grid")
    numbers = dialog.get_by_label("Numbers on the covers")
    expect(numbers).to_be_checked()
    with_numbers = shown()
    numbers.uncheck()
    expect(dialog.locator(".editor-preview img")).not_to_have_attribute("src", with_numbers)
    expect(dialog.get_by_label("Numbers on the covers")).not_to_be_checked()
    dialog.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Edit the Top albums card").click()
    expect(dialog.get_by_label("Numbers on the covers")).not_to_be_checked()
    dialog.locator(".layout-option", has_text="Stack").click()
    expect(dialog.get_by_label("Numbers on the covers")).to_have_count(0)  # only that layout has them
    dialog.get_by_role("button", name="Close").click()

    edit("#1 song", "Vinyl")
    small = shown()
    dialog.get_by_role("group", name="Cover size").get_by_role("button", name="Large").click()
    expect(dialog.locator(".editor-preview img")).not_to_have_attribute("src", small)
    page.shot("07-wrapped-editor-vinyl")
    dialog.get_by_role("button", name="Reset").click()
    expect(dialog.get_by_role("button", name="Reset")).to_have_count(0)
    dialog.get_by_role("button", name="Close").click()

    edit("Top songs", "Receipt")
    dialog.get_by_label("Artist").check()
    dialog.get_by_label("Album").check()  # right after the other: neither is lost
    expect(dialog.get_by_label("Artist")).to_be_checked()
    expect(dialog.get_by_label("Album")).to_be_checked()
    shown()
    page.shot("07-wrapped-editor-receipt")
    dialog.get_by_role("button", name="Close").click()

    # A shuffle gives the cards other layouts and themes; what was chosen about a layout stays with it.
    page.get_by_role("button", name="Shuffle").click()
    expect(page.locator(".toast", has_text="Shuffled")).to_be_visible()
    edit("Top songs", "Receipt")
    expect(dialog.get_by_label("Album")).to_be_checked()
    dialog.get_by_role("button", name="Close").click()

    page.get_by_role("group", name="Format").get_by_role("button", name="Landscape").click()
    page.wait_for_function("""() => [...document.querySelectorAll('.card-tile img')].every(
        (i) => i.complete && Math.abs(i.naturalWidth / i.naturalHeight - 4 / 3) < 0.01)""")
    box = page.locator(".card-tile").first.bounding_box()
    assert abs(box["width"] / box["height"] - 4 / 3) < 0.02, box
    page.shot("07-wrapped-landscape")
    edit("Top albums", "Grid")
    shown()
    page.shot("07-wrapped-editor-landscape")
    dialog.get_by_role("button", name="Close").click()
    assert card_images(page) != before
    assert not page.problems, page.problems


def test_quick_changes_to_a_card_are_all_saved(page, app, browser):
    """Two switches right after each other, where the first one's request takes longer to arrive."""
    dialog, held = page.locator("#card-dialog"), []
    page.locator('.nav-item[data-view="wrapped"]').click()
    page.get_by_role("button", name="Edit the Top songs card").click()
    dialog.locator(".layout-option", has_text="Receipt").click()
    sync_api.expect(dialog.locator(".layout-option", has_text="Receipt")).to_have_attribute("aria-pressed", "true")
    for name in ("Artist", "Album"):
        dialog.get_by_label(name).uncheck()
        sync_api.expect(dialog.locator(".editor-preview img")).not_to_have_attribute("src", re.compile(name.lower()))
    page.route("**/api/cards", lambda route: route.continue_() if held else held.append(route))
    dialog.get_by_label("Artist").check()
    dialog.get_by_label("Album").check()
    page.wait_for_timeout(300)  # the second one has had the time to get ahead
    with page.expect_request_finished(lambda request: request == held[0].request):
        held[0].continue_()
    sync_api.expect(dialog.locator(".editor-preview img")).to_have_attribute("src", re.compile("artist.*album"))
    page.unroute("**/api/cards")
    dialog.get_by_role("button", name="Close").click()

    fresh = open_page(browser, app[0], today=TODAY)  # what was saved
    fresh.locator('.nav-item[data-view="wrapped"]').click()
    fresh.get_by_role("button", name="Edit the Top songs card").click()
    for name in ("Artist", "Album"):
        sync_api.expect(fresh.locator("#card-dialog").get_by_label(name)).to_be_checked()
    fresh.context.close()
    assert not page.problems, page.problems


def test_an_update_says_what_kind_of_version_it_is(page):
    page.route("**/api/check_updates", lambda route: route.fulfill(json={
        "current": "1.0", "available": True, "version": "2.0.0 Release Candidate 1", "tag": "v2.0.0-rc.1", "prerelease": True,
        "url": "https://example.org", "download": None, "notes": "", "published": "2026-09-01T10:00:00Z"}))
    page.get_by_role("button", name="Settings").click()
    page.get_by_role("button", name="About TunesBack").click()
    page.get_by_role("button", name="Check for Updates").click()
    sync_api.expect(page.locator(".update-head")).to_contain_text("TunesBack 2.0.0 Release Candidate 1 is available")
    sync_api.expect(page.locator(".update-head small")).to_have_text("Pre-release · Sep 1, 2026")
    page.unroute("**/api/check_updates")
    page.keyboard.press("Escape")
    assert not page.problems, page.problems


def test_the_stores_version_leaves_updates_to_the_store(app, browser):
    page = open_page(browser, app[0])
    asked = []
    page.on("request", lambda r: "check_updates" in r.url and asked.append(r.url))

    def from_store(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "from_store": True})

    def settings():
        page.get_by_role("button", name="Settings").click()
        sync_api.expect(page.get_by_text("Log files")).to_be_visible()
        return [page.get_by_text(text).count() for text in ("Check for updates automatically", "Get beta versions")]

    assert settings() == [1, 1]
    page.route("**/api/state", from_store)
    page.reload()
    assert settings() == [0, 0]
    page.shot("store-settings")
    page.get_by_role("button", name="About TunesBack").click()
    sync_api.expect(page.get_by_role("button", name="Privacy")).to_be_visible()
    assert page.get_by_role("button", name="Check for Updates").count() == 0
    page.shot("store-about")
    assert not page.problems, page.problems
    page.context.close()


def test_wrapped_shows_the_recap_you_just_made(page):
    """The browser keeps card images by their address: another recap's cards need their own."""
    page.locator('.nav-item[data-view="wrapped"]').click()
    before = card_images(page)
    page.locator('.nav-item[data-view="setup"]').click()
    page.get_by_role("button", name="All time").click()
    page.get_by_role("button", name="Generate recap").click()
    page.locator(".widgets .kpi").first.wait_for()
    page.locator('.nav-item[data-view="wrapped"]').click()
    after = card_images(page)
    assert "Top songs card" in before and "Top songs card" in after, (list(before), list(after))
    assert after["Top songs card"] != before["Top songs card"]
    assert not page.problems, page.problems


def choose_dates(page, start: str, end: str) -> None:
    """In the recap's form (on the Library page, or behind the calendar button)."""
    page.locator(".recap-form").get_by_role("button", name="Custom").click()
    page.locator("#date-start").fill(start)
    page.locator("#date-end").fill(end)


def source_in_form(page, name: str):
    return page.locator(".recap-form .source-row", has_text=name)


def test_whether_a_library_scrobbles(page, app, browser):
    """The only thing about adding sources up that can't be seen from them, so it's asked. Nothing else is."""
    expect = sync_api.expect
    page.locator('.nav-item[data-view="setup"]').click()
    page.locator(".recap-form").get_by_role("button", name="All time").click()
    for name in ("iTunes", "Last.fm", "ListenBrainz", "Spotify"):
        source_in_form(page, name).locator("input").check()
    adding_up = page.locator(".adding-up")
    expect(adding_up).to_contain_text("Does iTunes send its plays to Last.fm or ListenBrainz?")
    expect(adding_up.locator("[aria-pressed=true]")).to_have_text("Yes")
    page.get_by_role("button", name="Generate recap").click()
    once = count(page.locator(".kpi", has=page.locator(".label", has_text=re.compile("^Plays$", re.I))).locator(".value").inner_text())
    page.locator('.nav-item[data-view="setup"]').click()
    adding_up.get_by_role("button", name="No").click()
    page.shot("07-library-scrobbles")
    page.get_by_role("button", name="Generate recap").click()
    page.locator(".widgets .kpi").first.wait_for()
    assert count(page.locator(".kpi", has=page.locator(".label", has_text=re.compile("^Plays$", re.I))).locator(".value").inner_text()) > once
    page.locator('.nav-item[data-view="setup"]').click()
    adding_up.get_by_role("button", name="Yes").click()
    # A click is saved a moment later. Waiting for its own save: the last one mustn't undo what's set below.
    def saved(left_out):
        return lambda r: "update_settings" in r.url and len(r.request.post_data_json["changes"]["recap"]["without"]) == left_out
    with page.expect_response(saved(left_out=1)):
        source_in_form(page, "iTunes").click()
    expect(adding_up).to_have_text("Plays from Last.fm, ListenBrainz, and Spotify add up. A play that's in more than one of them counts once.")
    with page.expect_response(saved(left_out=0)):
        source_in_form(page, "iTunes").click()
    assert not page.problems, page.problems

    # Beta 3 asked whether the sources record "separate" listening: that's a no.
    page.evaluate("""import("/js/api.js").then(({ call }) => call("update_settings", { changes: { recap: { preset: "all", combine: "separate" } } }))""")
    page = open_page(browser, app[0], today=TODAY)
    page.locator('.nav-item[data-view="setup"]').click()
    expect(page.locator(".adding-up [aria-pressed=true]")).to_have_text("No")
    page.close()


def test_listening_age(page, app, browser):
    """Worked out once, from everything there is: it's there from then on, whatever the recap is about."""
    expect = sync_api.expect
    page.locator('.nav-item[data-view="age"]').click()
    expect(page.locator("#period-chip")).to_be_hidden()
    stage = page.locator(".age-stage")
    expect(stage).to_have_attribute("data-act", "intro")
    page.get_by_role("button", name="Calculate").click()
    expect(stage).to_have_attribute("data-act", "playing")
    page.locator('.age-stage[data-act="done"]').wait_for(timeout=4000)
    age = stage.locator(".age-value").inner_text()
    assert 20 <= int(age) <= 90
    expect(stage.locator(".age-why")).to_have_text(re.compile(
        rf"^You play music from \d{{4}}–\d{{4}} the most\. If you were 18 back then, you'd be {age} now\.$"))
    expect(stage.locator(".age-from")).to_contain_text("iTunes, Last.fm, ListenBrainz, and Spotify")
    expect(stage.locator("[aria-live]")).to_have_text(re.compile(f"^Your listening age is {age}\\."))
    expect(stage.locator(".age-steps")).to_be_hidden()  # folded until asked for
    page.shot("08-age")
    page.get_by_text("How it's calculated").click()
    expect(stage.locator(".age-steps")).to_be_visible()
    page.shot("08-age-how")
    assert not page.problems, page.problems

    page = open_page(browser, app[0], today=TODAY)  # as after closing TunesBack: nothing but what it saved
    page.locator('.nav-item[data-view="setup"]').click()
    page.locator(".recap-form").get_by_role("button", name="This year").click()
    page.locator('.nav-item[data-view="age"]').click()
    stage = page.locator(".age-stage")
    expect(stage).to_have_attribute("data-act", "done")
    expect(stage.locator(".age-value")).to_have_text(age)
    expect(page.get_by_role("button", name="Calculate")).to_have_count(0)

    page.get_by_role("button", name="Replay").click()
    expect(stage).to_have_attribute("data-act", "playing")
    page.locator('.age-stage[data-act="done"]').wait_for(timeout=4000)
    expect(stage.locator(".age-value")).to_have_text(age)
    assert not page.problems, page.problems
    page.close()


def test_choose_the_sources_of_a_recap(page, app):
    """On the Library page: any mix of them, and a word about the ones that don't have the period."""
    expect = sync_api.expect
    page.locator('.nav-item[data-view="setup"]').click()
    choose_dates(page, "2025-01-01", "2025-12-31")
    expect(page.locator(".recap-form .source-row input:checked")).to_have_count(4)
    alert = page.locator(".recap-alert")
    expect(alert).to_contain_text("iTunes library has a single reading")
    expect(alert).to_contain_text("Spotify has nothing from this period")
    expect(source_in_form(page, "Spotify")).to_have_class(re.compile("gap"))
    expect(source_in_form(page, "Last.fm")).not_to_have_class(re.compile("gap"))
    page.wait_for_timeout(400)  # the timeline slides
    page.shot("07-library")

    # Leaving them out settles it. The last one ticked has to stay.
    source_in_form(page, "Spotify").click()
    source_in_form(page, "iTunes").click()
    expect(alert).to_have_text(re.compile(r"^ListenBrainz only has Jun 1 – Dec 31, 2025 of this period\.The rest comes from Last\.fm\."))
    source_in_form(page, "ListenBrainz").click()
    expect(alert).to_have_count(0)
    expect(source_in_form(page, "Last.fm").locator("input")).to_be_disabled()
    page.get_by_role("button", name="Generate recap").click()
    page.locator(".widgets .kpi").first.wait_for()
    chip = page.locator("#period-chip")
    expect(chip).to_have_text("Jan 1, 2025 → Dec 31, 2025")
    expect(chip.locator(".brand-icon")).to_have_count(1)
    expect(chip.locator(".period-gap")).to_have_count(0)
    plays = page.locator(".kpi", has=page.locator(".label", has_text=re.compile("^Plays$", re.I)))
    assert count(plays.locator(".value").inner_text()) == plays_in(listening(info_count(app), START, END), 2025)
    assert not page.problems, page.problems


def test_change_the_recap_from_the_calendar_button(page, app):
    """The same choices without leaving the page you're on."""
    expect = sync_api.expect
    page.locator('.nav-item[data-view="charts"]').click()
    chip, panel = page.locator("#period-chip"), page.locator(".period-panel")
    chip.click()
    expect(panel).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()

    chip.click()
    source_in_form(page, "Spotify").click()
    choose_dates(page, "2024-01-01", "2024-12-31")
    alert = panel.locator(".recap-alert")
    expect(alert).to_contain_text("Last.fm only has Mar 1 – Dec 31, 2024 of this period")
    page.wait_for_timeout(400)  # the timeline slides
    page.shot("07-calendar-button")
    panel.get_by_role("button", name="Update recap").click()
    expect(panel).to_be_hidden()
    expect(chip).to_have_text("Jan 1, 2024 → Dec 31, 2024")
    expect(chip.locator(".brand-icon")).to_have_count(2)
    expect(chip.locator(".period-gap")).to_be_visible()
    expect(page.locator("#view-title")).to_have_text("Top charts")

    # One click to the dates every source has.
    chip.click()
    alert.get_by_role("button", name="Use Mar 1 – Dec 31, 2024").click()
    expect(alert).to_have_count(0)
    expect(page.locator("#date-start")).to_have_value("2024-03-01")
    panel.get_by_role("button", name="Update recap").click()
    expect(chip).to_have_text("Mar 1, 2024 → Dec 31, 2024")
    expect(chip.locator(".period-gap")).to_have_count(0)
    assert not page.problems, page.problems


def test_a_recap_of_one_library(page):
    """Dates it has no readings for can't be recapped; its readings can always be."""
    expect = sync_api.expect
    page.locator('.nav-item[data-view="setup"]').click()
    form = page.locator(".recap-form")
    form.get_by_role("button", name="Last year").click()
    source_in_form(page, "iTunes").click()
    for name in ("Last.fm", "Spotify"):
        source_in_form(page, name).click()
    expect(page.locator(".recap-alert")).to_contain_text("iTunes library has a single reading")
    go = page.get_by_role("button", name="Generate recap")
    expect(go).to_be_disabled()
    form.get_by_role("button", name="Two readings").click()
    expect(page.locator(".recap-alert")).to_have_count(0)
    expect(page.locator("#select-start option")).to_have_text(["The beginning"])
    expect(page.locator("#select-end option")).to_have_count(1)
    go.click()
    page.locator(".widgets .kpi").first.wait_for()
    expect(page.locator("#period-chip")).to_contain_text("All time up to")

    # Everything back in, for the tests that follow.
    page.locator('.nav-item[data-view="setup"]').click()
    for name in ("Last.fm", "ListenBrainz", "Spotify"):
        source_in_form(page, name).click()
    expect(page.locator(".recap-form .source-row input:checked")).to_have_count(4)
    form.get_by_role("button", name="All time").click()
    page.get_by_role("button", name="Generate recap").click()
    page.locator(".widgets .kpi").first.wait_for()
    assert not page.problems, page.problems


def expect_visible(page, title: str) -> None:
    sync_api.expect(page.locator(".widgets .card-title, .widgets .label, .widgets h3", has_text=title).first).to_be_visible()


def info_count(app) -> int:
    """How many listens fake_app made; listening() with the same arguments makes them again."""
    return app[1]["plays"]["unique"]


def test_add_foobar2000_and_a_rockbox_player(page, app):
    _, info = app
    expect = sync_api.expect
    page.locator('.nav-item[data-view="setup"]').click()
    page.get_by_role("button", name="Add source").click()
    for name in ("foobar2000", "Rockbox"):
        page.locator(".oobe-tile", has_text=name).click()
    page.get_by_role("button", name="Continue").click()

    # foobar2000: the browser can't pick files, so type the export's path.
    page.get_by_label("foobar2000 statistics").fill(info["foobar2000"])
    page.get_by_role("button", name="Use this").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    expect(page.locator(".oobe-lead")).to_contain_text(f"4 songs and {info['plays']['foobar2000']} plays")
    page.shot("08-foobar2000")
    page.get_by_role("button", name="Continue").click()

    # Rockbox: found among the connected drives without help.
    expect(page.locator(".oobe-candidate")).to_have_count(1)
    expect(page.locator(".oobe-candidate")).to_contain_text("ipodvideo")
    page.shot("09-rockbox-found")
    page.get_by_role("button", name="Use this player").click()
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    assert count(page.locator(".oobe-lead").inner_text()) == info["plays"]["rockbox"]
    page.get_by_role("button", name="Continue").click()
    expect(page.locator(".oobe-summary li")).to_have_count(2)
    page.get_by_role("button", name="See my stats").click()

    page.locator('.nav-item[data-view="setup"]').click()
    rows = page.locator(".source-row")
    expect(rows.filter(has_text="Rockbox")).to_contain_text(f"{info['plays']['rockbox']} listens")
    expect(rows.filter(has_text="foobar2000")).to_contain_text("Only up to Mar 1, 2023")  # its export is that old
    page.wait_for_load_state("networkidle")
    expect(rows.filter(has_text="Rockbox")).to_be_visible()
    page.shot("10-library")

    page.locator('.nav-item[data-view="services"]').click()
    cards = page.locator(".service-card")
    expect(cards).to_have_count(6)
    rockbox = cards.filter(has_text="Rockbox · ipodvideo")
    assert count(rockbox.locator(".service-stat", has_text="Listens").inner_text()) == info["plays"]["rockbox"]
    foobar = cards.filter(has_text="foobar2000 statistics")
    assert count(foobar.locator(".service-stat", has_text="Plays").inner_text()) == info["plays"]["foobar2000"]
    page.shot("11-services")
    assert not page.problems, page.problems


def test_plugging_in_a_player(page):
    """With no player connected, set-up keeps looking, and moves on by itself when there's one."""
    expect = sync_api.expect
    connected, asked = [], []

    def discover(route):
        asked.append(route.request.post_data_json)
        route.fulfill(json={"candidates": connected})

    page.route("**/api/discover", discover)
    page.evaluate("""async () => (await import("/js/app.js")).state.openSetup({ start: "rockbox", cancellable: true })""")
    heading = page.locator(".oobe-heading")
    expect(heading).to_have_text("Plug in your player")
    expect(page.locator(".oobe-looking")).to_contain_text("Looking for it")
    # A cable goes into an iPod, over and over; without motion it's simply plugged in.
    picture = page.get_by_role("img", name="A cable from this computer going into an iPod")
    expect(picture).to_be_visible()
    moving = "p => p.getAnimations({ subtree: true }).length"
    lit = "p => getComputedStyle(p.querySelector('.plug-lit')).opacity"
    assert picture.evaluate(moving) > 5
    page.emulate_media(reduced_motion="reduce")
    assert picture.evaluate(moving) == 0 and picture.evaluate(lit) == "1"
    page.shot("08b-plug-in-still")
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_timeout(3300)
    page.shot("08b-plug-in")

    # Looking again leaves the page alone: what's typed and opened stays.
    path, help_ = page.get_by_label("Player drive"), page.locator(".oobe-help", has_text="nothing happens?")
    help_.locator("summary").click()
    path.fill("/media/me/IPO")
    before = len(asked)
    page.wait_for_timeout(4500)
    assert len(asked) > before and all(a == {"kind": "rockbox"} for a in asked)
    expect(path).to_have_value("/media/me/IPO")
    expect(help_).to_have_attribute("open", "")

    connected.append({"path": "/media/me/IPOD", "kind": "player", "note": "ipodvideo 4.0", "logs": ["playback"]})
    expect(heading).to_have_text("We found your player")
    expect(page.locator(".oobe-candidate.picked")).to_contain_text("ipodvideo 4.0")
    page.get_by_role("button", name="Close set-up").click()
    before = len(asked)
    page.wait_for_timeout(2500)
    assert len(asked) == before  # it doesn't go on looking behind your back
    page.unroute("**/api/discover")
    assert not page.problems, page.problems


def test_sign_in_to_plex(page, app):
    _, info = app
    expect = sync_api.expect
    page.locator('.nav-item[data-view="services"]').click()
    page.get_by_role("button", name="Connect more…").click()
    page.locator(".oobe-tile", has_text="Plex").click()
    page.get_by_role("button", name="Continue").click()
    page.shot("12-plex")
    with page.context.expect_page() as popup:
        page.get_by_role("button", name="Sign in with Plex").click()
    expect(popup.value.locator("h1")).to_have_text("A pretend Plex sign-in page")
    assert "code=longcode" in popup.value.url
    expect(page.locator(".oobe-heading")).to_have_text("Continue in your browser")
    page.shot("13-plex-waiting")
    popup.value.close()

    # It carries on by itself: there's one server, so nothing to choose.
    page.locator(".oobe-heading", has_text="Got it!").wait_for()
    assert count(page.locator(".oobe-lead").inner_text()) == info["plays"]["plex"]
    expect(page.locator(".oobe-fine")).to_contain_text(f"{info['plays']['plex_counted']} more plays aren't in your recaps")
    page.shot("14-plex-done")
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="See my stats").click()

    page.locator('.nav-item[data-view="services"]').click()
    card = page.locator(".service-card", has_text="Attic")
    assert count(card.locator(".service-stat", has_text="Listens").inner_text()) == info["plays"]["plex"]
    expect(card.locator(".service-undated")).to_contain_text("12 more plays aren't in your recaps")
    card.scroll_into_view_if_needed()
    page.shot("15-plex-service")
    assert not page.problems, page.problems


def test_choose_between_plex_servers(page):
    """The screens for more than one server, and for a sign-in that stopped working."""
    expect = sync_api.expect
    page.route("**/api/plex_servers", lambda route: route.fulfill(json={"servers": [
        {"id": "a", "name": "Attic", "online": False}, {"id": "b", "name": "Cabin", "online": True}]}))
    page.route("**/api/connect_plex", lambda route: route.fulfill(json={"error": f"Asked for {route.request.post_data_json['server']}"}))
    page.evaluate("""async () => (await import("/js/app.js")).state.openSetup({ start: "plex", cancellable: true })""")
    with page.context.expect_page() as popup:
        page.get_by_role("button", name="Sign in with Plex").click()
    popup.value.close()
    expect(page.locator(".oobe-candidate.picked")).to_contain_text("Cabin")  # the one that's on
    page.shot("16-plex-servers")
    page.locator(".oobe-candidate", has_text="Attic").click()
    page.get_by_role("button", name="Use this server").click()
    expect(page.locator(".oobe-result.error")).to_have_text("Asked for a")
    page.unroute("**/api/plex_servers")
    page.unroute("**/api/connect_plex")
    page.get_by_role("button", name="Close set-up").click()
    assert not page.problems, page.problems


def test_connect_apps_that_have_no_tile(page, app):
    """Others: an app it finds, a file from one it has never heard of, and a server two people use."""
    _, info = app
    expect = sync_api.expect
    heading, lead = page.locator(".oobe-heading"), page.locator(".oobe-lead")
    page.locator('.nav-item[data-view="services"]').click()
    before = page.locator(".service-card").count()
    page.get_by_role("button", name="Connect more…").click()
    page.locator(".oobe-tile", has_text="Others").click()
    page.get_by_role("button", name="Continue").click()

    # Strawberry is on this computer, and TunesBack knows how it keeps things.
    expect(page.locator(".oobe-candidate")).to_have_count(1)
    expect(page.locator(".oobe-candidate")).to_contain_text("Strawberry")
    assert page.locator(".oobe-candidate").evaluate_all(LOGOS)[0][1]
    page.shot("17-others-found")
    page.get_by_role("button", name="Use this library").click()
    expect(heading).to_have_text("Got it!")
    expect(lead).to_have_text("6 songs and 28 plays")
    page.shot("18-others-done")

    # An app it doesn't know: it says what it made of the file, and does nothing until told that's right.
    page.get_by_role("button", name="Add another app").click()
    expect(page.locator(".oobe-candidate")).to_have_count(0)  # Strawberry is connected now
    page.shot("19-others-file")
    path, use = page.get_by_label("The app's file"), page.get_by_role("button", name="Use this", exact=True)
    path.fill(info["others"]["elisa"])
    use.click()
    expect(heading).to_have_text("Does this look right?")
    songs = page.locator(".oobe-songs li")
    expect(songs).to_have_count(5)
    expect(songs.first).to_contain_text("Airbag")
    expect(songs.first).to_contain_text("Radiohead · OK Computer")
    expect(songs.first).to_contain_text("12 plays")
    page.shot("20-others-look")
    page.get_by_role("button", name="No, go back").click()
    path.fill(info["spotify"])
    use.click()
    expect(heading).to_have_text("That didn't work")
    path.fill(info["others"]["elisa"])
    use.click()
    page.get_by_role("button", name="Yes, add it").click()
    expect(heading).to_have_text("Got it!")

    page.get_by_role("button", name="Add another app").click()
    path.fill(info["others"]["navidrome"])
    use.click()
    expect(heading).to_have_text("Whose plays are these?")
    page.shot("21-others-people")
    page.get_by_role("button", name="Me 28 plays").click()
    page.get_by_role("button", name="Continue").click()
    expect(heading).to_have_text("Got it!")
    assert count(lead.inner_text()) == 40
    page.get_by_role("button", name="Continue").click()
    expect(page.locator(".oobe-summary li")).to_have_count(3)
    page.get_by_role("button", name="See my stats").click()

    page.locator('.nav-item[data-view="services"]').click()
    cards = page.locator(".service-card")
    expect(cards).to_have_count(before + 3)
    assert count(cards.filter(has_text="Strawberry").locator(".service-stat", has_text="Plays").inner_text()) == 28
    assert count(cards.filter(has_text="Navidrome · Me").locator(".service-stat", has_text="Listens").inner_text()) == 40
    expect(cards.filter(has_text="elisaDatabase.db")).to_contain_text("Up to date")
    cards.filter(has_text="Navidrome").scroll_into_view_if_needed()
    page.shot("22-others-services")
    page.locator('.nav-item[data-view="setup"]').click()
    expect(page.locator(".source-row", has_text="Navidrome · Me")).to_contain_text("40 listens")
    page.shot("23-others-library")
    assert not page.problems, page.problems


def test_a_library_read_many_times(browser, tmp_path):
    """Exports of a few months, and a year they aren't from: said beforehand, with a way out."""
    expect = sync_api.expect
    exports = tmp_path / "exports"
    exports.mkdir()
    for month in range(1, 7):
        write_library(exports / f"{month}.xml", [track(1, "Airbag", plays=10 * month)], datetime(2024, month, 15))
    home = tmp_path / "home"
    home.mkdir()
    with running(home, "--exports", str(exports)) as (url, _):
        page = open_page(browser, url)
        expect(page.locator("#period-chip")).to_have_text("Jan 15, 2024 → Jun 15, 2024")
        page.locator('.nav-item[data-view="setup"]').click()
        page.locator("#select-start").select_option(index=2)
        page.locator("#select-end").select_option(index=3)
        expect(page.locator(".source-row")).to_contain_text("Feb 15 – Apr 15, 2024")
        page.locator(".recap-form").get_by_role("button", name="Last year").click()
        expect(page.locator(".recap-alert")).to_contain_text("has nothing from this period. Its readings are from Jan 15 – Jun 15, 2024.")
        expect(page.get_by_role("button", name="Generate recap")).to_be_disabled()
        page.get_by_role("button", name="Use Jan 15 – Jun 15, 2024").click()
        expect(page.locator(".recap-alert")).to_have_count(0)
        expect(page.locator(".source-row")).to_contain_text("Jan 15 – Jun 15, 2024")
        page.get_by_role("button", name="Generate recap").click()
        expect(page.locator(".kpi", has_text="New plays").locator(".value")).to_have_text("50")
        assert not page.problems, page.problems
        page.context.close()


@pytest.mark.parametrize("until, says", [
    ((12, 31), "counts what you played Nov 1, {0} – Dec 31, {1}, which is more than this period."),
    ((10, 1), "counts what you played Nov 1, {0} – Oct 1, {1}, not exactly this period."),
])
def test_plays_from_outside_the_period_are_marked(browser, tmp_path, until, says):
    """A library read in November and then not until the year was over: part of its line isn't of that year."""
    expect = sync_api.expect
    year = datetime.now().year - 1
    exports, home = tmp_path / "exports", tmp_path / "home"
    exports.mkdir()
    home.mkdir()
    write_library(exports / "1.xml", [track(1, "Airbag", plays=10)], datetime(year - 1, 11, 1))
    write_library(exports / "2.xml", [track(1, "Airbag", plays=30)], datetime(year, *until))
    with running(home, "--exports", str(exports)) as (url, _):
        page = open_page(browser, url)
        page.locator('.nav-item[data-view="setup"]').click()
        page.locator(".recap-form").get_by_role("button", name="Last year").click()
        expect(page.locator(".recap-alert")).to_contain_text(says.format(year - 1, year))
        page.wait_for_timeout(400)  # the timeline slides
        outside = page.locator(".tl-extra:visible")
        expect(outside).to_have_count(1)
        line, mark, period = (page.locator(part).bounding_box() for part in (".tl-uses", ".tl-extra:visible", ".tl-band"))
        assert mark["x"] == pytest.approx(line["x"], abs=1)
        assert mark["x"] + mark["width"] == pytest.approx(period["x"], abs=1)
        # At the smallest size of the window, the dates still fit: here and in the calendar button's panel.
        page.set_viewport_size({"width": 980, "height": 660})
        fits = "e => e.scrollWidth <= e.clientWidth"
        assert page.locator(".source-text small").evaluate(fits)
        page.locator('.nav-item[data-view="overview"]').click()
        page.locator("#period-chip").click()
        expect(page.locator("#period-panel .source-row")).to_contain_text(f"Nov 1, {year - 1}")
        assert page.locator("#period-panel .source-text small").evaluate(fits)
        # Dates the library does have, to the day: nothing is outside.
        page.get_by_role("button", name=f"Use Nov 1, {year - 1}").click()
        expect(page.locator(".recap-alert")).to_have_count(0)
        expect(outside).to_have_count(0)
        assert not page.problems, page.problems
        page.context.close()


def test_a_library_that_isnt_where_it_was(browser, tmp_path):
    expect = sync_api.expect
    exports, home, moved = tmp_path / "exports", tmp_path / "home", tmp_path / "moved"
    exports.mkdir()
    home.mkdir()
    for month in (3, 4):
        write_library(exports / f"{month}.xml", [track(1, "Airbag", plays=10 * month)], datetime(2024, month, 15))
    with running(home, "--exports", str(exports)) as (url, _):
        exports.rename(moved)
        page = open_page(browser, url)
        page.locator('.nav-item[data-view="services"]').click()
        problem = page.locator(".service-error")
        expect(problem).to_contain_text(f"Can't reach {exports}")
        page.shot("services-choose-again")
        page.route("**/api/pick_folder", lambda route: route.fulfill(json={"path": str(moved)}))
        problem.get_by_role("button", name="Choose again").click()
        expect(page.locator(".status-pill")).to_have_text("Up to date")
        expect(page.locator(".service-name .muted")).to_have_text(str(moved))
        expect(page.locator(".service-stat", has_text="Readings").locator("b")).to_have_text("2")
        assert not page.problems, page.problems
        page.context.close()


# Whether the card of the #1 song shows its cover (the first of fake_app's), or it doesn't.
COVER_ON_CARD = """(there) => {
    const card = document.querySelector('img[alt="#1 song card"]');
    if (!card?.naturalWidth || card.closest(".loading, .updating")) return false;
    const canvas = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d");
    canvas.drawImage(card, card.naturalWidth / 2, card.naturalHeight * 0.4, 1, 1, 0, 0, 1, 1);
    const [r, g, b] = canvas.getImageData(0, 0, 1, 1).data;
    return there === (Math.abs(r - 204) + Math.abs(g - 128) + Math.abs(b - 51) < 60);
}"""


def test_the_flatpak_signs_in_to_a_nas_itself(browser, tmp_path):
    expect = sync_api.expect
    with running(tmp_path, "--nas-flatpak") as (url, info):
        locked = Path(info["locked"])
        locked.touch()  # nowhere to keep the password at first
        page = open_page(browser, url)
        notice, dialog, toast = page.locator("#notice"), page.locator("#message-dialog"), page.locator(".toast", has_text="is connected")
        expect(notice).to_contain_text("Your songs are on HomeNAS")
        page.locator('.nav-item[data-view="services"]').click()
        problem = page.locator(".service-error")
        expect(problem).to_contain_text("“Exports” is on homenas.local, which isn't connected.")
        page.shot("nas-flatpak-1-services")

        # From the library's card: a wrong password first, then the right one. It's one computer: the songs are there too.
        problem.get_by_role("button", name="Connect").click()
        expect(dialog.locator("h2")).to_have_text("Connect to homenas.local")
        name, password = dialog.get_by_label("User name on homenas.local"), dialog.get_by_label("Password on homenas.local")
        name.fill(USER)
        name.press("Enter")
        expect(password).to_be_focused()
        password.fill("wrong")
        page.shot("nas-flatpak-2-sign-in")
        password.press("Enter")
        expect(dialog.locator(".oobe-result.error")).to_have_text("homenas.local doesn't accept that user name and password.")
        page.shot("nas-flatpak-3-wrong")
        password.fill("secret")
        dialog.get_by_role("button", name="Sign in").click()
        expect(toast).to_contain_text("homenas.local is connected. Your password store isn't open, so TunesBack will ask again next time.")
        page.shot("nas-flatpak-4-not-kept")
        expect(dialog).to_be_hidden()
        expect(problem).to_have_count(0)
        expect(notice).to_be_hidden()
        expect(page.locator(".service-name .muted")).to_have_text("smb://homenas.local/My Music/Exports")
        expect(page.locator(".service-stat", has_text="Readings").locator("b")).to_have_text("1")
        page.locator('.nav-item[data-view="overview"]').click()
        expect(page.locator(".art.loaded").first).to_be_visible()
        page.shot("nas-flatpak-5-covers")
        page.locator('.nav-item[data-view="wrapped"]').click()
        page.wait_for_function(COVER_ON_CARD, arg=True)

        # Removing the library signs out. Added again without connecting, no page has covers and the reminder says why.
        page.locator('.nav-item[data-view="services"]').click()
        page.get_by_role("button", name="Remove").click()
        page.locator("dialog[open]").get_by_role("button", name="Remove").click()
        page.get_by_role("button", name="Get started").click()
        page.get_by_role("button", name="Continue").click()
        page.locator(".oobe-option", has_text="On a network drive").click()
        page.locator("#oobe-root").fill(str(Path(info["home"]) / "NAS" / "My Music" / "Exports"))
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Use this library").click()
        page.locator(".oobe-heading", has_text="Got it!").wait_for()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Skip for now").click()
        expect(page.locator(".oobe-heading")).to_have_text("Your songs are on HomeNAS")
        page.get_by_role("button", name="Skip for now").click()
        page.get_by_role("button", name="See my stats").click()
        expect(notice).to_be_visible()
        expect(notice).to_contain_text("Your songs are on HomeNAS, which isn't connected")
        expect(page.locator(".art").first).to_be_visible()
        expect(page.locator(".art.loaded")).to_have_count(0)
        page.shot("nas-flatpak-6-signed-out")
        page.locator('.nav-item[data-view="wrapped"]').click()
        page.wait_for_function(COVER_ON_CARD, arg=False)
        notice.get_by_role("button", name="Connect").click()
        dialog.get_by_label("User name on HomeNAS").fill(USER)
        dialog.get_by_label("Password on HomeNAS").fill("secret")
        dialog.get_by_role("button", name="Sign in").click()
        page.wait_for_function(COVER_ON_CARD, arg=True)
        page.shot("nas-flatpak-7-cards")

        # From the reminder, after starting over: that signs out.
        locked.unlink()
        for action, args in (("reset_all", "{}"), ("update_settings", '{"changes": {"setup_done": true}}')):
            page.evaluate("""([action, body]) => fetch(`/api/${action}`, {method: "POST", body, headers: {"Content-Type": "application/json",
                "X-TunesBack-Token": document.querySelector("meta[name=tunesback-token]").content}})""", [action, args])
        page.reload()
        notice.get_by_role("button", name="Connect").click()
        dialog.get_by_label("User name on HomeNAS").fill(USER)
        dialog.get_by_label("Password on HomeNAS").fill("secret")
        dialog.get_by_role("button", name="Sign in").click()
        expect(toast).to_have_text("HomeNAS is connected")
        expect(notice).to_be_hidden()
        assert not page.problems, page.problems
        page.context.close()


def test_songs_on_a_nas_that_isnt_connected(browser, tmp_path):
    expect = sync_api.expect
    with running(tmp_path, "--nas") as (url, info):
        page = open_page(browser, url)
        page.get_by_role("button", name="Get started").click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Use this library").click()
        page.locator(".oobe-heading", has_text="Got it!").wait_for()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Skip for now").click()

        # The last step of set-up: a wrong name first, then the right one.
        expect(page.locator(".oobe-heading")).to_have_text("Your songs are on HomeNAS")
        page.shot("nas-1-connect")
        page.get_by_role("button", name="Connect").click()
        page.get_by_label("User name on HomeNAS").fill("nobody")
        page.shot("nas-2-user")
        page.get_by_role("button", name="Sign in").click()
        page.shot("nas-3-sign-in")
        page.get_by_role("button", name="I've signed in").click()
        expect(page.locator(".oobe-result.error")).to_have_text("HomeNAS still isn't connected.")
        page.get_by_label("User name on HomeNAS").fill(USER)
        page.shot("nas-4-again")
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("button", name="I've signed in").click()
        page.get_by_role("button", name="See my stats").click()
        expect(page.locator(".art.loaded").first).to_be_visible()
        assert page.locator("#notice").is_hidden()

        # The next start, without the drive: a reminder. KDE still knows the password, so it's one press.
        Path(info["mounts"]).write_text("")
        page.reload()
        notice = page.locator("#notice")
        expect(notice).to_contain_text("Your songs are on HomeNAS, which isn't connected")
        page.shot("nas-5-reminder")
        notice.get_by_role("button", name="Connect").click()
        expect(page.locator(".toast")).to_contain_text("HomeNAS is connected")
        expect(notice).to_be_hidden()

        # With steps left for you, the reminder shows them in a dialog.
        Path(info["mounts"]).write_text("")
        page.evaluate("""() => fetch("/api/update_settings", {method: "POST", body: '{"changes": {"share_users": {}}}', headers: {
            "Content-Type": "application/json", "X-TunesBack-Token": document.querySelector("meta[name=tunesback-token]").content}})""")
        page.reload()
        notice.get_by_role("button", name="Connect").click()
        dialog = page.locator("#message-dialog")
        expect(dialog.locator("h2")).to_have_text("Your songs are on HomeNAS")
        page.shot("nas-6-dialog")
        dialog.get_by_role("button", name="Not now").click()
        expect(notice).to_be_visible()
        notice.get_by_role("button", name="Connect").click()
        dialog.get_by_label("User name on HomeNAS").fill(USER)
        page.keyboard.press("Enter")
        expect(page.locator(".toast")).to_contain_text("HomeNAS is connected")
        expect(dialog).to_be_hidden()
        expect(notice).to_be_hidden()

        # Closed, it stays away until the next start.
        Path(info["mounts"]).write_text("")
        page.reload()
        notice.get_by_role("button", name="Close").click()
        page.locator('.nav-item[data-view="services"]').click()
        expect(notice).to_be_hidden()

        # Adding an account doesn't bring it up again: only a library has songs on a drive.
        page.get_by_role("button", name="Connect more…").click()
        setup = page.locator("#onboarding")
        setup.locator(".oobe-tile", has_text="Last.fm").click()
        setup.get_by_role("button", name="Continue").click()
        page.locator("#oobe-lastfm-user").fill(USER)
        setup.get_by_role("button", name="Connect").click()
        setup.get_by_role("button", name="Continue").click()
        expect(setup.locator(".oobe-title")).to_have_text("You're all set")
        with page.expect_response("**/api/analyze"):
            setup.get_by_role("button", name="See my stats").click()
        expect(setup).to_be_hidden()
        page.wait_for_timeout(500)
        expect(notice).to_be_hidden()
        assert not page.problems, page.problems
