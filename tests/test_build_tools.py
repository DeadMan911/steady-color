"""Build tools contract: DMG layout, Developer ID signing + notarization flow.

Signing/notarization calls (codesign/notarytool/stapler/hdiutil) are mocked:
these tests never contact Apple and never run real codesign.
"""

from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import apple_notarize  # noqa: E402
import build_dmg  # noqa: E402

IDENTITY = "Developer ID Application: Test Signer (TESTTEAM123)"


def _cp(
    cmd: list[str] | None = None, rc: int = 0, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(cmd or ["cmd"], rc, stdout, stderr)


def _macho(filetype: int) -> bytes:
    # thin 64-bit little-endian Mach-O header with the given filetype
    # (2 = MH_EXECUTE, 6 = MH_DYLIB).
    return b"\xcf\xfa\xed\xfe" + b"\x00" * 8 + filetype.to_bytes(4, "little") + b"\x00" * 16


def _make_fake_app(root: Path) -> Path:
    app = root / "SteadyColor.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Frameworks" / "QtCore.framework" / "Versions" / "A").mkdir(parents=True)
    (contents / "Resources").mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": "SteadyColor", "CFBundleIdentifier": "com.steadycolor.resolve"})
    )
    (contents / "MacOS" / "SteadyColor").write_bytes(_macho(2))
    (contents / "MacOS" / "worker").write_bytes(_macho(2))
    (contents / "Frameworks" / "libpython3.12.dylib").write_bytes(_macho(6))
    (contents / "Frameworks" / "QtCore.framework" / "Versions" / "A" / "QtCore").write_bytes(_macho(6))
    (contents / "Resources" / "libfoo.so").write_bytes(_macho(6))
    (contents / "Resources" / "notes.txt").write_text("not macho", encoding="utf-8")
    return app


def test_dmg_layout_contract() -> None:
    assert build_dmg.WINDOW_BOUNDS == (100, 100, 1000, 780)
    assert build_dmg.ICON_SIZE == 160 and build_dmg.TEXT_SIZE == 15
    assert build_dmg.APP_POSITION == (230, 260)
    assert build_dmg.APPLICATIONS_POSITION == (670, 260)
    assert build_dmg.GUIDE_POSITION == (450, 500)
    script = build_dmg.finder_layout_script("SteadyColor for Resolve 1.0.1")
    assert 'tell disk "SteadyColor for Resolve 1.0.1"' in script
    assert "set icon size of viewOptions to 160" in script
    assert "set the bounds of container window to {100, 100, 1000, 780}" in script
    assert 'item "УСТАНОВКА-INSTALL.html"' in script


def test_entitlements_plist_contract() -> None:
    path = ROOT / "tools" / "entitlements.plist"
    assert path == apple_notarize.ENTITLEMENTS
    data = plistlib.loads(path.read_bytes())
    assert data == {
        "com.apple.security.cs.allow-unsigned-executable-memory": True,
        "com.apple.security.cs.disable-library-validation": True,
    }
    assert "get-task-allow" not in data
    assert data["com.apple.security.cs.allow-unsigned-executable-memory"] is True


def test_find_identity_uses_basic_policy_and_parses_output(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return _cp(
            cmd,
            stdout=(
                '  1) ABCDEF0123456789 "Apple Development: Someone (OTHER)"\n'
                f'  2) 1234567890ABCDEF "{IDENTITY}"\n'
            ),
        )

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    assert apple_notarize.find_identity() == IDENTITY
    assert calls == [["security", "find-identity", "-v", "-p", "basic"]]


def test_find_identity_none_when_missing_or_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        apple_notarize, "_run", lambda cmd, **_kw: _cp(cmd, stdout='  1) X "Apple Development: A (B)"\n')
    )
    assert apple_notarize.find_identity() is None
    monkeypatch.setattr(apple_notarize, "_run", lambda cmd, **_kw: _cp(cmd, rc=1, stderr="err"))
    assert apple_notarize.find_identity() is None


