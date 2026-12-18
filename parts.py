"""Allowed parts for kids' builds: common bricks, plates, tiles, slopes, hinges, windows, doors and wheels.

Rules work on the LDraw part description (first line of the part file), so new moulds of the
same piece are allowed without listing every part number.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

LIB = Path(os.environ.get("LDRAW_LIBRARY_PATH", "/opt/ldraw"))

# (pattern on the description, max width, max length) — sizes in studs, None for no size check.
RULES: list[tuple[str, int | None, int | None]] = [
    (r"^Brick\s+(\d+) x\s+(\d+)( x\s+\d+)?$", 2, 8),
    (r"^Brick\s+1 x\s+1 with Headlight$", None, None),
    (r"^Brick\s+(\d+) x\s+(\d+) Round", 2, 2),
    (r"^Plate\s+(\d+) x\s+(\d+)$", 6, 8),
    (r"^Plate\s+(\d+) x\s+(\d+) Round", 2, 2),
    (r"^Plate\s+2 x\s+2 with 2 Wheel Pins$", None, None),
    (r"^Plate\s+1 x\s+2 with Wheel Holder", None, None),
    (r"^Tile\s+(\d+) x\s+(\d+)", 2, 8),
    (r"^Slope Brick (18|33|45)\s+(\d+) x\s+(\d+)", None, None),
    (r"^Hinge (Brick|Plate)?\s*1 x\s+[24]", None, None),
    (r"^Hinge\s+1 x\s+2 (Top|Base)$", None, None),
    (r"^Hinge Plate\s+1 x\s+2 with [23] Fingers", None, None),
    (r"^(Window|Glass for Window|Door)\s+1 x\s+[24] x\s+[23]", None, None),
    (r"^Wheel Rim", None, None),
    (r"^Tyre", None, None),
    (r"^Bracket\s+1 x\s+[12] - [12] x\s+[12]", None, None),
]

PROMPT = """Rules for this build: it is for children aged 7 and 10 to build at home from ordinary bricks.
- Keep it small: about 40 to 120 pieces, no bigger than 16x16 studs.
- Use only common parts: standard bricks (1x1 to 2x8), plates (1x1 to 6x8), tiles (up to 2x8), slopes (18, 33 and 45 degree, including inverted), 1x2 and 1x4 hinge bricks/plates, windows and doors (1x2x2, 1x2x3, 1x4x3 frames), wheels with tyres and wheel-pin plates or wheel holders, round 1x1 and 2x2 bricks and plates, headlight bricks and 1x2 brackets.
- No Technic beams, no minifigures, no printed or decorated parts, no clips, bars or large specialised pieces.
- Use clear, bright colours."""


def describe(part: str) -> str:
    for d in ("parts", "p"):
        f = LIB / d / part.lower()
        if f.exists():
            line = f.open(encoding="utf-8", errors="replace").readline()
            desc = re.sub(r"^0\s*", "", line).strip()
            m = re.match(r"^~Moved to (\S+)", desc)
            return describe(m.group(1) + ".dat") if m else desc
    return part


def allowed(desc: str) -> bool:
    desc = desc.replace("~", "")
    for pat, w, l in RULES:
        m = re.match(pat, desc)
        if not m:
            continue
        if w is None:
            return True
        a, b = sorted(int(x) for x in m.groups()[:2])
        return a <= w and b <= l
    return False


def check_ldr(ldr: Path) -> list[str]:
    """Return the descriptions of parts in the build that aren't allowed (one entry per part type)."""
    bad: dict[str, None] = {}
    for line in ldr.read_text().splitlines():
        bits = line.split()
        if len(bits) >= 15 and bits[0] == "1" and bits[-1].lower().endswith(".dat"):
            desc = describe(bits[-1])
            if not allowed(desc):
                bad[f"{desc} ({bits[-1]})"] = None
    return list(bad)
