"""The README's pictures: TunesBack's own windows and Wrapped cards, with the demo library.

    python packaging/demo/readme_pictures.py DEMO_DIR OUT_DIR [--chromium PATH]

DEMO_DIR comes from build_demo.py. Runs TunesBack with it in a throwaway home, photographs the
pages in light and dark (with the title bar TunesBack draws on Windows and Linux), and sets them
on a backdrop. Writes OUT_DIR/<name>-<light|dark>.webp, at twice the size they're shown.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))

from screenshots import free_port, seed  # noqa: E402

# An Overview that fills the window exactly: three groups of four cells, four rows of Medium tiles.
TILES = [("listening-time", "M"), ("plays", "M"), ("top-albums", "XL"), ("top-artist", "L"),
         ("top-artists", "XL"), ("top-song", "L"), ("genres", "L"), ("time-of-day", "L"),
         ("new-finds", "M"), ("streak", "M"), ("decades", "L"), ("age", "L")]
WINDOW = {"platform": "linux", "custom_title_bar": True, "maximized": False, "menu": "html", "menu_spec": [], "seq": 1}
SIZES = {"overview": (1218, 792), "charts": (1030, 800), "age": (1030, 800)}  # the last two with the sidebar hidden
CARDS = [("top_artists", "billboard", "poster"), ("top_albums", "grid", "sunset"), ("top_song", "vinyl", "midnight"),
         ("summary", "classic", "cover"), ("genres", "bars", "mint")]

OPEN = """(view) => document.querySelector(`.nav-item[data-view="${view}"]`).click()"""  # also while it's hidden

STYLE = """
* { box-sizing: border-box; margin: 0; }
html, body { background: transparent; }
#picture { position: relative; overflow: hidden; border-radius: 20px; }
.light { background:
    radial-gradient(60% 70% at 4% 0%, #ffd3dc 0%, transparent 70%), radial-gradient(60% 80% at 100% 10%, #dcd5ff 0%, transparent 70%),
    radial-gradient(70% 70% at 60% 110%, #ffe3cf 0%, transparent 70%), #f6f2f8; }
.dark { background:
    radial-gradient(60% 70% at 4% 0%, #5b1f35 0%, transparent 70%), radial-gradient(60% 80% at 100% 10%, #33286b 0%, transparent 70%),
    radial-gradient(70% 70% at 60% 110%, #43221f 0%, transparent 70%), #15121c; }
img { display: block; position: absolute; }
.window { border-radius: 12px; box-shadow: 0 0 0 1px rgba(20, 10, 40, .10), 0 30px 70px -12px rgba(40, 20, 70, .38), 0 8px 22px rgba(40, 20, 70, .14); }
.dark .window { box-shadow: 0 0 0 1px rgba(255, 255, 255, .11), 0 34px 80px -10px rgba(0, 0, 0, .75); }
.card { border-radius: 16px; box-shadow: 0 0 0 1px rgba(20, 10, 40, .06), 0 22px 46px -10px rgba(40, 20, 70, .42); }
.dark .card { box-shadow: 0 0 0 1px rgba(255, 255, 255, .08), 0 24px 54px -8px rgba(0, 0, 0, .8); }
"""


def picture(size: tuple[int, int], theme: str, images: list[dict]) -> str:
    """A page with images ({src, x, y, width, kind}) on a backdrop."""
    tags = "".join(f'<img class="{i["kind"]}" src="{i["src"]}" style="left:{i["x"]}px;top:{i["y"]}px;width:{i["width"]}px">'
                   for i in images)
    return f'<style>{STYLE}</style><div id="picture" class="{theme}" style="width:{size[0]}px;height:{size[1]}px">{tags}</div>'


def compositions(theme: str) -> dict[str, tuple[tuple[int, int], list[dict]]]:
    def window(name, x, y, width):
        return {"kind": "window", "src": f"{name}-{theme}.png", "x": x, "y": y, "width": width}

    width, gap = 208, 20
    left = (1200 - len(CARDS) * width - (len(CARDS) - 1) * gap) / 2
    cards = [{"kind": "card", "src": f"card-{n}.jpg", "x": left + n * (width + gap), "y": 44 if n % 2 else 72, "width": width}
             for n in range(len(CARDS))]
    return {
        "overview": ((1200, 806), [window("overview", 48, 44, 1104)]),
        "charts": ((800, 560), [window("charts", 36, 36, 728)]),
        "age": ((800, 560), [window("age", 36, 36, 728)]),
        "wrapped": ((1200, 486), cards),
    }


async def photograph(url: str, work: Path, chromium: str | None) -> None:
    """Each page in light and dark, and the cards, as PNGs in `work`."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=chromium) if chromium else await p.chromium.launch()
        context = await browser.new_context(viewport={"width": SIZES["overview"][0], "height": SIZES["overview"][1]}, device_scale_factor=2, color_scheme="light", reduced_motion="reduce")
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        async def in_a_window(route):
            response = await route.fetch()
            await route.fulfill(response=response, json={**await response.json(), "window": WINDOW})

        await page.route("**/api/state", in_a_window)
        await page.goto(url)
        await page.wait_for_selector(".widgets .kpi", timeout=60_000)
        for view, ready in (("overview", ".widgets .kpi"), ("charts", "#content .art"), ("age", "#content")):
            await page.evaluate(OPEN, view)
            await page.wait_for_selector(ready)
            if view == "charts":
                await page.click(".titlebar-sidebar")
            width, height = SIZES[view]
            await page.set_viewport_size({"width": width, "height": height})
            await page.mouse.move(0, height - 1)
            for theme in ("light", "dark"):
                await page.emulate_media(color_scheme=theme, reduced_motion="reduce")
                await page.wait_for_load_state("networkidle")
                await page.wait_for_timeout(1500)  # covers fade in
                await page.screenshot(path=str(work / f"{view}-{theme}.png"))
        # The cards as the app saves them.
        await page.evaluate(OPEN, "wrapped")
        loaded = "[...document.querySelectorAll('.card-tile img')].find((i) => i.naturalWidth)?.src"
        address = await (await page.wait_for_function(loaded, timeout=60_000)).json_value()
        for n, (card, layout, theme) in enumerate(CARDS):
            response = await context.request.get(card_address(address, card, layout, theme))
            (work / f"card-{n}.jpg").write_bytes(await response.body())
        if errors:
            raise SystemExit(f"The page had errors: {errors}")

        for theme in ("light", "dark"):
            for name, (size, images) in compositions(theme).items():
                (work / f"{name}-{theme}.html").write_text(picture(size, theme, images), encoding="utf-8")
                await page.goto((work / f"{name}-{theme}.html").as_uri())
                await page.set_viewport_size({"width": size[0], "height": size[1]})
                await page.locator("#picture").screenshot(path=str(work / f"picture-{name}-{theme}.png"), omit_background=True)
        await browser.close()


def card_address(example: str, card: str, layout: str, theme: str) -> str:
    """A card's address at full size, made from the address of one on the page."""
    start, _, rest = example.partition("/api/card/")
    return f"{start}/api/card/{card}/{layout}/{theme}/story/full.jpg?{rest.partition('?')[2]}"


def main() -> None:
    from PIL import Image

    parser = argparse.ArgumentParser()
    parser.add_argument("demo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--chromium", help="a Chromium to use instead of Playwright's own")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
        own = {"HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "XDG_CACHE_HOME": f"{home}/.cache", "XDG_DATA_HOME": f"{home}/.local"}
        real = dict(os.environ)
        os.environ.update(own)
        seed(args.demo.resolve())
        settings = Path(home, ".config", "TunesBack", "settings.json")
        settings.write_text(json.dumps({**json.loads(settings.read_text()), "title_bar_menu": False,
                                        "overview_tiles": [{"id": i, "size": s} for i, s in TILES]}))
        os.environ.clear()
        os.environ.update(real)
        port = free_port()
        server = subprocess.Popen([sys.executable, "-m", "tunesback", "--browser", "--no-open", "--port", str(port)],
                                  cwd=ROOT, env={**real, **own})
        try:
            url = f"http://127.0.0.1:{port}/"
            for _ in range(120):
                try:
                    urllib.request.urlopen(url, timeout=1)
                    break
                except OSError:
                    time.sleep(0.25)
            asyncio.run(photograph(url, Path(work), args.chromium))
        finally:
            server.terminate()
            server.wait(10)
        for file in sorted(Path(work).glob("picture-*.png")):
            out = args.out / f"{file.stem.removeprefix('picture-')}.webp"
            Image.open(file).save(out, "WEBP", quality=90, method=6)
            print(out.name, f"{out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
