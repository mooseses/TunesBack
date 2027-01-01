"""The package for the Microsoft Store, as far as that can be checked without Windows (packaging/smoke/windows_store.ps1 does the rest)."""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import windows_store as store  # noqa: E402

NS = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
      "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10"}


def test_the_manifest_has_the_identity_the_store_gave_tunesback():
    """Partner Center turns down a package if any of these differ, even in upper and lower case."""
    root = ET.fromstring(store.manifest("2.0.1.0"))
    identity = root.find("m:Identity", NS)
    assert identity.attrib == {"Name": "mooseses.TunesBack", "Publisher": "CN=753027AD-4532-4CD9-8CA2-606C88F5A8B7",
                               "Version": "2.0.1.0", "ProcessorArchitecture": "x64"}
    assert root.find("m:Properties/m:DisplayName", NS).text == "TunesBack"
    assert root.find("m:Properties/m:PublisherDisplayName", NS).text == "mooseses"


@pytest.fixture(scope="module")
def images(tmp_path_factory):
    folder = tmp_path_factory.mktemp("store") / "Images"
    store.draw_images(folder)
    return folder


def test_every_picture_the_manifest_names_is_there(images):
    root = ET.fromstring(store.manifest("2.0.1.0"))
    look = root.find("m:Applications/m:Application/uap:VisualElements", NS)
    named = [root.find("m:Properties/m:Logo", NS).text, look.get("Square150x150Logo"), look.get("Square44x44Logo")]
    for name in named:
        assert list(images.glob(Path(name.replace("\\", "/")).stem + ".scale-100.png")), name


def test_pictures_have_the_sizes_their_names_say(images):
    sizes = {"StoreLogo.scale-100": 50, "StoreLogo.scale-200": 100, "Square150x150Logo.scale-200": 300, "Square44x44Logo.scale-200": 88,
             "Square44x44Logo.targetsize-32": 32, "Square44x44Logo.targetsize-256_altform-unplated": 256}
    for name, size in sizes.items():
        assert Image.open(images / f"{name}.png").size == (size, size), name