def test_sign_app_inside_out_with_entitlements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _make_fake_app(tmp_path)
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    apple_notarize.sign_app(app, IDENTITY)

    assert calls[-1] == ["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app.resolve())]
    sign_calls = calls[:-1]
    assert all(c[0] == "codesign" and "--force" in c for c in sign_calls)
    assert all("--options" in c and "runtime" in c for c in sign_calls)
    assert all("--timestamp" in c for c in sign_calls)
    assert all(c[c.index("--sign") + 1] == IDENTITY for c in sign_calls)

    ent = str(apple_notarize.ENTITLEMENTS)

    def by_path(name: str) -> list[str]:
        matches = [c for c in sign_calls if c[-1].endswith(name)]
        assert len(matches) == 1, (name, matches)
        return matches[0]

    # libraries: no entitlements
    for library in ("libpython3.12.dylib", "QtCore", "libfoo.so", "QtCore.framework"):
        assert "--entitlements" not in by_path(library)
    # helper executables: entitlements; main executable only via outer bundle
    assert ent in by_path("worker")
    assert not any(c[-1].endswith("/Contents/MacOS/SteadyColor") for c in sign_calls)
    # outer bundle last and with entitlements
    outer = sign_calls[-1]
    assert outer[-1] == str(app.resolve())
    assert outer[outer.index("--entitlements") + 1] == ent
    # framework signed after its inner binary
    index_inner = sign_calls.index(by_path("QtCore"))
    index_framework = sign_calls.index(by_path("QtCore.framework"))
    assert index_inner < index_framework < len(sign_calls) - 1


def test_sign_app_raises_on_verify_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _make_fake_app(tmp_path)

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--verify" in cmd:
            return _cp(cmd, rc=1, stderr="invalid signature")
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    with pytest.raises(apple_notarize.SignError, match="codesign verify failed"):
        apple_notarize.sign_app(app, IDENTITY)


def test_sign_dmg_no_hardened_runtime_option(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dmg = tmp_path / "SteadyColor.app.dmg"
    dmg.write_bytes(b"dmg")
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    apple_notarize.sign_dmg(dmg, IDENTITY)

    sign_cmd, verify_cmd = calls
    assert sign_cmd[:4] == ["codesign", "--force", "--timestamp", "--sign"]
    assert IDENTITY in sign_cmd and "--options" not in sign_cmd
    assert verify_cmd == ["codesign", "--verify", "--verbose=2", str(dmg.resolve())]


def test_profile_available(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    assert apple_notarize.profile_available("AC_NOTARY") is True
    assert seen == [["xcrun", "notarytool", "history", "--keychain-profile", "AC_NOTARY"]]
    assert apple_notarize.profile_available("") is False
    monkeypatch.setattr(apple_notarize, "_run", lambda cmd, **_kw: _cp(cmd, rc=69, stderr="no profile"))
    assert apple_notarize.profile_available("AC_NOTARY") is False


def test_notarize_accept_staples_and_validates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dmg = tmp_path / "SteadyColor.app.dmg"
    dmg.write_bytes(b"dmg")
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1:3] == ["notarytool", "submit"]:
            return _cp(
                cmd,
                stdout=(
                    "Conducting pre-submission checks\n"
                    "id: 11111111-2222-3333-4444-555555555555\n"
                    "  status: Accepted\n"
                ),
            )
        if cmd[1:3] == ["stapler", "validate"]:
            return _cp(cmd, stdout="The validate action worked!")
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    submission_id = apple_notarize.notarize(dmg, "AC_NOTARY")

    assert submission_id == "11111111-2222-3333-4444-555555555555"
    assert calls[0] == [
        "xcrun",
        "notarytool",
        "submit",
        str(dmg.resolve()),
        "--keychain-profile",
        "AC_NOTARY",
        "--wait",
    ]
    assert calls[1] == ["xcrun", "stapler", "staple", str(dmg.resolve())]
    assert calls[2] == ["xcrun", "stapler", "validate", str(dmg.resolve())]


def test_notarize_app_zipped_then_stapled_validated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[0] == "ditto":
            Path(cmd[-1]).write_bytes(b"zip")
            return _cp(cmd)
        if cmd[1:3] == ["notarytool", "submit"]:
            return _cp(
                cmd,
                stdout=("id: 22222222-3333-4444-5555-666666666666\n  status: Accepted\n"),
            )
        if cmd[1:3] == ["stapler", "validate"]:
            return _cp(cmd, stdout="The validate action worked!")
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    submission_id = apple_notarize.notarize_app(app, "AC_NOTARY")

    assert submission_id == "22222222-3333-4444-5555-666666666666"
    assert calls[0][:3] == ["ditto", "-c", "-k"]
    assert calls[0][-1].endswith("/SteadyColor.app.zip")
    assert calls[1][:3] == ["xcrun", "notarytool", "submit"]
    assert calls[1][3] == calls[0][-1]
    assert calls[2] == ["xcrun", "stapler", "staple", str(app.resolve())]
    assert calls[3] == ["xcrun", "stapler", "validate", str(app.resolve())]


def test_notarize_invalid_status_is_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dmg = tmp_path / "SteadyColor.app.dmg"
    dmg.write_bytes(b"dmg")
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1:3] == ["notarytool", "submit"]:
            return _cp(
                cmd,
                stdout="id: 11111111-2222-3333-4444-555555555555\n  status: Invalid\n",
            )
        if cmd[1:3] == ["notarytool", "log"]:
            return _cp(cmd, stdout='{"issues": [{"message": "The binary is not signed"}]}')
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", fake_run)
    with pytest.raises(apple_notarize.SignError, match="notarization failed"):
        apple_notarize.notarize(dmg, "AC_NOTARY")
    assert not any("staple" in c for c in calls)
    assert any(c[1:3] == ["notarytool", "log"] for c in calls)


def test_notarize_submit_error_and_staple_error_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dmg = tmp_path / "SteadyColor.app.dmg"
    dmg.write_bytes(b"dmg")

    monkeypatch.setattr(apple_notarize, "_run", lambda cmd, **_kw: _cp(cmd, rc=1, stderr="network error 54"))
    with pytest.raises(apple_notarize.SignError, match="notarization failed"):
        apple_notarize.notarize(dmg, "AC_NOTARY")

    def staple_fail(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[1:3] == ["notarytool", "submit"]:
            return _cp(cmd, stdout="status: Accepted\n")
        if cmd[1:3] == ["stapler", "staple"]:
            return _cp(cmd, rc=1, stderr="staple error")
        return _cp(cmd)

    monkeypatch.setattr(apple_notarize, "_run", staple_fail)
    with pytest.raises(apple_notarize.SignError, match="stapler staple failed"):
        apple_notarize.notarize(dmg, "AC_NOTARY")


def test_sign_app_skips_with_skip_sign(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()

    def boom(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("must not be called when STEADYCOLOR_SKIP_SIGN=1")

    monkeypatch.setattr(apple_notarize, "find_identity", boom)
    monkeypatch.setattr(apple_notarize, "sign_app", boom)
    assert build_dmg.sign_app_if_identity(app, {"STEADYCOLOR_SKIP_SIGN": "1"}) is None


def test_sign_app_no_identity_warns_and_stays_unsigned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: None)
    monkeypatch.setattr(
        apple_notarize, "sign_app", lambda *_a, **_kw: pytest.fail("sign_app must not be called")
    )
    assert build_dmg.sign_app_if_identity(app, {}) is None
    assert "no Developer ID Application identity found" in capsys.readouterr().err


def test_sign_app_uses_env_identity_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    signed: list[tuple[Path, str]] = []
    monkeypatch.setattr(
        apple_notarize, "find_identity", lambda: pytest.fail("env identity must win over detection")
    )
    monkeypatch.setattr(apple_notarize, "sign_app", lambda p, identity: signed.append((p, identity)))
    assert build_dmg.sign_app_if_identity(app, {"STEADYCOLOR_APP_SIGN_IDENTITY": IDENTITY}) == IDENTITY
    assert signed == [(app, IDENTITY)]


def test_sign_app_auto_detects_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    signed: list[tuple[Path, str]] = []
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: IDENTITY)
    monkeypatch.setattr(apple_notarize, "sign_app", lambda p, identity: signed.append((p, identity)))
    assert build_dmg.sign_app_if_identity(app, {}) == IDENTITY
    assert signed == [(app, IDENTITY)]


def test_sign_app_error_propagates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: IDENTITY)

    def fail(_app: Path, _identity: str) -> None:
        raise apple_notarize.SignError("codesign failed")

    monkeypatch.setattr(apple_notarize, "sign_app", fail)
    with pytest.raises(apple_notarize.SignError):
        build_dmg.sign_app_if_identity(app, {})


def _fake_hdiutil_verify(monkeypatch: pytest.MonkeyPatch, rc: int = 0) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        return _cp(cmd, rc=rc, stderr="bad image" if rc else "")

    monkeypatch.setattr(build_dmg.subprocess, "run", fake_run)
    return calls


def test_finalize_app_unsigned_and_skip_notarize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    assert build_dmg.finalize_app(app, None, {}) == (False, None)
    monkeypatch.setattr(
        apple_notarize, "profile_available", lambda _p: pytest.fail("unsigned must not probe profile")
    )
    monkeypatch.setattr(
        apple_notarize, "notarize_app", lambda *_a, **_kw: pytest.fail("skip must not submit")
    )
    assert build_dmg.finalize_app(app, IDENTITY, {"STEADYCOLOR_SKIP_NOTARIZE": "1"}) == (False, None)


def test_finalize_app_notarizes_and_staples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "SteadyColor.app"
    app.mkdir()
    seen: list[tuple[Path, str]] = []
    monkeypatch.setattr(apple_notarize, "profile_available", lambda p: p == "AC_NOTARY")
    monkeypatch.setattr(apple_notarize, "notarize_app", lambda p, prof: seen.append((p, prof)) or "sid-app")
    assert build_dmg.finalize_app(app, IDENTITY, {}) == (True, "sid-app")
    assert seen == [(app, "AC_NOTARY")]


def test_finalize_dmg_unsigned_skips_sign(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    calls = _fake_hdiutil_verify(monkeypatch)
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda *_a, **_kw: pytest.fail("no identity"))
    assert build_dmg.finalize_dmg(dmg, None, {}) is False
    assert calls == [["hdiutil", "verify", "-quiet", str(dmg)]]


def test_finalize_dmg_skip_notarize_signs_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    _fake_hdiutil_verify(monkeypatch)
    signed: list[tuple[Path, str]] = []
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda p, i: signed.append((p, i)))
    monkeypatch.setattr(
        apple_notarize, "profile_available", lambda _p: pytest.fail("skip notarize must not probe profile")
    )
    monkeypatch.setattr(
        apple_notarize, "notarize", lambda *_a, **_kw: pytest.fail("skip notarize must not submit")
    )
    env = {"STEADYCOLOR_SKIP_NOTARIZE": "1"}
    assert build_dmg.finalize_dmg(dmg, IDENTITY, env) is False
    assert signed == [(dmg, IDENTITY)]


