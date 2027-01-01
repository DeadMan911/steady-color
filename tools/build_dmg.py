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

Developer ID signing + notarization (standard Publisher/docs/MACOS-SIGNING-NOTARIZATION.md):
- the .app is signed inside-out (every Mach-O, nested frameworks/bundles, outer
  bundle) with "Developer ID Application" + hardened runtime + secure timestamp,
  entitlements from ``tools/entitlements.plist``;
- the signed .app is notarized (submitted zipped), stapled and validated, so the
  copy inside the zip stays notarized;
- ``hdiutil verify`` runs before signing; the DMG is signed with the same
  identity, submitted to ``xcrun notarytool submit --wait`` (must report
  ``status: Accepted``), stapled and validated (``stapler staple``/``validate``);
  a notarization failure exits non-zero (fail-closed);
- identity: ``STEADYCOLOR_APP_SIGN_IDENTITY`` env, else auto-detected via
  ``security find-identity -v -p basic`` ("Developer ID Application:");
  notary profile: ``STEADYCOLOR_NOTARY_PROFILE`` (default ``AC_NOTARY``);
- local/offline opt-outs: ``STEADYCOLOR_SKIP_NOTARIZE=1`` (signed, no Apple
  upload) and ``STEADYCOLOR_SKIP_SIGN=1`` (unsigned, previous behavior);
- no identity found → warning + unsigned build; no notary profile → warning +
  signed but not notarized.

Prerequisite: ``tools/build_app.py`` has produced ``SteadyColor.app``.
Usage: .venv/bin/python tools/build_dmg.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apple_notarize  # noqa: E402

DEFAULT_NOTARY_PROFILE = apple_notarize.DEFAULT_NOTARY_PROFILE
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
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set pathbar visible of container window to false
    set the bounds of container window to {{{left}, {top}, {right}, {bottom}}}
    delay 0.5
    set {{leftEdge, topEdge, rightEdge, bottomEdge}} to bounds of container window
    set barsVisible to (statusbar visible of container window) or ¬
      (toolbar visible of container window) or (pathbar visible of container window)
    close
    if barsVisible then
      error "Finder kept the installer toolbar/status bar visible"
    end if
    if rightEdge - leftEdge is not {right - left} or bottomEdge - topEdge is not {bottom - top} then
      error "Finder did not retain the installer window bounds"
    end if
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


def sign_app_if_identity(app: Path, env: Mapping[str, str]) -> str | None:
    """Sign ``app`` with a Developer ID Application identity when available.

    Returns the identity used, or ``None`` when signing is skipped locally
    (``STEADYCOLOR_SKIP_SIGN=1``) or no identity is found (warning, unsigned as
    before). Signing errors propagate as ``apple_notarize.SignError``.
    """
    if env.get("STEADYCOLOR_SKIP_SIGN", "0") == "1":
        print("подпись пропущена (STEADYCOLOR_SKIP_SIGN=1): сборка без Developer ID", file=sys.stderr)
        return None
    identity = env.get("STEADYCOLOR_APP_SIGN_IDENTITY") or apple_notarize.find_identity()
    if not identity:
        print(
            "warning: no Developer ID Application identity found; building unsigned (local only)",
            file=sys.stderr,
        )
        return None
    print(f"подпись приложения (Developer ID): {identity}")
    apple_notarize.sign_app(app, identity)
    return identity


def finalize_app(app: Path, identity: str | None, env: Mapping[str, str]) -> tuple[bool, str | None]:
    """Notarize + staple the signed .app (used for the zip) unless skipped.

    Fail-closed: signing/notarization errors propagate. Returns ``(True, id)``
    only when the app was notarized and stapled.
    """
    if identity is None:
        return False, None
    if env.get("STEADYCOLOR_SKIP_NOTARIZE", "0") == "1":
        print(
            "нотаризация приложения пропущена (STEADYCOLOR_SKIP_NOTARIZE=1): "
            "приложение подписано, но не нотаризовано",
            file=sys.stderr,
        )
        return False, None
    profile = env.get("STEADYCOLOR_NOTARY_PROFILE") or DEFAULT_NOTARY_PROFILE
    if not apple_notarize.profile_available(profile):
        print(
            f"warning: notary profile '{profile}' is not configured; app is signed but NOT notarized",
            file=sys.stderr,
        )
        return False, None
    print(f"нотаризация приложения (профиль: {profile})…")
    submission_id = apple_notarize.notarize_app(app, profile)
    print(f"приложение нотаризовано + stapled (submission id: {submission_id})")
    return True, submission_id


