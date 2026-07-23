"""Minesweeper board CV → Glasswarp grounding Targets.

EXAMPLE / CUSTOMER CODE — part of the agent "brain," not Glasswarp platform code
(docs.glasswarp.com (eyes and hands; you supply the brain)). Task-specific vision (reading a game board) lives in the
customer/example layer; the platform supplies the pixels (``observe``), grounding
primitives (``targets``), and native input (``click_target``).

Detects Google Minesweeper's green checkerboard, then builds SDK
``Target`` list for SoM + ``click_target``.
"""

from __future__ import annotations

import io
from collections import Counter
from dataclasses import dataclass

from PIL import Image

from glasswarp import Target, targets_from_grid


@dataclass
class BoardGrid:
    """Board in *native desktop* pixels."""

    x0: int
    y0: int
    x1: int
    y1: int
    rows: int
    cols: int

    def to_targets(self) -> list[Target]:
        return targets_from_grid(
            x0=self.x0,
            y0=self.y0,
            x1=self.x1,
            y1=self.y1,
            rows=self.rows,
            cols=self.cols,
            source="grid",
        )


def _is_tile_green(r: int, g: int, b: int) -> bool:
    return 150 <= r <= 190 and 190 <= g <= 230 and 50 <= b <= 110


def _is_covered_tile(r: int, g: int, b: int) -> bool:
    """Unopened Google Minesweeper tile (green checker), not opened/flag/mine."""
    if _is_tile_green(r, g, b):
        return True
    # Slightly wider green (anti-alias / compression)
    if 140 <= r <= 200 and 180 <= g <= 235 and 40 <= b <= 120 and g > r and g > b + 40:
        return True
    return False


def _is_opened_or_ui(r: int, g: int, b: int) -> bool:
    """Opened dirt, number cell, or non-tile (clearly not a covered green)."""
    # Tan / dirt opened empty
    if 170 <= r <= 230 and 140 <= g <= 200 and 70 <= b <= 150 and r >= g:
        return True
    # Cool gray / blue-gray number pads in Google Minesweeper
    if 130 <= r <= 180 and 140 <= g <= 190 and 150 <= b <= 210 and b >= r:
        return True
    return False


