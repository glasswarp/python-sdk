"""Paint the Mona Lisa mosaic in MS Paint and save it to the Desktop.

EXAMPLE / CUSTOMER CODE — not platform. Showcase defaults match the high-res
plan (40 columns × ~60 rows, 18 quantized colors ≈ 2400 tiles). Override with
``MONA_COLS`` / ``MONA_COLORS`` if you need a faster smoke run.

  launch Paint → mosaic fill → Save As via address bar (shell:Desktop) → done

Paint is left open when the session ends (``keep_apps=True``).

For the long dialog-recovery variant see ``paint_mona_lisa_demo_robust.py``.
Safe-session hygiene: ``safe_session.py`` + docs.glasswarp.com/guides/safe-agent-sessions

Requires:
  pip install "glasswarp[grounding]"
  export GLASSWARP_API_KEY=gw_live_sk_...
"""

from __future__ import annotations

import os
import sys
import time

from glasswarp import GlasswarpClient, KeyDown, KeyPress, KeyUp, MouseClick

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit(
        'Mona Lisa demo needs Pillow: pip install "glasswarp[grounding]"'
    ) from exc

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
_SDK = os.path.join(_EXAMPLES, "..")
for p in (_EXAMPLES, _SDK):
    if p not in sys.path:
        sys.path.insert(0, p)

from paint_mark_demo import (  # noqa: E402
    _canvas_bounds,
    _chord,
    _click_named,
    _dismiss_paint_save_prompt,
    _set_primary_color,
)
from safe_session import (  # noqa: E402
    confirm_risky,
    ensure_app_allowed,
    log_intent,
    print_safe_session_banner,
)

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
PAINT_PATH = os.environ.get("PAINT_PATH", r"C:\Windows\System32\mspaint.exe")
MONA_SRC = os.environ.get(
    "MONA_SRC", os.path.join(_EXAMPLES, "assets", "mona_lisa.jpg")
)
# Showcase defaults = high-res plan (~40×60 ≈ 2400 tiles, 18 Edit-Colors visits).
# Same as paint_mona_lisa_demo_robust.py so glasswarp-demo / MCP / docs match.
GRID_COLS = int(os.environ.get("MONA_COLS", "40"))
PALETTE_SIZE = int(os.environ.get("MONA_COLORS", "18"))
# Input rate limit counts each event (~30/sec sustained, burst 60). Stay under
# the burst and pace batches so fills don't 429 mid-mosaic.
FILL_BATCH = int(os.environ.get("MONA_FILL_BATCH", "24"))
FILL_BATCH_PAUSE_S = float(os.environ.get("MONA_FILL_PAUSE", "0.85"))
GRID_DRAG_STEPS = int(os.environ.get("MONA_GRID_STEPS", "2"))
GRID_RGB = (40, 40, 44)
SAVE_NAME = os.environ.get("MONA_SAVE_NAME", "mona_glasswarp.jpg")


def _build_plan(
    path: str, cols: int, palette_size: int
) -> tuple[int, list[tuple[int, int, int]], list[list[int]]]:
    base = Image.open(path).convert("RGB")
    rows = max(1, round(cols * base.height / base.width))
    small = base.resize((cols, rows), Image.LANCZOS)
    quant = small.quantize(colors=palette_size, method=Image.Quantize.MEDIANCUT)
    flat = quant.getpalette() or []
    cell_index = [[quant.getpixel((c, r)) for c in range(cols)] for r in range(rows)]
    palette = [
        (flat[i * 3], flat[i * 3 + 1], flat[i * 3 + 2]) for i in range(palette_size)
    ]
    return rows, palette, cell_index


def _grid_geometry(
    bounds: tuple[int, int, int, int], cols: int, rows: int
) -> tuple[float, float, float, float]:
    left, top, right, bottom = bounds
    inset_x = int((right - left) * 0.04)
    inset_y = int((bottom - top) * 0.04)
    left, top = left + inset_x, top + inset_y
    right, bottom = right - inset_x, bottom - inset_y
    avail_w, avail_h = right - left, bottom - top
    mosaic_aspect = cols / rows
    avail_aspect = avail_w / avail_h
    if avail_aspect > mosaic_aspect:
        grid_h = float(avail_h)
        grid_w = grid_h * mosaic_aspect
    else:
        grid_w = float(avail_w)
        grid_h = grid_w / mosaic_aspect
    origin_x = left + (avail_w - grid_w) / 2
    origin_y = top + (avail_h - grid_h) / 2
    return origin_x, origin_y, grid_w / cols, grid_h / rows


