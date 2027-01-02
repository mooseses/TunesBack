"""The app details that Linux software catalogs show (packaging/smoke/appimage.sh checks the finished AppImage)."""
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DETAILS = ROOT / "packaging" / "linux" / "io.github.mooseses.tunesback.metainfo.xml"
PUBLISHED = "https://raw.githubusercontent.com/mooseses/TunesBack/main/"


def test_the_screenshot_is_a_picture_in_this_repository():
    """Catalogs load it from its address, so a moved or renamed file would leave a hole in TunesBack's page."""
    screenshots = ET.parse(DETAILS).getroot().findall("screenshots/screenshot")
    assert [s.get("type") for s in screenshots].count("default") == 1
    for screenshot in screenshots:
        image = screenshot.find("image")
        assert image.text.startswith(PUBLISHED)
        with Image.open(ROOT / image.text.removeprefix(PUBLISHED)) as picture:
            assert picture.format == "PNG"
            assert picture.size == (int(image.get("width")), int(image.get("height")))
        assert screenshot.findtext("caption")