def test_finalize_dmg_profile_unavailable_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    _fake_hdiutil_verify(monkeypatch)
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda _p, _i: None)
    monkeypatch.setattr(apple_notarize, "profile_available", lambda _p: False)
    monkeypatch.setattr(
        apple_notarize, "notarize", lambda *_a, **_kw: pytest.fail("profile unavailable must not submit")
    )
    assert build_dmg.finalize_dmg(dmg, IDENTITY, {}) is False
    assert "notary profile 'AC_NOTARY' is not configured" in capsys.readouterr().err


def test_finalize_dmg_notarizes_with_default_and_custom_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    calls = _fake_hdiutil_verify(monkeypatch)
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda _p, _i: None)
    seen_profiles: list[str] = []
    monkeypatch.setattr(apple_notarize, "profile_available", lambda p: seen_profiles.append(p) or True)
    notarized: list[tuple[Path, str]] = []
    monkeypatch.setattr(apple_notarize, "notarize", lambda p, prof: notarized.append((p, prof)))

    assert build_dmg.finalize_dmg(dmg, IDENTITY, {}) is True
    assert seen_profiles == ["AC_NOTARY"]
    assert notarized == [(dmg, "AC_NOTARY")]
    assert calls == [
        ["hdiutil", "verify", "-quiet", str(dmg)],
        ["hdiutil", "verify", "-quiet", str(dmg)],
    ]

    seen_profiles.clear()
    notarized.clear()
    assert build_dmg.finalize_dmg(dmg, IDENTITY, {"STEADYCOLOR_NOTARY_PROFILE": "CUSTOM"}) is True
    assert seen_profiles == ["CUSTOM"]
    assert notarized == [(dmg, "CUSTOM")]


