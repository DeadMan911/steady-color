"""Mapping table tests."""

from __future__ import annotations

from steadycolor.detect import Detection
from steadycolor.mapping import map_detection


def test_known_pairs() -> None:
    det = Detection("Sony", "s-log3-cine", "s-gamut3-cine", "nrt")
    assert map_detection(det).target == "S-Gamut3.Cine/S-Log3"
    assert map_detection(Detection("Sony", "s-log3", "s-gamut3", "nrt")).target == "S-Gamut3/S-Log3"
    assert map_detection(Detection("Sony", "s-log2", "s-gamut", "nrt")).target == "S-Gamut/S-Log2"


def test_standard_rec709_maps_to_explicit_scene_pair() -> None:
    """Plain Rec.709 captures get the explicit pair (owner, 2026-12-14;
    live probe6): never left to project/timeline inheritance.  BT.2020
    primaries keep the proven Rec.2020 (Scene) row."""
    res = map_detection(Detection("Sony", "rec709", "rec709", "nrt"))
    assert res.target == "Rec.709 (Scene)" and res.skip_reason is None
    res2020 = map_detection(Detection("colr/CICP", "rec709", "bt2020", "colr"))
    assert res2020.target == "Rec.2020 (Scene)"


def test_unknown_skipped() -> None:
    res = map_detection(Detection("Sony", "x-log", "x-gamut", "nrt"))
    assert res.target is None and "неизвестная пара" in (res.skip_reason or "")


def test_proven_vendor_pairs() -> None:
    assert (
        map_detection(Detection("Panasonic", "v-log", "v-gamut", "p2-xml")).target
        == "Panasonic V-Gamut/V-Log"
    )
    assert map_detection(Detection("DJI", "d-log", "d-gamut", "djmd")).target == "DJI D-Gamut/D-Log"


def test_unmapped_profiles_have_explicit_reasons() -> None:
    dlogm = map_detection(Detection("DJI", "d-log-m", "d-gamut", "djmd"))
    # Corrected twice 2026-12-12: no certified D-Log M pair in Resolve; the
    # former hybrid "DJI D-Gamut" normalizes to the D-Log pair (owner live
    # check: visibly wrong frames), and a bare "Rec.709" write leaves a
    # polluted Input Gamma untouched. The combined preset "Rec.709 (Scene)"
    # write is the live-probed repair (sets the gamma itself).
    assert dlogm.target == "Rec.709 (Scene)" and dlogm.skip_reason is None
    braw = map_detection(
        Detection(
            "Blackmagic",
            "bmd-film-gen5",
            "blackmagic-design",
            "braw-slate",
            note="Blackmagic Design Film Gen 5",
        )
    )
    assert braw.target is None and "BRAW" in (braw.skip_reason or "")


def test_incomplete_skipped() -> None:
    res = map_detection(Detection("Sony", "s-log3-cine", None, "nrt"))
    assert res.target is None and "неполный" in (res.skip_reason or "")


def test_not_detected() -> None:
    res = map_detection(Detection(None, None, None, None))
    assert res.target is None and "не найден" in (res.skip_reason or "")


def test_dlog2_pair_mapping_is_explicit() -> None:
    """D-Log2: write-probed live on Resolve 21.2.1 (no sample file yet)."""
    res = map_detection(Detection("DJI", "d-log2", "d-gamut2", "dji-djmd"))
    assert res.target == "DJI D-Gamut2/D-Log2" and res.skip_reason is None


def test_unconfirmed_dji_profiles_skip_with_reason() -> None:
    det = map_detection(Detection("DJI", "d-cinelike", "d-gamut", "dji-djmd"))
    assert det.target is None and (det.skip_reason or "")


def test_canon_log_pairs() -> None:
    """Canon Log 2/3: pair strings live-probed 2026-12-14 (CNOP enums 2/3)."""
    res2 = map_detection(Detection("Canon", "canon-log2", "canon-cinema-gamut", "cnop"))
    assert res2.target == "Canon Cinema Gamut/Canon Log 2" and res2.skip_reason is None
    res3 = map_detection(Detection("Canon", "canon-log3", "canon-cinema-gamut", "cnop"))
    assert res3.target == "Canon Cinema Gamut/Canon Log 3" and res3.skip_reason is None
    # Enum 1 (original Canon Log) is detected but has no sample-backed row yet.
    res1 = map_detection(Detection("Canon", "canon-log", "canon-cinema-gamut", "cnop"))
    assert res1.target is None and "неизвестная пара" in (res1.skip_reason or "")


def test_hdr_combined_presets() -> None:
    """HLG/PQ: combined presets live-probed 2026-12-14 (§5.1)."""
    for gamma, primaries in (
        ("hlg-slog3ootf", "rec2020"),
        ("rec2100-hlg", "rec2020"),
        ("hlg", "bt2020"),
    ):
        res = map_detection(Detection("Sony", gamma, primaries, "nrt"))
        assert res.target == "Rec.2100 HLG" and res.skip_reason is None, gamma
    pq = map_detection(Detection("colr/CICP", "pq", "bt2020", "colr"))
    assert pq.target == "Rec.2100 ST2084" and pq.skip_reason is None


def test_sony_looks_skip_with_reason() -> None:
    """Cine2 / Cine4 / HLG-on-709: no exact Resolve pair (probed).
    S-Cinetone is directed to the explicit Rec.709 pair instead (owner,
    2026-12-14; live probe6)."""
    scinetone = map_detection(Detection("Sony", "s-cinetone", "rec709", "nrt"))
    assert scinetone.target == "Rec.709 (Scene)" and scinetone.skip_reason is None
    cases = (
        (Detection("Sony", "ex-cine2", "rec709", "nrt"), "Cine 2"),
        (Detection("Sony", "ex-cine4", "rec709", "nrt"), "Cine 4"),
        (Detection("Sony", "hlg-slog3ootf", "rec709", "nrt"), "Rec.709"),
    )
    for det, fragment in cases:
        res = map_detection(det)
        assert res.target is None and fragment in (res.skip_reason or ""), det.gamma
