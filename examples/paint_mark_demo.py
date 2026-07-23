"""Paint — draw a Glasswarp outline wordmark on a real Windows PC.

EXAMPLE / CUSTOMER CODE — not platform. docs.glasswarp.com (eyes and hands; you supply the brain): Glasswarp gives
the agent *eyes and hands*; this script is the *brain* that decides what to draw.

Loop:
  launch_app(mspaint) → theme canvas → drag GLASSWARP wordmark → screenshot

Competitive frame vs VNC: native-res GPU capture + precise native drag input on
a real Win32/app canvas — not a soft framebuffer guessing clicks.

Requires:
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
  Host daemon rebuilt with mouse_down / mouse_up support (API drag).
"""

from __future__ import annotations

import io
import os
import sys
import time

from glasswarp import GlasswarpClient, KeyDown, KeyPress, KeyUp

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit(
        'Paint demo needs Pillow: pip install "glasswarp[grounding]"'
    ) from exc

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
_SDK = os.path.join(_EXAMPLES, "..")
for p in (_EXAMPLES, _SDK):
    if p not in sys.path:
        sys.path.insert(0, p)

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)

# Windows 10/11 Paint
PAINT_PATH = os.environ.get("PAINT_PATH", r"C:\Windows\System32\mspaint.exe")

# Exact web theme tokens: hsl(222 40% 6%) and hsl(192 90% 50%).
BACKGROUND_RGB = (9, 13, 21)
CYAN_RGB = (13, 196, 242)
WORDMARK = "GLASSWARP"

# A compact geometric stroke font. Separate polylines keep counters hollow.
GLYPHS: dict[str, list[list[tuple[float, float]]]] = {
    "A": [[(0, 1), (0.5, 0), (1, 1)], [(0.22, 0.58), (0.78, 0.58)]],
    "G": [[(1, 0.18), (0.82, 0), (0.2, 0), (0, 0.2), (0, 0.8),
           (0.2, 1), (0.82, 1), (1, 0.82), (1, 0.58), (0.56, 0.58)]],
    "L": [[(0, 0), (0, 1), (1, 1)]],
    "P": [[(0, 1), (0, 0), (0.72, 0), (1, 0.18), (1, 0.43),
           (0.72, 0.58), (0, 0.58)]],
    "R": [[(0, 1), (0, 0), (0.72, 0), (1, 0.18), (1, 0.43),
           (0.72, 0.58), (0, 0.58)], [(0.56, 0.58), (1, 1)]],
    "S": [[(1, 0.15), (0.82, 0), (0.2, 0), (0, 0.18), (0, 0.42),
           (0.2, 0.52), (0.8, 0.52), (1, 0.65), (1, 0.83),
           (0.82, 1), (0.18, 1), (0, 0.84)]],
    "W": [[(0, 0), (0.18, 1), (0.5, 0.62), (0.82, 1), (1, 0)]],
}


def _chord(gw: GlasswarpClient, sid: str, modifier: str, key: str) -> None:
    gw.send_input(
        sid,
        [KeyDown(key=modifier), KeyPress(key=key), KeyUp(key=modifier)],
    )


def _dump_targets(gw: GlasswarpClient, sid: str, limit: int = 40) -> str:
    targets = gw.list_targets(sid)
    lines = [
        f"  uia[{i}] role={t.role!r} name={t.name!r} "
        f"bounds=({t.x},{t.y},{t.w},{t.h})"
        for i, t in enumerate(targets[:limit])
    ]
    if len(targets) > limit:
        lines.append(f"  … {len(targets) - limit} more")
    return "\n".join(lines) if lines else "  (no UIA targets)"


def _find_target(gw: GlasswarpClient, sid: str, *needles: str):
    targets = gw.list_targets(sid)
    lowered = tuple(n.lower() for n in needles)
    return next(
        (
            target
            for target in targets
            if any(n in (target.name or "").lower() for n in lowered)
        ),
        None,
    )


def _click_named(
    gw: GlasswarpClient,
    sid: str,
    *names: str,
    attempts: int = 4,
    settle: float = 0.35,
):
    """Click a named UIA control, retrying while the ribbon settles."""
    last = None
    for attempt in range(attempts):
        last = _find_target(gw, sid, *names)
        if last is not None:
            gw.click_target(sid, last)
            time.sleep(settle)
            return last
        time.sleep(0.4 + 0.2 * attempt)
    raise RuntimeError(
        f"Paint control not found via UIA: {names}\n{_dump_targets(gw, sid)}"
    )