def _draw_grid(
    gw: GlasswarpClient,
    sid: str,
    origin: tuple[float, float, float, float],
    cols: int,
    rows: int,
) -> None:
    left, top, cell_w, cell_h = origin
    right = int(left + cols * cell_w)
    bottom = int(top + rows * cell_h)
    for c in range(cols + 1):
        x = int(left + c * cell_w)
        gw.drag(sid, x, int(top), x, bottom, steps=GRID_DRAG_STEPS)
    for r in range(rows + 1):
        y = int(top + r * cell_h)
        gw.drag(sid, int(left), y, right, y, steps=GRID_DRAG_STEPS)


def _fill_mosaic(
    gw: GlasswarpClient,
    sid: str,
    origin: tuple[float, float, float, float],
    cols: int,
    palette: list[tuple[int, int, int]],
    cell_index: list[list[int]],
) -> None:
    left, top, cell_w, cell_h = origin
    by_color: dict[int, list[tuple[int, int]]] = {}
    for r, row in enumerate(cell_index):
        for c, idx in enumerate(row):
            by_color.setdefault(idx, []).append((c, r))
    order = sorted(by_color, key=lambda i: len(by_color[i]), reverse=True)

    _click_named(gw, sid, "fill with color", "fill with colour", "fill")
    for n, idx in enumerate(order, start=1):
        rgb = palette[idx]
        cells = by_color[idx]
        print(f"  → color {n}/{len(order)} rgb={rgb} tiles={len(cells)}")
        _dismiss_paint_save_prompt(gw, sid)
        _set_primary_color(gw, sid, rgb)
        _click_named(gw, sid, "fill with color", "fill with colour", "fill")
        events = [
            MouseClick(
                x=int(left + (c + 0.5) * cell_w),
                y=int(top + (r + 0.5) * cell_h),
            )
            for c, r in cells
        ]
        for i in range(0, len(events), FILL_BATCH):
            gw.send_input(sid, events[i : i + FILL_BATCH])
            if i + FILL_BATCH < len(events) and FILL_BATCH_PAUSE_S > 0:
                time.sleep(FILL_BATCH_PAUSE_S)