def test_finalize_dmg_fail_closed_on_notarization_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    _fake_hdiutil_verify(monkeypatch)
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda _p, _i: None)
    monkeypatch.setattr(apple_notarize, "profile_available", lambda _p: True)

    def fail(_p: Path, _prof: str) -> None:
        raise apple_notarize.SignError("notarization failed")

    monkeypatch.setattr(apple_notarize, "notarize", fail)
    with pytest.raises(apple_notarize.SignError, match="notarization failed"):
        build_dmg.finalize_dmg(dmg, IDENTITY, {})


def test_finalize_dmg_hdiutil_verify_failure_raises_before_signing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dmg = tmp_path / "out.dmg"
    dmg.write_bytes(b"dmg")
    _fake_hdiutil_verify(monkeypatch, rc=1)
    monkeypatch.setattr(
        apple_notarize, "sign_dmg", lambda *_a, **_kw: pytest.fail("must not sign invalid image")
    )
    with pytest.raises(RuntimeError, match="hdiutil verify failed"):
        build_dmg.finalize_dmg(dmg, IDENTITY, {})


def test_no_secrets_or_identity_hardcoded() -> None:
    texts = [
        (ROOT / "tools" / "apple_notarize.py").read_text(encoding="utf-8"),
        (ROOT / "tools" / "build_dmg.py").read_text(encoding="utf-8"),
        (ROOT / "tools" / "entitlements.plist").read_text(encoding="utf-8"),
    ]
    joined = "\n".join(texts)
    for forbidden in ("Vitalii", "8HEVWXKUWL", "vitrus3", "gmail.com", "AC_PASSWORD"):
        assert forbidden not in joined
    assert apple_notarize.DEFAULT_NOTARY_PROFILE == "AC_NOTARY"
    for env_name in (
        "STEADYCOLOR_APP_SIGN_IDENTITY",
        "STEADYCOLOR_NOTARY_PROFILE",
        "STEADYCOLOR_SKIP_SIGN",
        "STEADYCOLOR_SKIP_NOTARIZE",
    ):
        assert env_name in joined