def _densest_span(counts: Counter[int], length: int) -> tuple[int, int] | None:
    arr = [counts.get(i, 0) for i in range(length)]
    if not arr or max(arr) == 0:
        return None
    thr = max(3, max(arr) // 6)
    active = [i for i, v in enumerate(arr) if v >= thr]
    if not active:
        return None
    best: tuple[int, int] | None = None
    start = prev = active[0]
    for i in active[1:] + [None]:
        if i is None or i != prev + 1:
            span = (start, prev)
            if best is None or span[1] - span[0] > best[1] - best[0]:
                best = span
            if i is not None:
                start = i
        if i is not None:
            prev = i
    return best


def _period_1d(values: list[int], *, min_run: int = 8, max_run: int = 48) -> int | None:
    if len(values) < 20:
        return None
    diffs = [abs(values[i] - values[i - 1]) for i in range(1, len(values))]
    thr = max(3, sorted(diffs)[int(0.8 * len(diffs))])
    idx = [i for i, d in enumerate(diffs) if d >= thr]
    if len(idx) < 4:
        thr = 3
        idx = [i for i, d in enumerate(diffs) if d >= thr]
    gaps = [idx[i + 1] - idx[i] for i in range(len(idx) - 1)]
    gaps = [g for g in gaps if min_run <= g <= max_run]
    if len(gaps) < 3:
        return None
    gaps.sort()
    return gaps[len(gaps) // 2]


def detect_board_in_jpeg(jpeg: bytes) -> tuple[int, int, int, int, int, int] | None:
    """Return (x0,y0,x1,y1,rows,cols) in JPEG pixel space, or None."""
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    w, h = img.size
    xs: Counter[int] = Counter()
    ys: Counter[int] = Counter()
    pix = img.load()
    assert pix is not None
    for y in range(h):
        for x in range(w):
            r, g, b = pix[x, y]
            if _is_tile_green(r, g, b):
                xs[x] += 1
                ys[y] += 1

    xr = _densest_span(xs, w)
    yr = _densest_span(ys, h)
    if xr is None or yr is None:
        return None
    x0, x1 = xr
    y0, y1 = yr
    if x1 - x0 < 80 or y1 - y0 < 80:
        return None

    period_w: int | None = None
    for y in (y0 + 12, y0 + 24, y0 + 36):
        if y >= y1:
            break
        vals = [pix[x, y][1] for x in range(x0, x1)]
        period_w = _period_1d(vals)
        if period_w:
            break

    period_h: int | None = None
    for x in (x0 + 12, x0 + 28, x0 + 44):
        if x >= x1:
            break
        vals = [pix[x, y][1] for y in range(y0, y1)]
        period_h = _period_1d(vals)
        if period_h:
            break

    bw = x1 - x0
    bh = y1 - y0
    period = None
    if period_w and period_h:
        period = (period_w + period_h) / 2.0
    elif period_w:
        period = float(period_w)
    elif period_h:
        period = float(period_h)

    if period:
        cols = max(5, int(round(bw / period)))
        rows = max(5, int(round(bh / period)))
    else:
        aspect = bw / max(1, bh)
        if aspect > 1.15:
            cols, rows = 18, 14
        elif bw < 220:
            cols, rows = 8, 8
        else:
            cols, rows = 16, 16

    known = [(8, 8), (9, 9), (14, 18), (18, 14), (16, 16), (20, 24), (24, 20)]
    best = (rows, cols)
    best_score = abs((bw / cols) - (bh / rows))
    for kr, kc in known:
        score = abs((bw / kc) - (bh / kr))
        if score < best_score:
            best_score = score
            best = (kr, kc)
    rows, cols = best

    cell_w = bw / cols
    cell_h = bh / rows
    x1 = int(round(x0 + cell_w * cols))
    y1 = int(round(y0 + cell_h * rows))
    return x0, y0, x1, y1, rows, cols


def detect_grid(
    jpeg: bytes,
    *,
    native_w: int,
    native_h: int,
) -> BoardGrid | None:
    box = detect_board_in_jpeg(jpeg)
    if box is None:
        return None
    x0, y0, x1, y1, rows, cols = box
    img = Image.open(io.BytesIO(jpeg))
    jw, jh = img.size
    sx = native_w / max(1, jw)
    sy = native_h / max(1, jh)
    return BoardGrid(
        x0=int(round(x0 * sx)),
        y0=int(round(y0 * sy)),
        x1=int(round(x1 * sx)),
        y1=int(round(y1 * sy)),
        rows=rows,
        cols=cols,
    )


def _cell_sample_rgb(
    pix,
    *,
    jx0: int,
    jy0: int,
    jx1: int,
    jy1: int,
) -> tuple[int, int, int]:
    """Average a few pixels near cell center (JPEG space)."""
    cx = (jx0 + jx1) // 2
    cy = (jy0 + jy1) // 2
    samples: list[tuple[int, int, int]] = []
    for dx, dy in ((0, 0), (-2, 0), (2, 0), (0, -2), (0, 2)):
        x, y = cx + dx, cy + dy
        if jx0 <= x < jx1 and jy0 <= y < jy1:
            samples.append(pix[x, y][:3])  # type: ignore[index]
    if not samples:
        return (0, 0, 0)
    n = len(samples)
    return (
        sum(s[0] for s in samples) // n,
        sum(s[1] for s in samples) // n,
        sum(s[2] for s in samples) // n,
    )


def filter_unopened_targets(
    jpeg: bytes,
    targets: list[Target],
    *,
    native_w: int,
    native_h: int,
) -> list[Target]:
    """Keep only still-covered (green) cells — skip opened / flagged / mines.

    SoM then labels only clickable cells so the VLM can still read numbers
    on opened tiles.
    """
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    jw, jh = img.size
    pix = img.load()
    assert pix is not None
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)
    out: list[Target] = []
    for t in targets:
        jx0 = int(t.x * sx)
        jy0 = int(t.y * sy)
        jx1 = int((t.x + t.w) * sx)
        jy1 = int((t.y + t.h) * sy)
        r, g, b = _cell_sample_rgb(pix, jx0=jx0, jy0=jy0, jx1=jx1, jy1=jy1)
        if _is_opened_or_ui(r, g, b):
            continue
        if _is_covered_tile(r, g, b):
            out.append(t)
    return out


def snap_target_to_covered(
    jpeg: bytes,
    target: Target,
    *,
    native_w: int,
    native_h: int,
) -> Target | None:
    """If grid drift put the center on an opened cell, snap to a covered pixel in-bbox.

    Returns a copy of ``target`` with x/y/w/h collapsed to a 1px click point, or
    None if no covered pixel is found in the cell.
    """
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    jw, jh = img.size
    pix = img.load()
    assert pix is not None
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)
    jx0 = max(0, int(target.x * sx))
    jy0 = max(0, int(target.y * sy))
    jx1 = min(jw, int((target.x + target.w) * sx))
    jy1 = min(jh, int((target.y + target.h) * sy))
    if jx1 <= jx0 or jy1 <= jy0:
        return None

    def at(jx: int, jy: int) -> tuple[int, int, int]:
        return pix[jx, jy][:3]  # type: ignore[index]

    cx = (jx0 + jx1) // 2
    cy = (jy0 + jy1) // 2
    r, g, b = at(cx, cy)
    if _is_covered_tile(r, g, b) and not _is_opened_or_ui(r, g, b):
        return target

    # Spiral / scan for a covered pixel inside this cell
    best: tuple[int, int] | None = None
    for y in range(jy0 + 2, jy1 - 2, 2):
        for x in range(jx0 + 2, jx1 - 2, 2):
            rr, gg, bb = at(x, y)
            if _is_covered_tile(rr, gg, bb) and not _is_opened_or_ui(rr, gg, bb):
                best = (x, y)
                break
        if best:
            break
    if best is None:
        return None

    # Map jpeg click point back to native; keep a small hit box for Target.center
    jx, jy = best
    nx = int(round(jx / sx))
    ny = int(round(jy / sy))
    return Target(
        id=target.id,
        x=nx,
        y=ny,
        w=max(2, int(round(2 / sx))),
        h=max(2, int(round(2 / sy))),
        role=target.role,
        name=target.name,
        source=target.source or "grid-snap",
    )


