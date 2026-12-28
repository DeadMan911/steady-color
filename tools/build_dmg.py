#!/usr/bin/env python3
"""Package the built .app into a SteadyTakes-style branded DMG + zip.

The finished ``SteadyColor.app.dmg`` lands in ``tools/builds/v<version>/``
next to the .app, the zip and ``SHA256SUMS.txt`` (recomputed for zip + dmg).

Layout follows SteadyTakes Build 204 / D57 (same as SteadyCard 1.0.1):
- branded dark graphite background (``tools/dmg_background*.png``, generated
  by ``tools/make_dmg_background.py``) filling a 900x680 Finder window with
  no scrollbar; icons 160 pt, text 15 pt;
- ``SteadyColor.app`` at {230, 260}, ``Applications`` symlink at {670, 260},
  bilingual guide ``УСТАНОВКА-INSTALL.html`` below at {450, 500};
- writable UDRW image → Finder AppleScript layout (``.DS_Store``) → UDZO.

Prerequisite: ``tools/build_app.py`` has produced ``SteadyColor.app``.
Usage: .venv/bin/python tools/build_dmg.py
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "tools" / "dmg_install_guide.html"
GUIDE_NAME = "УСТАНОВКА-INSTALL.html"
BACKGROUND_1X = ROOT / "tools" / "dmg_background.png"
BACKGROUND_2X = ROOT / "tools" / "dmg_background@2x.png"

# SteadyTakes Build 204 installer layout (D57).
WINDOW_BOUNDS = (100, 100, 1000, 780)  # 900x680 content, no scrollbar
ICON_SIZE = 160
TEXT_SIZE = 15
APP_POSITION = (230, 260)
APPLICATIONS_POSITION = (670, 260)
GUIDE_POSITION = (450, 500)


def version() -> str:
    text = (ROOT / "src" / "steadycolor" / "app" / "version.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=")[1].strip().strip('"').strip("'")
    raise RuntimeError("version not found")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _applescript_quote(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def finder_layout_script(disk_name: str) -> str:
    """AppleScript that applies the branded Finder layout to ``disk_name``."""
    disk = _applescript_quote(disk_name)
    app = _applescript_quote("SteadyColor.app")
    guide = _applescript_quote(GUIDE_NAME)
    left, top, right, bottom = WINDOW_BOUNDS
    ax, ay = APP_POSITION
    ix, iy = APPLICATIONS_POSITION
    gx, gy = GUIDE_POSITION
    return f"""tell application "Finder"
  tell disk "{disk}"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set pathbar visible of container window to false
    set the bounds of container window to {{{left}, {top}, {right}, {bottom}}}
    set viewOptions to the icon view options of container window
    set arrangement of viewOptions to not arranged
    set icon size of viewOptions to {ICON_SIZE}
    set text size of viewOptions to {TEXT_SIZE}
    set background picture of viewOptions to file ".background:background.png"
    set position of item "{app}" of container window to {{{ax}, {ay}}}
    set position of item "Applications" of container window to {{{ix}, {iy}}}
    set position of item "{guide}" of container window to {{{gx}, {gy}}}
    update without registering applications
    delay 1
    close
  end tell
end tell
"""


def parse_mount(attach_output: str) -> str | None:
    """Last ``/Volumes/...`` mount point in ``hdiutil attach`` output."""
    mount = None
    for line in attach_output.splitlines():
        if "/Volumes/" in line:
            mount = line[line.index("/Volumes/") :].strip()
    return mount or None


def _detach(mount: str) -> None:
    subprocess.run(["hdiutil", "detach", mount, "-force"], capture_output=True, check=False)


def main(argv: list[str] | None = None) -> int:
    _ = list(sys.argv[1:] if argv is None else argv)
    ver = version()
    builds = ROOT / "tools" / "builds" / f"v{ver}"
    app = builds / "SteadyColor.app"
    if not app.is_dir():
        print(f"нет сборки: {app} — сначала tools/build_app.py", file=sys.stderr)
        return 1
    for asset in (BACKGROUND_1X, BACKGROUND_2X, GUIDE):
        if not asset.is_file():
            print(f"нет ассета установщика: {asset}", file=sys.stderr)
            return 1
    volume_name = f"SteadyColor for Resolve {ver}"
    dmg_out = builds / "SteadyColor.app.dmg"
    zip_out = builds / "SteadyColor.app.zip"

    # An already-mounted image with the same volume name would make Finder lay
    # out the wrong disk (SteadyTakes b210 lesson) — use only our actual mount.
    mounted = Path("/Volumes") / volume_name
    if mounted.exists():
        _detach(str(mounted))

    stage = Path(tempfile.mkdtemp(prefix=f"steadycolor-dmg-{ver}-"))
    rw_dir = Path(tempfile.mkdtemp(prefix="steadycolor-dmg-rw-"))
    rw_dmg = rw_dir / "installer-rw.dmg"
    out_tmp = rw_dir / "installer-udzo.dmg"
    mount_point: str | None = None
    try:
        shutil.copytree(app, stage / "SteadyColor.app", symlinks=True)
        (stage / "Applications").symlink_to("/Applications")
        html = GUIDE.read_text(encoding="utf-8").replace("{version}", ver)
        (stage / GUIDE_NAME).write_text(html, encoding="utf-8")
        bg_dir = stage / ".background"
        bg_dir.mkdir()
        shutil.copyfile(BACKGROUND_1X, bg_dir / "background.png")
        shutil.copyfile(BACKGROUND_2X, bg_dir / "background@2x.png")

        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                volume_name,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDRW",
                "-quiet",
                str(rw_dmg),
            ],
            check=True,
        )
        attach = subprocess.run(
            ["hdiutil", "attach", "-readwrite", "-noverify", "-noautoopen", str(rw_dmg)],
            capture_output=True,
            text=True,
            check=True,
        )
        mount_point = parse_mount(attach.stdout)
        if mount_point is None or not Path(mount_point).is_dir():
            print("не удалось смонтировать временный DMG", file=sys.stderr)
            print(attach.stdout, file=sys.stderr)
            return 1
        disk_name = Path(mount_point).name
        if shutil.which("osascript"):
            result = subprocess.run(
                ["osascript", "-e", finder_layout_script(disk_name)],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                print(
                    "warning: Finder DMG layout was not applied; using plain layout: "
                    f"{result.stderr.strip()}",
                    file=sys.stderr,
                )
            subprocess.run(["sync"], check=False)
        if not (Path(mount_point) / ".DS_Store").is_file():
            print(
                f"warning: Finder layout (.DS_Store) missing on {mount_point} — rebuild the DMG",
                file=sys.stderr,
            )
    finally:
        if mount_point is not None:
            _detach(mount_point)
        shutil.rmtree(stage, ignore_errors=True)

    try:
        subprocess.run(
            [
                "hdiutil",
                "convert",
                str(rw_dmg),
                "-format",
                "UDZO",
                "-imagekey",
                "zlib-level=9",
                "-o",
                str(out_tmp),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        if dmg_out.exists():
            dmg_out.unlink()
        shutil.move(str(out_tmp), dmg_out)
    finally:
        shutil.rmtree(rw_dir, ignore_errors=True)

    # refresh the zip and the checksums so all artifacts match the same app
    if zip_out.exists():
        zip_out.unlink()
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(zip_out)], check=True)
    lines = [f"{sha256(zip_out)}  SteadyColor.app.zip", f"{sha256(dmg_out)}  SteadyColor.app.dmg"]
    (builds / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"готово: {dmg_out}")
    print(f"хэши: {builds / 'SHA256SUMS.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