def _prepare_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    root = tmp_path / "project"
    tools = root / "tools"
    builds = tools / "builds" / "v9.9.9"
    app = builds / "SteadyColor.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "SteadyColor").write_bytes(_macho(2))
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "SteadyColor"}))
    guide = tools / "dmg_install_guide.html"
    guide.write_text("<p>{version}</p>", encoding="utf-8")
    bg1 = tools / "dmg_background.png"
    bg2 = tools / "dmg_background@2x.png"
    bg1.write_bytes(b"bg1")
    bg2.write_bytes(b"bg2")

    monkeypatch.setattr(build_dmg, "ROOT", root)
    monkeypatch.setattr(build_dmg, "GUIDE", guide)
    monkeypatch.setattr(build_dmg, "BACKGROUND_1X", bg1)
    monkeypatch.setattr(build_dmg, "BACKGROUND_2X", bg2)
    monkeypatch.setattr(build_dmg, "version", lambda: "9.9.9")
    mount = tmp_path / "mounted"
    mount.mkdir()
    (mount / ".DS_Store").write_bytes(b"ds")
    monkeypatch.setattr(build_dmg, "parse_mount", lambda _out: str(mount))
    monkeypatch.setattr(build_dmg.shutil, "which", lambda _name: None)

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "hdiutil" and len(cmd) > 1:
            if cmd[1] == "convert":
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"udzo-dmg")
            return _cp(cmd)
        if cmd[0] == "ditto":
            Path(cmd[-1]).write_bytes(b"zip-bytes")
            return _cp(cmd)
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(build_dmg.subprocess, "run", fake_run)
    return builds, app