def finalize_dmg(dmg: Path, identity: str | None, env: Mapping[str, str]) -> bool:
    """Verify the DMG, sign it and (unless skipped) notarize + staple it.

    Fail-closed: signing, notarization (non-Accepted status / non-zero exit),
    stapling and validation errors raise, so ``main`` exits non-zero. Returns
    True only when the DMG was notarized + stapled.
    """
    verify = subprocess.run(
        ["hdiutil", "verify", "-quiet", str(dmg)],
        capture_output=True,
        text=True,
        check=False,
    )
    if verify.returncode != 0:
        raise RuntimeError(f"hdiutil verify failed: {(verify.stderr or verify.stdout).strip()}")
    if identity is None:
        return False
    print(f"подпись DMG (Developer ID): {identity}")
    apple_notarize.sign_dmg(dmg, identity)
    if env.get("STEADYCOLOR_SKIP_NOTARIZE", "0") == "1":
        print(
            "нотаризация пропущена (STEADYCOLOR_SKIP_NOTARIZE=1): DMG подписан, но не нотаризован",
            file=sys.stderr,
        )
        return False
    profile = env.get("STEADYCOLOR_NOTARY_PROFILE") or DEFAULT_NOTARY_PROFILE
    if not apple_notarize.profile_available(profile):
        print(
            f"warning: notary profile '{profile}' is not configured; DMG is signed but NOT notarized",
            file=sys.stderr,
        )
        return False
    print(f"нотаризация DMG (профиль: {profile})…")
    dmg_submission_id = apple_notarize.notarize(dmg, profile)
    print(f"DMG нотаризован + stapled (submission id: {dmg_submission_id})")
    verify = subprocess.run(
        ["hdiutil", "verify", "-quiet", str(dmg)],
        capture_output=True,
        text=True,
        check=False,
    )
    if verify.returncode != 0:
        raise RuntimeError(
            f"hdiutil verify after notarization failed: {(verify.stderr or verify.stdout).strip()}"
        )
    return True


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
    env = dict(os.environ)
    try:
        identity = sign_app_if_identity(app, env)
        app_notarized, _app_submission_id = finalize_app(app, identity, env)
    except (apple_notarize.SignError, subprocess.SubprocessError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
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

    notarized = False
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
        # Verify, sign and notarize the temporary image before it replaces the
        # final artifact: a failed notarization leaves no broken DMG behind.
        notarized = finalize_dmg(out_tmp, identity, env)
        if dmg_out.exists():
            dmg_out.unlink()
        shutil.move(str(out_tmp), dmg_out)
    except (apple_notarize.SignError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(rw_dir, ignore_errors=True)

    # refresh the zip and the checksums so all artifacts match the same app
    if zip_out.exists():
        zip_out.unlink()
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(zip_out)], check=True)
    lines = [f"{sha256(zip_out)}  SteadyColor.app.zip", f"{sha256(dmg_out)}  SteadyColor.app.dmg"]
    (builds / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"готово: {dmg_out}")
    if notarized:
        print(
            "подпись: Developer ID, приложение: "
            + ("нотаризовано + stapled" if app_notarized else "подписано без нотаризации")
            + ", DMG: нотаризован + stapled"
        )
    elif identity:
        print("подпись: Developer ID, нотаризация: НЕТ (локальная сборка)")
    else:
        print("подпись: нет (unsigned/ad-hoc, локальная сборка)")
    print(f"хэши: {builds / 'SHA256SUMS.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
