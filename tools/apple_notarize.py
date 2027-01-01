#!/usr/bin/env python3
"""Developer ID signing + notarization for SteadyColor artifacts.

Used by ``tools/build_dmg.py`` (canonical DMG flow). The release identity and
notary profile are never stored in the repository:

* identity: ``STEADYCOLOR_APP_SIGN_IDENTITY`` env, else auto-detected from
  ``security find-identity -v -p basic`` (Developer ID Application);
* notary profile: ``STEADYCOLOR_NOTARY_PROFILE`` (default ``AC_NOTARY``) stored
  in the login keychain via ``xcrun notarytool store-credentials``.

Opt-out for local/offline builds: ``STEADYCOLOR_SKIP_SIGN=1`` (unsigned, as
before) / ``STEADYCOLOR_SKIP_NOTARIZE=1`` (signed Developer ID, no Apple upload).

Subcommands:
    detect-identity                         print first Developer ID Application identity
    sign-app <App.app> --identity ID        inside-out sign + verify hardened runtime
    sign-dmg <out.dmg> --identity ID        sign the disk image
    profile-available --profile NAME        exit 0 if the notary profile works
    notarize <artifact> --profile NAME      submit --wait, staple, validate
    notarize-app <App.app> --profile NAME   notarize the app (zipped), staple + validate
"""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENTITLEMENTS = HERE / "entitlements.plist"
DEFAULT_NOTARY_PROFILE = "AC_NOTARY"
NESTED_BUNDLE_SUFFIXES = {".framework", ".app", ".xpc", ".bundle"}
_MACHO_MAGICS = {
    b"\xcf\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xce",
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
}


class SignError(RuntimeError):
    pass


def _run(cmd: list[str], *, timeout: int = 600, check: bool = False) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    if check and proc.returncode != 0:
        raise SignError(
            f"{' '.join(cmd[:3])} failed (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
        )
    return proc


def find_identity(prefix: str = "Developer ID Application:") -> str | None:
    """First Developer ID Application identity from ``security find-identity -v -p basic``.

    ``-p basic`` lists both Application and Installer certificates; codesigning
    uses the Application one.
    """
    proc = _run(["security", "find-identity", "-v", "-p", "basic"])
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if f'"{prefix}' in line:
            start = line.find('"')
            end = line.rfind('"')
            if 0 <= start < end:
                return line[start + 1 : end]
    return None