def test_main_unsigned_local_build_succeeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builds, _app = _prepare_main(tmp_path, monkeypatch)
    for name in (
        "STEADYCOLOR_APP_SIGN_IDENTITY",
        "STEADYCOLOR_NOTARY_PROFILE",
        "STEADYCOLOR_SKIP_SIGN",
        "STEADYCOLOR_SKIP_NOTARIZE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: None)
    assert build_dmg.main([]) == 0
    assert (builds / "SteadyColor.app.dmg").is_file()
    assert (builds / "SteadyColor.app.zip").is_file()
    lines = (builds / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert [line.split("  ")[1] for line in lines] == ["SteadyColor.app.zip", "SteadyColor.app.dmg"]


def test_main_fail_closed_when_notarization_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    builds, _app = _prepare_main(tmp_path, monkeypatch)
    for name in (
        "STEADYCOLOR_APP_SIGN_IDENTITY",
        "STEADYCOLOR_NOTARY_PROFILE",
        "STEADYCOLOR_SKIP_SIGN",
        "STEADYCOLOR_SKIP_NOTARIZE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: IDENTITY)
    signing: list[str] = []
    monkeypatch.setattr(apple_notarize, "sign_app", lambda _p, _i: signing.append("app"))
    monkeypatch.setattr(
        apple_notarize, "notarize_app", lambda _p, _prof: signing.append("app-notarized") or "app-sid"
    )
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda _p, _i: signing.append("dmg"))
    monkeypatch.setattr(apple_notarize, "profile_available", lambda _p: True)

    def fail(_p: Path, _prof: str) -> None:
        raise apple_notarize.SignError("notarization failed for DMG")

    monkeypatch.setattr(apple_notarize, "notarize", fail)
    assert build_dmg.main([]) == 1
    assert signing == ["app", "app-notarized", "dmg"]
    assert not (builds / "SteadyColor.app.dmg").exists()
    assert not (builds / "SHA256SUMS.txt").exists()
    assert "notarization failed for DMG" in capsys.readouterr().err


def test_main_fail_closed_when_app_notarization_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    builds, _app = _prepare_main(tmp_path, monkeypatch)
    for name in (
        "STEADYCOLOR_APP_SIGN_IDENTITY",
        "STEADYCOLOR_NOTARY_PROFILE",
        "STEADYCOLOR_SKIP_SIGN",
        "STEADYCOLOR_SKIP_NOTARIZE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: IDENTITY)
    monkeypatch.setattr(apple_notarize, "sign_app", lambda _p, _i: None)
    monkeypatch.setattr(apple_notarize, "profile_available", lambda _p: True)

    def fail(_p: Path, _prof: str) -> None:
        raise apple_notarize.SignError("notarization failed for app")

    monkeypatch.setattr(apple_notarize, "notarize_app", fail)
    monkeypatch.setattr(
        apple_notarize, "sign_dmg", lambda *_a, **_kw: pytest.fail("DMG must not be signed after app failure")
    )
    assert build_dmg.main([]) == 1
    assert not (builds / "SteadyColor.app.dmg").exists()
    assert not (builds / "SHA256SUMS.txt").exists()
    assert "notarization failed for app" in capsys.readouterr().err


def test_main_skip_notarize_builds_signed_dmg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builds, _app = _prepare_main(tmp_path, monkeypatch)
    for name in ("STEADYCOLOR_APP_SIGN_IDENTITY", "STEADYCOLOR_NOTARY_PROFILE", "STEADYCOLOR_SKIP_SIGN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STEADYCOLOR_SKIP_NOTARIZE", "1")
    monkeypatch.setattr(apple_notarize, "find_identity", lambda: IDENTITY)
    signing: list[str] = []
    monkeypatch.setattr(apple_notarize, "sign_app", lambda _p, _i: signing.append("app"))
    monkeypatch.setattr(apple_notarize, "sign_dmg", lambda _p, _i: signing.append("dmg"))
    monkeypatch.setattr(
        apple_notarize, "notarize_app", lambda *_a, **_kw: pytest.fail("must not contact Apple")
    )
    monkeypatch.setattr(apple_notarize, "notarize", lambda *_a, **_kw: pytest.fail("must not contact Apple"))
    assert build_dmg.main([]) == 0
    assert signing == ["app", "dmg"]
    assert (builds / "SteadyColor.app.dmg").is_file()