def _focus_paint_home(gw: GlasswarpClient, sid: str) -> None:
    """Select Paint's Home tab so tool / Edit Colors buttons are exposed."""
    # Only click the Home *tab* — a broad "colors" match can hit
    # "Define Custom Colors" inside an open dialog (or open the dialog itself).
    target = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() in ("tab", "tabitem", "button")
            and (t.name or "").lower().strip() in ("home",)
        ),
        None,
    )
    if target is not None:
        gw.click_target(sid, target)
        time.sleep(0.3)


def _replace_field(
    gw: GlasswarpClient, sid: str, target, value: int
) -> None:
    gw.click_target(sid, target)
    _chord(gw, sid, "Control", "a")
    gw.type_text(sid, str(value))


def _rgb_edit_fields(gw: GlasswarpClient, sid: str):
    """Return (Red, Green, Blue) edit targets if the ChooseColor dialog is open."""
    targets = gw.list_targets(sid)
    fields = []
    for label in ("red", "green", "blue"):
        # Prefer names like "Red:" / "Red" over accidental substring hits.
        field = next(
            (
                target
                for target in targets
                if (target.role or "").lower() in ("edit", "textbox", "text")
                and (target.name or "")
                .lower()
                .strip()
                .startswith(label)
            ),
            None,
        )
        fields.append(field)

    if all(field is not None for field in fields):
        return fields

    # Legacy ChooseColor: six unnamed edits; RGB is the right-hand column.
    edits = [
        target
        for target in targets
        if (target.role or "").lower() in ("edit", "textbox", "text")
    ]
    if len(edits) >= 3:
        right_edge = max(target.x for target in edits)
        tolerance = max(20, max(target.w for target in edits))
        right_column = sorted(
            [target for target in edits if target.x >= right_edge - tolerance],
            key=lambda target: target.y,
        )
        if len(right_column) >= 3:
            return right_column[-3:]
    return None


def _color_dialog_open(gw: GlasswarpClient, sid: str) -> bool:
    if _rgb_edit_fields(gw, sid) is not None:
        return True
    # Collapsed ChooseColor (custom pane not expanded yet).
    return _find_target(gw, sid, "define custom colors", "add to custom") is not None


def _paint_save_prompt_open(gw: GlasswarpClient, sid: str) -> bool:
    """True when Paint asks Save / Don't Save / Cancel (unsaved close/new)."""
    names = {(t.name or "").lower().strip() for t in gw.list_targets(sid)}
    has_save = "save" in names
    has_dont = any(
        n in names or n.replace("'", "’") in names
        for n in ("don't save", "dont save", "do not save")
    ) or any("don" in n and "save" in n for n in names)
    has_cancel = "cancel" in names
    return has_save and has_cancel and has_dont


def _dismiss_paint_save_prompt(gw: GlasswarpClient, sid: str) -> bool:
    """Cancel the accidental Save-changes prompt so the canvas stays open.

    Never click Don't Save (would discard the mosaic) or Save (opens Save As).
    """
    if not _paint_save_prompt_open(gw, sid):
        return False
    print(
        "  → Paint asked Save/Don't Save/Cancel (accidental close) — Cancel"
    )
    cancel = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() == "button"
            and (t.name or "").lower().strip() == "cancel"
        ),
        None,
    )
    if cancel is not None:
        gw.click_target(sid, cancel)
    else:
        gw.key_press(sid, "Escape")
    time.sleep(0.6)
    return True


