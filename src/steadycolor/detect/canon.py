"""Canon detector: XF MP4 ``uuid``/``CNOP`` MakerNotes (CNLG/CNLC).

Canon Cinema EOS and EOS R5 Mark II XF-HEVC MP4s carry a ``uuid`` box
(usertype ``85c0b687820f11e08111f4ce462b6a48``) inside ``moov`` whose
``CNOP`` child holds ``CNLG`` (Canon Log selection) and ``CNLC`` (colour
space selection) as pairs of big-endian u32: ``[enabled, enum]``.

Live samples (2026-12-14, EOS R5 Mark II + EOS C80 under
``camera-test-sources/Canon``): CNLG ``[1, 2]`` on files Resolve reads
back as Input Gamma "Canon Log 2", ``[1, 3]`` for Canon Log 3, ``[0, 0]``
when Log is off (standard/HDR colr files — the detector then falls
through to the colr family).  CNLC ``[1, 1]`` accompanies every Log
sample, and Canon's R5 Mark II custom-picture guide pairs Canon Log
2/3 with Cinema Gamut, so only that value yields primaries; anything
else stays an honest incomplete-profile skip.  Enum 1 (presumably the
original Canon Log) is reported but has no mapping row yet — no live
sample shows it.  ExifTool leaves both atoms undefined
(``Unknown_CNLC``/``Unknown_CNLG``), hence this reader.

CRM (Canon RAW Light) uuid boxes carry CNOP without CNLG/CNLC and the
gamma lives only in Canon-private binary metadata (no public spec;
ExifTool exposes no gamma tag — checked 2026-12-14).  Detection for
``.crm`` therefore rests on vendor documentation (Adobe Camera Raw and
Apple Final Cut Pro both de-bayer Cinema RAW Light to Cinema Gamut +
Canon Log 2) plus the live Resolve importer assignment on the C80
sample (`Canon Cinema Gamut/Canon Log 2`, 2026-12-14): RAW Light
recording gamma is Canon Log 2 on every Cinema EOS body documenting
CRM decode.  XF MXF exposes no decodable gamma at all — it stays an
honest undetected skip.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import BinaryIO, Final

from . import Detection, register
from .boxes import Box, open_boxes, read_payload, walk

__all__ = ["CanonDetector", "detect_profile"]

_CANON_UUID: Final[bytes] = bytes.fromhex("85c0b687820f11e08111f4ce462b6a48")
_GAMMA_BY_ENUM: Final[dict[int, str]] = {
    1: "canon-log",
    2: "canon-log2",
    3: "canon-log3",
}
_CINEMA_GAMUT: Final[tuple[int, int]] = (1, 1)


def _pair(fh: BinaryIO, box: Box) -> tuple[int, int] | None:
    payload = read_payload(fh, box, limit=64)
    if len(payload) < 8:
        return None
    enabled, enum = struct.unpack(">II", payload[:8])
    return enabled, enum


def _cnop_pair(fh: BinaryIO, uuid_box: Box, wanted: bytes) -> tuple[int, int] | None:
    """One CNOP child's ``[enabled, enum]`` pair from a Canon uuid box."""
    for box in open_boxes(fh, uuid_box.payload + 16, uuid_box.end):
        if box.btype != b"CNOP":
            continue
        for child in open_boxes(fh, box.payload, box.end):
            if child.btype == wanted:
                return _pair(fh, child)
    return None


def detect_profile(path: str | Path) -> Detection:
    """Canon Log profile from the uuid/CNOP atoms, or an empty Detection."""
    empty = Detection(None, None, None, None)
    if Path(path).suffix.lower() == ".crm":
        # Canon RAW Light: fixed Cinema Gamut / Canon Log 2 decode (vendor
        # docs + live Resolve importer assignment, see module docstring).
        return Detection("Canon", "canon-log2", "canon-cinema-gamut", "crm")
    try:
        with Path(path).open("rb") as fh:
            fh.seek(0, 2)
            end = fh.tell()
            if end <= 0:
                return empty
            for box in walk(fh, 0, end):
                if box.btype != b"uuid" or box.size < 16:
                    continue
                fh.seek(box.payload)
                if fh.read(16) != _CANON_UUID:
                    continue
                cnl = _cnop_pair(fh, box, b"CNLG")
                if cnl is None:
                    continue
                enabled, enum = cnl
                gamma = _GAMMA_BY_ENUM.get(enum) if enabled == 1 else None
                if gamma is None:
                    # Log off (or an enum we cannot name): the colr family
                    # may still prove a standard/HDR profile on this file.
                    return empty
                primaries = "canon-cinema-gamut" if _cnop_pair(fh, box, b"CNLC") == _CINEMA_GAMUT else None
                return Detection("Canon", gamma, primaries, "cnop")
    except OSError:
        return empty
    return empty


class CanonDetector:
    vendor = "Canon"
    family_id = "canon"

    def detect(self, path: Path) -> Detection:
        return detect_profile(path)


register(CanonDetector())