def is_macho(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(4) in _MACHO_MAGICS
    except OSError:
        return False


def is_macho_executable(path: Path) -> bool:
    """True for MH_EXECUTE thin Mach-O files (main/helper executables)."""
    try:
        with path.open("rb") as fh:
            header = fh.read(32)
    except OSError:
        return False
    if len(header) < 16:
        return False
    magic = header[:4]
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return int.from_bytes(header[12:16], "little") == 2
    if magic in (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"):
        return int.from_bytes(header[12:16], "big") == 2
    if magic in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
        proc = _run(["file", "-b", str(path)])
        return "Mach-O" in proc.stdout and "executable" in proc.stdout
    return False


def _codesign(path: Path, identity: str, *, entitlements: Path | None = None, runtime: bool = True) -> None:
    cmd = ["codesign", "--force"]
    if runtime:
        cmd += ["--options", "runtime"]
    cmd += ["--timestamp", "--sign", identity]
    if entitlements is not None:
        cmd += ["--entitlements", str(entitlements)]
    cmd.append(str(path))
    proc = _run(cmd, timeout=900)
    if proc.returncode != 0:
        raise SignError(f"codesign failed for {path}: {(proc.stderr or proc.stdout).strip()}")


def _nested_bundles(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, _ in os.walk(root):
        current = Path(dirpath)
        for name in list(dirnames):
            candidate = current / name
            if candidate != root and candidate.suffix in NESTED_BUNDLE_SUFFIXES:
                found.append(candidate)
    # deepest first (inner framework/app before outer bundle)
    return sorted(found, key=lambda p: len(p.parts), reverse=True)


def _main_executable(bundle: Path) -> Path | None:
    for info in (
        bundle / "Contents" / "Info.plist",
        bundle / "Versions" / "A" / "Resources" / "Info.plist",
        bundle / "Versions" / "A" / "Info.plist",
    ):
        try:
            with info.open("rb") as fh:
                exe = plistlib.load(fh).get("CFBundleExecutable")
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
        if isinstance(exe, str) and exe:
            for rel in (Path("Contents") / "MacOS" / exe, Path("Versions") / "A" / exe):
                candidate = bundle / rel
                if candidate.is_file():
                    return candidate
    return None


def sign_app(app: Path, identity: str, *, entitlements: Path | None = None) -> None:
    """Sign a .app bundle inside-out (every Mach-O, nested bundles, then outer).

    Libraries/frameworks are signed without entitlements; helper executables and
    the outer .app get hardened runtime + entitlements. A deep strict verify is
    mandatory after signing.
    """
    app = app.resolve()
    if not app.is_dir():
        raise SignError(f"app bundle not found: {app}")
    ent = ENTITLEMENTS if entitlements is None else entitlements
    if not ent.is_file():
        raise SignError(f"missing entitlements: {ent}")

    main_exec = _main_executable(app)
    macho_files = [
        p
        for p in sorted(app.rglob("*"), key=lambda p: len(p.parts), reverse=True)
        if p.is_file() and not p.is_symlink() and is_macho(p)
    ]
    libraries = [p for p in macho_files if not is_macho_executable(p)]
    executables = [p for p in macho_files if is_macho_executable(p) and p != main_exec]

    for path in libraries:
        _codesign(path, identity)
    for path in executables:
        _codesign(path, identity, entitlements=ent)
    for bundle in _nested_bundles(app):
        _codesign(bundle, identity, entitlements=ent if bundle.suffix == ".app" else None)
    # Outer bundle: signs the main executable with hardened runtime + entitlements.
    _codesign(app, identity, entitlements=ent)

    verify = _run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app)], timeout=900)
    if verify.returncode != 0:
        raise SignError(f"codesign verify failed for {app}: {(verify.stderr or verify.stdout).strip()}")


def sign_dmg(dmg: Path, identity: str) -> None:
    dmg = dmg.resolve()
    if not dmg.is_file():
        raise SignError(f"DMG not found: {dmg}")
    _codesign(dmg, identity, runtime=False)
    verify = _run(["codesign", "--verify", "--verbose=2", str(dmg)], timeout=300)
    if verify.returncode != 0:
        raise SignError(f"DMG codesign verify failed: {(verify.stderr or verify.stdout).strip()}")


def profile_available(profile: str) -> bool:
    if not profile:
        return False
    proc = _run(["xcrun", "notarytool", "history", "--keychain-profile", profile], timeout=90)
    return proc.returncode == 0


def _submission_id(output: str) -> str | None:
    match = re.search(r"\bid:\s*([0-9a-fA-F-]{36})", output)
    return match.group(1) if match else None