def _wait_color_dialog(gw: GlasswarpClient, sid: str, *, timeout_s: float = 2.5) -> bool:
    """Poll until RGB fields appear (clicks can land after the HTTP returns)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        _dismiss_paint_save_prompt(gw, sid)
        expand = _find_target(gw, sid, "define custom colors")
        if expand is not None and _rgb_edit_fields(gw, sid) is None:
            gw.click_target(sid, expand)
            time.sleep(0.35)
        if _rgb_edit_fields(gw, sid) is not None:
            return True
        time.sleep(0.2)
    return _rgb_edit_fields(gw, sid) is not None


def _click_edit_colors_button(gw: GlasswarpClient, sid: str) -> bool:
    """Click the ribbon Edit Colors control by exact name (not Fill with color)."""
    want = {"edit colors", "edit colour", "edit colours", "more colors", "more colours"}
    targets = [
        t
        for t in gw.list_targets(sid)
        if (t.role or "").lower() in ("button", "splitbutton", "menuitem")
        and (t.name or "").lower().strip() in want
    ]
    if not targets:
        return False
    # Prefer the rightmost Colors-group control (classic ribbon layout).
    targets.sort(key=lambda t: (t.x, t.y), reverse=True)
    gw.click_target(sid, targets[0])
    time.sleep(0.55)
    return True


def _open_edit_colors(gw: GlasswarpClient, sid: str) -> None:
    """Open Paint's Edit Colors dialog via UIA, with a careful KeyTip fallback."""
    _dismiss_paint_save_prompt(gw, sid)

    if _color_dialog_open(gw, sid):
        expand = _find_target(gw, sid, "define custom colors")
        if expand is not None and _rgb_edit_fields(gw, sid) is None:
            gw.click_target(sid, expand)
            time.sleep(0.4)
        if _wait_color_dialog(gw, sid, timeout_s=1.5):
            return

    _focus_paint_home(gw, sid)
    # Color 1 first so the Colors group is active, then Edit Colors (exact).
    color1 = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() == "button"
            and (t.name or "").lower().strip() == "color 1"
        ),
        None,
    )
    if color1 is not None:
        gw.click_target(sid, color1)
        time.sleep(0.25)

    clicked = _click_edit_colors_button(gw, sid)
    if not clicked:
        try:
            _click_named(
                gw,
                sid,
                "edit colors",
                "edit colour",
                "edit colours",
                "more colors",
                "more colours",
                attempts=3,
                settle=0.55,
            )
            clicked = True
        except RuntimeError as uia_err:
            print(f"  warn: Edit Colors UIA click failed: {uia_err}")

    if _wait_color_dialog(gw, sid, timeout_s=2.5):
        return

    print("  → Edit Colors KeyTips: Alt, H, E")
    _dismiss_paint_save_prompt(gw, sid)
    _focus_paint_home(gw, sid)
    gw.key_press(sid, "Alt")
    time.sleep(0.35)
    gw.type_text(sid, "h")
    time.sleep(0.5)
    _dismiss_paint_save_prompt(gw, sid)
    gw.type_text(sid, "e")
    time.sleep(0.65)
    _dismiss_paint_save_prompt(gw, sid)

    if _wait_color_dialog(gw, sid, timeout_s=2.5):
        return

    # Last try: exact button click again after KeyTips may have focused the ribbon.
    _click_edit_colors_button(gw, sid)
    if _wait_color_dialog(gw, sid, timeout_s=2.0):
        return

    colorish = [
        t
        for t in gw.list_targets(sid)
        if "color" in (t.name or "").lower() or "colour" in (t.name or "").lower()
    ]
    raise RuntimeError(
        "Could not open Paint Edit Colors (no Red/Green/Blue fields)\n"
        f"color-related UIA ({len(colorish)}):\n"
        + (
            "\n".join(
                f"  {t.role!r} {t.name!r} bounds=({t.x},{t.y},{t.w},{t.h})"
                for t in colorish[:20]
            )
            or "  (none)"
        )
        + f"\n{_dump_targets(gw, sid)}"
    )


def _set_primary_color(
    gw: GlasswarpClient, sid: str, rgb: tuple[int, int, int]
) -> None:
    """Set Paint Color 1 through its native Edit Colors dialog."""
    _dismiss_paint_save_prompt(gw, sid)
    _open_edit_colors(gw, sid)
    time.sleep(0.25)

    fields = None
    for attempt in range(4):
        fields = _rgb_edit_fields(gw, sid)
        if fields is not None:
            break
        time.sleep(0.35)
    if fields is None:
        raise RuntimeError(
            "Paint RGB fields were not exposed through UIA\n"
            f"{_dump_targets(gw, sid)}"
        )

    for field, value in zip(fields, rgb):
        _replace_field(gw, sid, field, value)

    add = _find_target(gw, sid, "add to custom")
    if add is not None:
        gw.click_target(sid, add)
        time.sleep(0.2)
    _click_named(gw, sid, "ok")


