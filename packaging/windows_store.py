"""Pack the Windows build for the Microsoft Store.

    python packaging/windows_store.py dist/TunesBack TunesBack.msix      (on Windows, with its SDK)

Upload the package in Partner Center. It isn't signed: Microsoft does that once it has checked the
app, and until then Windows installs it nowhere, so it isn't among the downloads on GitHub.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from make_icons import SOURCE, padded

ROOT = Path(__file__).resolve().parent.parent

# From Partner Center, under "View product identity". A package with anything else is turned down.
NAME = "mooseses.TunesBack"
PUBLISHER = "CN=753027AD-4532-4CD9-8CA2-606C88F5A8B7"
PUBLISHER_NAME = "mooseses"

# runFullTrust: TunesBack is an ordinary desktop app, which reads the music libraries of other apps.
MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:uap10="http://schemas.microsoft.com/appx/manifest/uap/windows10/10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap uap10 rescap">
  <Identity Name="{name}" Publisher="{publisher}" Version="{version}" ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>TunesBack</DisplayName>
    <PublisherDisplayName>{publisher_name}</PublisherDisplayName>
    <Logo>Images\\StoreLogo.png</Logo>
  </Properties>
  <Resources><Resource Language="en-us" /></Resources>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Capabilities><rescap:Capability Name="runFullTrust" /></Capabilities>
  <Applications>
    <Application Id="TunesBack" Executable="tunesback.exe"
      uap10:RuntimeBehavior="packagedClassicApp" uap10:TrustLevel="mediumIL">
      <uap:VisualElements DisplayName="TunesBack" Description="A year in review from your own music library and listening history"
        BackgroundColor="transparent" Square150x150Logo="Images\\Square150x150Logo.png" Square44x44Logo="Images\\Square44x44Logo.png" />
    </Application>
  </Applications>
</Package>
"""


def manifest(version: str) -> str:
    return MANIFEST.format(name=NAME, publisher=PUBLISHER, publisher_name=PUBLISHER_NAME, version=version)


def draw_images(folder: Path) -> None:
    """The icon in the sizes Windows asks for, which it finds by their names."""
    folder.mkdir(parents=True)
    source = Image.open(SOURCE).convert("RGBA")

    def draw(name: str, size: int, share: float) -> None:
        body = round(size * share)
        body += (size - body) % 2  # the same margin on both sides
        padded(source, size, body, shadow=False).save(folder / f"{name}.png")

    for scale in (100, 200):
        draw(f"StoreLogo.scale-{scale}", 50 * scale // 100, 0.9)
        draw(f"Square150x150Logo.scale-{scale}", 150 * scale // 100, 0.66)  # a tile, with its name below
        draw(f"Square44x44Logo.scale-{scale}", 44 * scale // 100, 0.9)
    for size in (16, 24, 32, 48, 256):
        # "Unplated": without the coloured square Windows otherwise puts behind it, in dark and light.
        for form in ("", "_altform-unplated", "_altform-lightunplated"):
            draw(f"Square44x44Logo.targetsize-{size}{form}", size, 0.9)


def _sdk() -> Path:
    found = sorted(Path(r"C:\Program Files (x86)\Windows Kits\10\bin").glob("10.*/x64/makeappx.exe"))
    if not found:
        sys.exit("The Windows SDK isn't installed (makeappx.exe).")
    return found[-1].parent


def pack(app: Path, package: Path, version: str) -> None:
    def run(tool: str, *args) -> None:
        done = subprocess.run([str(_sdk() / tool), *map(str, args)], capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"{tool} failed:\n{done.stdout}{done.stderr}")

    with tempfile.TemporaryDirectory() as work:
        content, resources, config = Path(work, "content"), Path(work, "resources"), Path(work, "priconfig.xml")
        # The index of the pictures' sizes, made from a folder with nothing else in it.
        draw_images(resources / "Images")
        (resources / "AppxManifest.xml").write_text(manifest(version), encoding="utf-8")
        run("makepri.exe", "createconfig", "/cf", config, "/dq", "en-us", "/o")
        # One index for everything, rather than a package for each size.
        config.write_text(re.sub(r"<packaging>.*?</packaging>", "", config.read_text(encoding="utf-8-sig"), flags=re.S), encoding="utf-8")
        run("makepri.exe", "new", "/pr", resources, "/cf", config, "/of", resources / "resources.pri", "/o")

        shutil.copytree(app, content)
        shutil.copytree(resources, content, dirs_exist_ok=True)
        package.parent.mkdir(parents=True, exist_ok=True)
        run("makeappx.exe", "pack", "/d", content, "/p", package, "/o")
    print(f"{package} ({package.stat().st_size / 1e6:.1f} MB), version {version}")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    from tunesback import __version__
    from tunesback.version import spellings

    pack(Path(sys.argv[1]), Path(sys.argv[2]), spellings(__version__)["store"])