def cell_rgb_at_target(
    jpeg: bytes,
    target: Target,
    *,
    native_w: int,
    native_h: int,
) -> tuple[int, int, int]:
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    jw, jh = img.size
    pix = img.load()
    assert pix is not None
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)
    cx = int((target.x + target.w / 2) * sx)
    cy = int((target.y + target.h / 2) * sy)
    cx = min(max(0, cx), jw - 1)
    cy = min(max(0, cy), jh - 1)
    return pix[cx, cy][:3]  # type: ignore[index]


def board_changed(
    before_jpeg: bytes,
    after_jpeg: bytes,
    *,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    native_w: int,
    native_h: int,
    threshold: float = 2.5,
) -> tuple[bool, float]:
    """Mean abs RGB diff on the board ROI (JPEG space). Returns (changed, mad)."""
    a = Image.open(io.BytesIO(before_jpeg)).convert("RGB")
    b = Image.open(io.BytesIO(after_jpeg)).convert("RGB")
    jw, jh = a.size
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)
    box = (
        max(0, int(x0 * sx)),
        max(0, int(y0 * sy)),
        min(jw, int(x1 * sx)),
        min(jh, int(y1 * sy)),
    )
    ca = a.crop(box)
    cb = b.crop(box)
    if ca.size != cb.size:
        cb = cb.resize(ca.size)
    pa, pb = ca.load(), cb.load()
    assert pa is not None and pb is not None
    w, h = ca.size
    total = 0.0
    n = 0
    step = 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            ra, ga, ba = pa[x, y]
            rb, gb, bb = pb[x, y]
            total += abs(ra - rb) + abs(ga - gb) + abs(ba - bb)
            n += 1
    mad = (total / max(1, n)) / 3.0
    return mad >= threshold, mad