def _canvas_bounds(jpeg: bytes) -> tuple[int, int, int, int]:
    """Find the largest connected near-white region (Paint's blank canvas)."""
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    step = max(4, image.width // 960)
    width, height = image.width // step, image.height // step
    white = set()
    pixels = image.load()
    for gy in range(height):
        y = gy * step
        for gx in range(width):
            r, g, b = pixels[gx * step, y]
            if r > 242 and g > 242 and b > 242:
                white.add((gx, gy))

    best: list[tuple[int, int]] = []
    while white:
        seed = white.pop()
        component = [seed]
        stack = [seed]
        while stack:
            x, y = stack.pop()
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in white:
                    white.remove(neighbor)
                    component.append(neighbor)
                    stack.append(neighbor)
        if len(component) > len(best):
            best = component

    if not best:
        raise RuntimeError("Could not locate Paint canvas")
    xs = [point[0] for point in best]
    ys = [point[1] for point in best]
    return (
        min(xs) * step,
        min(ys) * step,
        (max(xs) + 1) * step,
        (max(ys) + 1) * step,
    )


def _draw_polyline(
    gw: GlasswarpClient,
    sid: str,
    points: list[tuple[int, int]],
    stroke: int,
) -> None:
    # Parallel passes make the geometric font bold without depending on Paint's
    # version-specific Size menu.
    offsets = range(-(stroke // 2), stroke // 2 + 1, 3)
    for offset in offsets:
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            if abs(bx - ax) >= abs(by - ay):
                shifted = (ax, ay + offset, bx, by + offset)
            else:
                shifted = (ax + offset, ay, bx + offset, by)
            gw.drag(sid, *shifted, steps=8)


def _draw_wordmark(
    gw: GlasswarpClient,
    sid: str,
    bounds: tuple[int, int, int, int],
) -> None:
    left, top, right, bottom = bounds
    margin_x = int((right - left) * 0.07)
    margin_y = int((bottom - top) * 0.22)
    available_w = right - left - 2 * margin_x
    available_h = bottom - top - 2 * margin_y
    gap_ratio = 0.28
    glyph_units = len(WORDMARK) + gap_ratio * (len(WORDMARK) - 1)
    glyph_w = int(available_w / glyph_units)
    glyph_h = min(available_h, int(glyph_w * 1.45))
    gap = int(glyph_w * gap_ratio)
    total_w = len(WORDMARK) * glyph_w + (len(WORDMARK) - 1) * gap
    origin_x = left + (right - left - total_w) // 2
    origin_y = top + (bottom - top - glyph_h) // 2
    stroke = max(8, glyph_w // 18)

    for index, letter in enumerate(WORDMARK):
        x = origin_x + index * (glyph_w + gap)
        for polyline in GLYPHS[letter]:
            points = [
                (x + round(px * glyph_w), origin_y + round(py * glyph_h))
                for px, py in polyline
            ]
            _draw_polyline(gw, sid, points, stroke)


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

    from safe_session import ensure_app_allowed, log_intent, print_safe_session_banner

    print_safe_session_banner(mode="example/paint_mark_demo")
    ensure_app_allowed(PAINT_PATH)

    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rigs = gw.list_rigs()
    rig = next((r for r in rigs if r.online and r.api_access_enabled), None)
    if not rig:
        raise SystemExit("No online rig with API access enabled")
    print(f"Rig: {rig.name} ({rig.id})")

    for existing in gw.list_sessions():
        if existing.rig_id == rig.id and existing.status == "active":
            print(f"  → ending leftover session {existing.session_id}")
            try:
                gw.end_session(existing.session_id)
            except Exception as e:
                print(f"  warn: end_session failed: {e}")
            time.sleep(0.4)

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    sid = session.session_id
    print(f"Session: {sid}")
    print(f"  Console Live View: /console → sessions → Eye on {sid}")
    time.sleep(0.8)

    try:
        log_intent(0, "launch_app", app=PAINT_PATH)
        print(f"  → launch_app {PAINT_PATH}")
        print(f"  launch_app result: {gw.launch_app(sid, PAINT_PATH)}")
        time.sleep(2.0)

        # Maximize so the canvas is large and roughly centered (Win+Up).
        gw.send_input(
            sid,
            [
                KeyDown(key="Meta"),
                KeyPress(key="ArrowUp"),
                KeyUp(key="Meta"),
            ],
        )
        time.sleep(0.8)

        shot = gw.screenshot(sid, max_width=None, quality=92)
        bounds = _canvas_bounds(shot.jpeg)
        print(
            f"  → canvas={bounds} native={shot.native_width}x{shot.native_height}"
        )

        print(f"  → background rgb={BACKGROUND_RGB}")
        _set_primary_color(gw, sid, BACKGROUND_RGB)
        _click_named(gw, sid, "fill with color", "fill with colour", "fill")
        left, top, right, bottom = bounds
        gw.click(sid, (left + right) // 2, (top + bottom) // 2)
        time.sleep(0.5)

        print(f"  → foreground rgb={CYAN_RGB}")
        _set_primary_color(gw, sid, CYAN_RGB)
        _click_named(gw, sid, "pencil")
        print(f"  → drawing bold hollow {WORDMARK} wordmark")
        _draw_wordmark(gw, sid, bounds)

        time.sleep(0.4)
        final = gw.screenshot(sid, max_width=1280, quality=90)
        with open("paint_mark_final.jpg", "wb") as f:
            f.write(final.jpeg)
        print("  → saved paint_mark_final.jpg")
        print("Result: ok (Glasswarp wordmark drawn in Paint on real Windows)")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