def _submit_and_wait(artifact: Path, profile: str) -> str | None:
    """Submit ``artifact`` to notarytool, require Accepted, return submission id."""
    proc = _run(
        ["xcrun", "notarytool", "submit", str(artifact), "--keychain-profile", profile, "--wait"],
        timeout=3600,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    print(output, end="" if output.endswith("\n") else "\n")
    if proc.returncode != 0 or not re.search(r"status:\s*Accepted", output):
        sub_id = _submission_id(output)
        if sub_id:
            log = _run(
                ["xcrun", "notarytool", "log", sub_id, "--keychain-profile", profile],
                timeout=180,
            )
            if log.stdout or log.stderr:
                print("--- notary log ---", file=sys.stderr)
                print((log.stdout or "") + (log.stderr or ""), file=sys.stderr)
        raise SignError(f"notarization failed for {artifact}")
    return _submission_id(output)


def _staple_and_validate(target: Path) -> None:
    staple = _run(["xcrun", "stapler", "staple", str(target)], timeout=300)
    if staple.returncode != 0:
        raise SignError(f"stapler staple failed: {(staple.stderr or staple.stdout).strip()}")
    validate = _run(["xcrun", "stapler", "validate", str(target)], timeout=300)
    if validate.returncode != 0:
        raise SignError(f"stapler validate failed: {(validate.stderr or validate.stdout).strip()}")
    print(validate.stdout.strip())


def notarize(artifact: Path, profile: str) -> str | None:
    """Submit --wait, require ``status: Accepted``, staple and validate (fail-closed).

    Returns the Apple submission id when present in the notarytool output.
    """
    artifact = artifact.resolve()
    if not artifact.is_file():
        raise SignError(f"artifact not found: {artifact}")
    submission_id = _submit_and_wait(artifact, profile)
    _staple_and_validate(artifact)
    return submission_id


def notarize_app(app: Path, profile: str) -> str | None:
    """Notarize a signed .app bundle (submitted as a zip), then staple/validate it.

    Apple's notary service accepts a zip containing the bundle; the ticket is
    stapled to the .app itself so the app stays notarized when distributed as
    a standalone zip. Returns the Apple submission id when present.
    """
    app = app.resolve()
    if not app.is_dir():
        raise SignError(f"app bundle not found: {app}")
    with tempfile.TemporaryDirectory(prefix="steadycolor-notarize-") as tmp:
        zpath = Path(tmp) / f"{app.name}.zip"
        ditto = _run(
            ["ditto", "-c", "-k", "--keepParent", str(app), str(zpath)],
            timeout=900,
        )
        if ditto.returncode != 0:
            raise SignError(f"ditto failed for {app}: {(ditto.stderr or ditto.stdout).strip()}")
        submission_id = _submit_and_wait(zpath, profile)
    _staple_and_validate(app)
    return submission_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Developer ID sign + notarize SteadyColor artifacts.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect-identity", help="print first Developer ID Application identity")

    for name in ("sign-app", "sign-dmg"):
        p = sub.add_parser(name)
        p.add_argument("path")
        p.add_argument("--identity", required=True)

    p = sub.add_parser("profile-available")
    p.add_argument("--profile", default=os.environ.get("STEADYCOLOR_NOTARY_PROFILE", DEFAULT_NOTARY_PROFILE))

    p = sub.add_parser("notarize")
    p.add_argument("path")
    p.add_argument("--profile", default=os.environ.get("STEADYCOLOR_NOTARY_PROFILE", DEFAULT_NOTARY_PROFILE))

    p = sub.add_parser("notarize-app")
    p.add_argument("path")
    p.add_argument("--profile", default=os.environ.get("STEADYCOLOR_NOTARY_PROFILE", DEFAULT_NOTARY_PROFILE))

    args = parser.parse_args(argv)
    try:
        if args.cmd == "detect-identity":
            identity = find_identity()
            if identity:
                print(identity)
            return 0
        if args.cmd == "sign-app":
            sign_app(Path(args.path), args.identity)
            print(f"Signed app: {args.path} ({args.identity})")
            return 0
        if args.cmd == "sign-dmg":
            sign_dmg(Path(args.path), args.identity)
            print(f"Signed DMG: {args.path}")
            return 0
        if args.cmd == "profile-available":
            return 0 if profile_available(args.profile) else 1
        if args.cmd == "notarize":
            notarize(Path(args.path), args.profile)
            print(f"Notarized + stapled: {args.path}")
            return 0
        if args.cmd == "notarize-app":
            notarize_app(Path(args.path), args.profile)
            print(f"Notarized + stapled: {args.path}")
            return 0
    except (SignError, subprocess.TimeoutExpired, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