# Cell state codes returned by read_board:
COVERED = -2
FLAG = -1
MINE = -3
UNKNOWN = -4
# 0..8 = revealed number (0 = opened empty)

# Reference colours (approx Google Minesweeper palette). Digit ink colours first,
# then background colours we must NOT count as ink.
_DIGIT_REFS: dict[int, tuple[int, int, int]] = {
    1: (25, 118, 210),   # blue
    2: (56, 142, 60),    # green
    3: (211, 47, 47),    # red
    4: (123, 31, 162),   # purple
    5: (255, 143, 0),    # amber
    6: (0, 151, 167),    # teal
    7: (66, 66, 66),     # near-black
    8: (120, 120, 120),  # gray
}
# Background colours (tan opened shades, covered greens, white). Ink pixels are
# those far from ALL of these.
_TAN_REFS: list[tuple[int, int, int]] = [
    (229, 194, 159),
    (216, 183, 152),
    (210, 190, 155),
    (191, 163, 132),
    (200, 175, 145),
]
_GREEN_REFS: list[tuple[int, int, int]] = [
    (170, 215, 81),
    (162, 208, 73),
    (150, 190, 90),
]
_WHITE_REF = (255, 255, 255)
# An ink pixel must be at least this far (squared) from every background ref.
_INK_MIN_BG_D2 = 5000


