"""GuiSettings: defaults, QSettings round-trip, READY-only gating."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from steadycolor.app.settings import GuiSettings


def _store(tmp_path: Path) -> QSettings:
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


def test_defaults_are_safe() -> None:
    settings = GuiSettings()
    assert settings.apply_enabled is False  # never write without opt-in
    # Resolve fills Rec.709 on import, so corrections (only_empty=False) are the
    # default; the master switch and dry-run still keep writes explicit.
    assert settings.only_empty is False
    assert settings.dry_run is True
    assert settings.enabled_families() == frozenset({"sony", "bmd", "dji", "panasonic", "canon", "colr"})


def test_needs_sample_family_cannot_be_enabled() -> None:
    settings = GuiSettings(families={"fujifilm": True, "sony": True})
    assert settings.families["fujifilm"] is False
    assert "fujifilm" not in settings.enabled_families()
    assert "sony" in settings.enabled_families()


def test_round_trip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    GuiSettings(
        apply_enabled=True,
        only_empty=True,
        dry_run=False,
        families={"sony": False, "fujifilm": True},
    ).save(store)

    loaded = GuiSettings.load(store)
    assert loaded.apply_enabled is True
    assert loaded.only_empty is True
    assert loaded.dry_run is False
    assert loaded.families["sony"] is False
    assert loaded.families["fujifilm"] is False  # NEEDS_SAMPLE stays off
    assert loaded.enabled_families() == frozenset({"bmd", "dji", "panasonic", "canon", "colr"})


def test_legacy_store_reenables_newly_ready_canon(tmp_path: Path) -> None:
    """Stores from ≤0.2.9 saved families/canon=False (forced off while
    NEEDS_SAMPLE).  Loading them on a build where Canon is READY must
    re-enable it once; after the first save the explicit choice sticks."""
    store = _store(tmp_path)
    store.setValue("families/canon", False)
    store.setValue("families/sony", True)
    store.sync()

    loaded = GuiSettings.load(store)
    assert loaded.families["canon"] is True

    loaded.families["canon"] = False
    loaded.save(store)
    assert GuiSettings.load(store).families["canon"] is False  # explicit choice respected


def test_language_roundtrip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    GuiSettings(language="en").save(store)
    loaded = GuiSettings.load(store)
    assert loaded.language == "en"

    GuiSettings(language="xx").save(store)
    assert GuiSettings.load(store).language == "xx"  # unknown passes through, t() falls back to ru


def test_language_default_is_system(tmp_path: Path) -> None:
    store = _store(tmp_path)
    loaded = GuiSettings.load(store)
    assert loaded.language == "system"


def test_legacy_ru_default_migrates_to_system(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.setValue("options/language", "ru")  # old hardcoded default
    store.sync()
    loaded = GuiSettings.load(store)
    assert loaded.language == "system"


def test_explicit_ru_choice_is_preserved(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.setValue("options/language", "ru")
    store.setValue("options/language_user_set", True)
    store.sync()
    loaded = GuiSettings.load(store)
    assert loaded.language == "ru"


def test_donate_thanked_roundtrip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert GuiSettings.load(store).donate_thanked is False  # default: prompt shown
    GuiSettings(donate_thanked=True).save(store)
    assert GuiSettings.load(store).donate_thanked is True