def _save_to_desktop(gw: GlasswarpClient, sid: str, filename: str) -> None:
    """One practical Save As path: address bar → shell:Desktop → short name.

    Assumes classic MS Paint common-file dialog. Retries Save As open once.
    """
    log_intent("save", "Save As to Desktop via shell:Desktop", name=filename)

    for attempt in range(2):
        _dismiss_paint_save_prompt(gw, sid)
        gw.key_press(sid, "F12")
        time.sleep(0.9)

        # Address bar (common dialog)
        _chord(gw, sid, "Alt", "d")
        time.sleep(0.35)
        gw.type_text(sid, "shell:Desktop")
        gw.key_press(sid, "Enter")
        time.sleep(0.6)

        # Focus filename: Alt+N is the standard common-dialog accelerator.
        _chord(gw, sid, "Alt", "n")
        time.sleep(0.25)
        _chord(gw, sid, "Control", "a")
        gw.type_text(sid, filename)
        time.sleep(0.2)

        # Prefer JPEG when the type combo is reachable; ignore if not.
        try:
            _chord(gw, sid, "Alt", "t")
            time.sleep(0.2)
            gw.type_text(sid, "JPEG")
            gw.key_press(sid, "Enter")
            time.sleep(0.25)
            _chord(gw, sid, "Alt", "n")
            time.sleep(0.15)
            _chord(gw, sid, "Control", "a")
            gw.type_text(sid, filename)
        except Exception:
            pass

        gw.key_press(sid, "Enter")
        time.sleep(0.7)

        # Overwrite / confirm → Enter once if a dialog is up.
        names = {(t.name or "").lower() for t in gw.list_targets(sid)}
        if any("already exists" in n or "replace" in n or "confirm" in n for n in names):
            gw.key_press(sid, "Enter")
            time.sleep(0.4)

        # Success heuristic: Save As dialog gone (no "save as" / file name).
        names = {(t.name or "").lower() for t in gw.list_targets(sid)}
        still_dialog = any(
            "save as" in n or n in ("file name:", "file name") for n in names
        )
        if not still_dialog:
            print(f"  → saved {filename} on Desktop (shell:Desktop)")
            return
        print(f"  warn: Save As still open (attempt {attempt + 1}) — retry")

    raise RuntimeError(
        "Save As did not complete. On flaky Paint builds try:\n"
        "  python examples/paint_mona_lisa_demo_robust.py"
    )


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")
    if not os.path.exists(MONA_SRC):
        raise SystemExit(f"Source image not found: {MONA_SRC}")

    print_safe_session_banner(mode="example/paint_mona_lisa_demo")
    ensure_app_allowed(PAINT_PATH)
    if not confirm_risky(f"Save As {SAVE_NAME} to Desktop", kind="save_as"):
        raise SystemExit("Save As denied (REQUIRE_CONFIRM=1)")

    rows, palette, cell_index = _build_plan(MONA_SRC, GRID_COLS, PALETTE_SIZE)
    tiles = GRID_COLS * rows
    print(
        f"Plan: {GRID_COLS}x{rows} = {tiles} tiles, "
        f"{len({i for row in cell_index for i in row})} colors"
    )

    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rig = next((r for r in gw.list_rigs() if r.online and r.api_access_enabled), None)
    if not rig:
        raise SystemExit("No online rig with API access enabled")
    print(f"Rig: {rig.name} ({rig.id})")

    for existing in gw.list_sessions():
        if existing.rig_id == rig.id and existing.status == "active":
            print(f"  → ending leftover session {existing.session_id}")
            try:
                gw.end_session(existing.session_id)
            except Exception as exc:
                print(f"  warn: end_session failed: {exc}")
            time.sleep(0.4)

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    sid = session.session_id
    print(f"Session: {sid}")
    print("Live View: Console → Sessions → Eye")
    print("Paint will stay open after the session ends (keep_apps).")
    time.sleep(1.0)

    try:
        log_intent(0, "launch_app", app=PAINT_PATH)
        print(f"  → launch_app {PAINT_PATH}")
        print(f"  launch_app result: {gw.launch_app(sid, PAINT_PATH)}")
        time.sleep(2.0)

        gw.send_input(
            sid,
            [KeyDown(key="Meta"), KeyPress(key="ArrowUp"), KeyUp(key="Meta")],
        )
        time.sleep(0.6)

        # Full native frame so canvas bounds match click coordinates 1:1.
        shot = gw.screenshot(sid, max_width=None, quality=90)
        bounds = _canvas_bounds(shot.jpeg)
        print(
            f"  → canvas={bounds} native={shot.native_width}x{shot.native_height}"
        )
        origin = _grid_geometry(bounds, GRID_COLS, rows)
        left, top, cell_w, cell_h = origin
        gw.click(
            sid,
            int(left + cell_w * GRID_COLS / 2),
            int(top + cell_h * rows / 2),
        )
        time.sleep(0.3)

        print(f"  → drawing {GRID_COLS}x{rows} grid")
        _set_primary_color(gw, sid, GRID_RGB)
        _click_named(gw, sid, "pencil")
        _draw_grid(gw, sid, origin, GRID_COLS, rows)

        print("  → filling tiles")
        _fill_mosaic(gw, sid, origin, GRID_COLS, palette, cell_index)
        time.sleep(0.4)

        _save_to_desktop(gw, sid, SAVE_NAME)

        final = gw.screenshot(sid, max_width=1280, quality=90)
        with open("paint_mona_lisa_verify.jpg", "wb") as f:
            f.write(final.jpeg)
        print("  → wrote paint_mona_lisa_verify.jpg (local verify frame)")
        print(f"Result: ok — {SAVE_NAME} on the rig Desktop; Paint left open")
    finally:
        # End metering / indicator, but do not kill mspaint.
        gw.end_session(sid, keep_apps=True)
        print("Session ended (Paint kept open).")


if __name__ == "__main__":
    main()