def _dist2(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _min_d2(p: tuple[int, int, int], refs) -> int:
    return min(_dist2(p, ref) for ref in refs)


def _classify_cell(
    pix,
    *,
    jx0: int,
    jy0: int,
    jx1: int,
    jy1: int,
) -> int:
    """Classify one cell's interior into COVERED / FLAG / 0..8.

    Strategy: decide covered vs opened by green fraction, then for opened cells
    average the true *ink* pixels (far from tan/green/white) and match that
    average to the nearest digit colour. Averaging is far more stable than
    per-pixel voting against anti-aliased edges.
    """
    iw = jx1 - jx0
    ih = jy1 - jy0
    ax0 = jx0 + max(1, iw // 5)
    ay0 = jy0 + max(1, ih // 5)
    ax1 = jx1 - max(1, iw // 5)
    ay1 = jy1 - max(1, ih // 5)
    if ax1 <= ax0 or ay1 <= ay0:
        return UNKNOWN

    total = 0
    green = 0
    ink_sum = [0, 0, 0]
    ink_n = 0
    red_ink = 0
    for y in range(ay0, ay1):
        for x in range(ax0, ax1):
            p = pix[x, y][:3]
            total += 1
            dg = _min_d2(p, _GREEN_REFS)
            dt = _min_d2(p, _TAN_REFS)
            dw = _dist2(p, _WHITE_REF)
            if dg <= dt and dg <= dw and dg < _INK_MIN_BG_D2:
                green += 1
                continue
            if min(dg, dt, dw) < _INK_MIN_BG_D2:
                continue  # background (tan / white)
            # genuine ink
            ink_sum[0] += p[0]
            ink_sum[1] += p[1]
            ink_sum[2] += p[2]
            ink_n += 1
            if p[0] > 150 and p[1] < 110 and p[2] < 110:
                red_ink += 1

    if total == 0:
        return UNKNOWN

    # Detonated mine = the whole cell is red (not just a red "3" digit on tan).
    if red_ink > total * 0.40:
        return MINE

    if green / total > 0.45:
        # A flag is a red mark on green; require a lot of red to avoid a stray
        # red digit bleeding in from a neighbour.
        if red_ink > total * 0.12:
            return FLAG
        return COVERED

    # Opened cell. Three outcomes:
    #   - clear digit ink that matches a colour  → 1..8
    #   - essentially no ink                     → 0 (empty)
    #   - some ink but ambiguous                 → UNKNOWN (never guess 0!)
    # Misreading a number as empty (0) is the most dangerous error: 0 marks all
    # neighbours safe. So only return 0 when the cell is genuinely blank.
    digit_thresh = max(8, total // 22)
    faint_ink = max(3, total // 90)
    if ink_n >= digit_thresh:
        avg = (ink_sum[0] // ink_n, ink_sum[1] // ink_n, ink_sum[2] // ink_n)
        best_digit = min(_DIGIT_REFS, key=lambda k: _dist2(avg, _DIGIT_REFS[k]))
        if _dist2(avg, _DIGIT_REFS[best_digit]) < 5000:
            return best_digit
        return UNKNOWN  # ink present but colour unclear — don't assume empty
    if ink_n > faint_ink:
        return UNKNOWN  # a little ink → possibly a faint digit; don't call it 0
    return 0


def read_board(
    jpeg: bytes,
    grid: "BoardGrid",
    *,
    native_w: int,
    native_h: int,
) -> list[list[int]]:
    """Read the board into a ``rows x cols`` matrix of cell-state codes.

    Values: COVERED(-2), FLAG(-1), MINE(-3), UNKNOWN(-4), or 0..8 revealed.
    Uses colour classification per cell (no OCR / model needed).
    """
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    jw, jh = img.size
    pix = img.load()
    assert pix is not None
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)

    jx0 = grid.x0 * sx
    jy0 = grid.y0 * sy
    cell_w = (grid.x1 - grid.x0) * sx / grid.cols
    cell_h = (grid.y1 - grid.y0) * sy / grid.rows

    board: list[list[int]] = []
    for r in range(grid.rows):
        row: list[int] = []
        for c in range(grid.cols):
            cx0 = int(round(jx0 + c * cell_w))
            cy0 = int(round(jy0 + r * cell_h))
            cx1 = int(round(jx0 + (c + 1) * cell_w))
            cy1 = int(round(jy0 + (r + 1) * cell_h))
            cx0 = max(0, min(jw - 1, cx0))
            cy0 = max(0, min(jh - 1, cy0))
            cx1 = max(cx0 + 1, min(jw, cx1))
            cy1 = max(cy0 + 1, min(jh, cy1))
            row.append(_classify_cell(pix, jx0=cx0, jy0=cy0, jx1=cx1, jy1=cy1))
        board.append(row)
    return board


def looks_like_game_over(
    jpeg: bytes,
    *,
    box_native: tuple[int, int, int, int] | None = None,
    native_w: int = 0,
    native_h: int = 0,
) -> bool:
    """Heuristic loss signal: the detonated mine cell is bright red.

    Google Minesweeper on loss paints the clicked mine as a solid red square
    (one cell ≈ 0.5–1% of the board), so scan the board ROI with a low
    threshold. Restricting to the board avoids red UI chrome (bookmarks, etc).
    """
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    pix = img.load()
    assert pix is not None
    w, h = img.size

    if box_native and native_w and native_h:
        sx = w / max(1, native_w)
        sy = h / max(1, native_h)
        x0 = max(0, int(box_native[0] * sx))
        y0 = max(0, int(box_native[1] * sy))
        x1 = min(w, int(box_native[2] * sx))
        y1 = min(h, int(box_native[3] * sy))
    else:
        x0, y0, x1, y1 = w // 4, h // 4, (3 * w) // 4, (3 * h) // 4

    red = 0
    n = 0
    for y in range(y0, y1, 2):
        for x in range(x0, x1, 2):
            r, g, b = pix[x, y]
            n += 1
            # Bright red detonated-mine square
            if r > 190 and g < 110 and b < 110:
                red += 1
    return n > 0 and (red / n) > 0.004
