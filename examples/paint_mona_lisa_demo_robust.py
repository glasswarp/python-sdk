"""ROBUST / armored Mona Lisa demo — long Save As dialog recovery.

Prefer the slim showcase: ``paint_mona_lisa_demo.py`` (short save recipe,
Paint left open). Use this file only when classic Paint Save As misbehaves.

EXAMPLE / CUSTOMER CODE — not platform. docs.glasswarp.com (eyes and hands; you supply the brain): Glasswarp gives
the agent *eyes and hands*; this script is the *brain* that turns a source image
into a paint-by-numbers plan and drives MS Paint to execute it.

Agent loop (default pattern for every step — placement, paint, and Save As):
  1. OBSERVE — screenshot / UIA targets (eyes)
  2. THINK — where is the control? is This PC root vs Desktop? safe to type?
  3. ACT — one native action (click Desktop pinned, set RGB, fill tile, …)
  4. VERIFY — look again; correct or stop

When GEMINI_API_KEY is set, placement + result glance use vision. Save As uses
the same loop over UIA: click Desktop (pinned) → verify left This PC root →
type filename → Save (folder already selected; no open-loop coords).

Set USE_VISION=0 to skip Gemini and use the CV white-blob canvas locator.

Why this is a Glasswarp differentiator (hard/impossible for a VNC framebuffer):
  1. EXACT COLOR via UI structure — each tile color is set through Paint's native
     Edit Colors dialog using host UIA targets (RGB fields).
  2. HIGH-VOLUME PRECISE NATIVE INPUT — thousands of native drags + bucket-fills
     land 1:1 on the real Win32 canvas.
  3. NATIVE-RES VERIFICATION — fresh GPU screenshot, not a re-encoded remote frame.

Requires:
  pip install "glasswarp[grounding]" google-genai
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
  export GEMINI_API_KEY=...   # optional but recommended for vision placement
  Host daemon with mouse_down / mouse_up (API drag).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

from glasswarp import GlasswarpClient, GlasswarpError, KeyDown, KeyPress, KeyUp, MouseClick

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

# Reuse the proven Paint helpers from the wordmark demo (UIA color dialog +
# canvas detection + ribbon targeting). Keeping them in one place avoids drift.
from paint_mark_demo import (  # noqa: E402
    _canvas_bounds,
    _chord,
    _click_named,
    _dismiss_paint_save_prompt,
    _dump_targets,
    _find_target,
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
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")
# Default: when a Gemini key is present, the *agent* chooses placement.
# Set USE_VISION=0 to force the old CV white-blob locator.
USE_VISION = os.environ.get("USE_VISION", "1" if GEMINI_API_KEY else "0") != "0"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")

PAINT_PATH = os.environ.get("PAINT_PATH", r"C:\Windows\System32\mspaint.exe")

# Source portrait (public-domain Mona Lisa ships alongside this example).
MONA_SRC = os.environ.get(
    "MONA_SRC", os.path.join(_EXAMPLES, "assets", "mona_lisa.jpg")
)

# Mosaic resolution. Default ~2× tiles vs the prior 28×42 (~1176) run → 40×60 ≈ 2400.
GRID_COLS = int(os.environ.get("MONA_COLS", "40"))
# Quantized colors = Edit-Colors dialog visits. Higher = more detail, slower.
PALETTE_SIZE = int(os.environ.get("MONA_COLORS", "18"))
# Thin tile borders (drawn once) keep each bucket-fill contained to one cell.
GRID_RGB = (40, 40, 44)
# Batch bucket-fill clicks to cut per-tile API round trips.
# Stay under input burst (60) and pause so sustained ~30/sec is not exceeded.
FILL_BATCH = int(os.environ.get("MONA_FILL_BATCH", "24"))
FILL_BATCH_PAUSE_S = float(os.environ.get("MONA_FILL_PAUSE", "0.85"))
# Drag interpolation steps for grid lines (lower = fewer events per stroke).
GRID_DRAG_STEPS = int(os.environ.get("MONA_GRID_STEPS", "2"))
# Filename only — destination is forced to the rig Desktop in the Save dialog.
RIG_SAVE_FILENAME = os.environ.get(
    "MONA_RIG_FILENAME", "The Mona Lisa via Glasswarp API.jpg"
)
# Folder the Save dialog must navigate to before confirming Save.
RIG_DESKTOP_FOLDER = os.environ.get(
    "MONA_RIG_DESKTOP", r"%USERPROFILE%\Desktop"
)


def _build_plan(
    path: str, cols: int, palette_size: int
) -> tuple[int, list[tuple[int, int, int]], list[list[int]]]:
    """Turn a source image into (rows, palette, per-cell palette index)."""
    base = Image.open(path).convert("RGB")
    rows = max(1, round(cols * base.height / base.width))

    small = base.resize((cols, rows), Image.LANCZOS)
    quant = small.quantize(colors=palette_size, method=Image.Quantize.MEDIANCUT)

    flat = quant.getpalette() or []
    cell_index = [[quant.getpixel((c, r)) for c in range(cols)] for r in range(rows)]

    palette: list[tuple[int, int, int]] = []
    for i in range(palette_size):
        palette.append((flat[i * 3], flat[i * 3 + 1], flat[i * 3 + 2]))
    return rows, palette, cell_index


def _click_exact_named(
    gw: GlasswarpClient,
    sid: str,
    name: str,
    roles: tuple[str, ...] = (
        "treeitem",
        "listitem",
        "button",
        "link",
        "tab",
        "menuitem",
        "menuitemcheckbox",
        "splitbutton",
    ),
):
    """Click a UIA target whose name equals ``name`` (case-insensitive)."""
    want = name.lower().strip()
    for target in gw.list_targets(sid):
        if (target.name or "").lower().strip() != want:
            continue
        role = (target.role or "").lower()
        if roles and role not in roles:
            continue
        gw.click_target(sid, target)
        time.sleep(0.4)
        return target
    return None


def _click_named_contains(
    gw: GlasswarpClient,
    sid: str,
    *needles: str,
    roles: tuple[str, ...] = (
        "menuitem",
        "button",
        "link",
        "listitem",
        "splitbutton",
        "treeitem",
        "tab",
    ),
):
    """Click first UIA target whose name contains any needle."""
    lowered = tuple(n.lower() for n in needles)
    for target in gw.list_targets(sid):
        name = (target.name or "").lower()
        if not any(n in name for n in lowered):
            continue
        role = (target.role or "").lower()
        if roles and role not in roles:
            continue
        gw.click_target(sid, target)
        time.sleep(0.45)
        return target
    return None


def _classify_paint_ui(gw: GlasswarpClient, sid: str) -> str:
    """Classify the foreground Paint UI so we refuse to type into the wrong window.

    Returns one of: ``save_as``, ``image_properties``, ``alert``, ``open``,
    ``print``, ``file_menu``, ``other_dialog``, ``paint``.
    """
    targets = gw.list_targets(sid)
    names = [(t.name or "").lower().strip() for t in targets]
    roles = [(t.role or "").lower() for t in targets]
    joined = " | ".join(names)

    # Blocking message boxes (wrong field / unsavable folder like This PC).
    if (
        "positive number" in joined
        or "please enter a positive" in joined
        or "cannot save" in joined
        or "can't save" in joined
        or "can not save" in joined
        or "choose another" in joined
        or "you can't save" in joined
        or "you cannot save" in joined
    ):
        return "alert"

    # Ctrl+E Image Properties — NOT Save As. Width/Height are numeric fields.
    if (
        "image properties" in joined
        or (
            any(n == "width" for n in names)
            and any(n == "height" for n in names)
            and any(n in ("pixels", "inches", "cm") for n in names)
        )
    ):
        return "image_properties"

    has_file_name = any("file name" in n or n == "filename" for n in names)
    has_save_type = "save as type" in joined
    has_save_btn = any(
        n == "save" and r == "button" for n, r in zip(names, roles)
    )
    has_open_btn = any(
        n == "open" and r == "button" for n, r in zip(names, roles)
    )
    title_save_as = any("save as" in n for n in names)
    title_open = any(n == "open" or n.startswith("open ") for n in names)
    title_print = any(n == "print" or n.startswith("print ") for n in names)

    # Common file dialog chrome. Host UIA often truncates the bottom row
    # (File name / Save) when the folder list is huge — still recognize Save As
    # from the left nav (This PC, Desktop, New folder, Organize).
    tree_names = {
        n for n, r in zip(names, roles) if r in ("treeitem", "listitem")
    }
    has_nav_desktop = "desktop" in tree_names
    has_this_pc = "this pc" in tree_names
    has_new_folder = any("new folder" in n for n in names)
    has_organize = any(n == "organize" for n in names)
    has_views = any(n == "views" for n in names)
    explorer_chrome = (has_this_pc or has_nav_desktop) and (
        has_new_folder or has_organize or has_views
    )

    # Save As must look like a file dialog — never Width/Height "properties".
    if has_file_name and (has_save_btn or has_save_type or title_save_as):
        if has_open_btn and not has_save_btn and not title_save_as:
            return "open"
        return "save_as"
    if explorer_chrome:
        # Open vs Save As look identical when Save/Open buttons are truncated.
        # Prefer Open only when an Open button is actually present.
        if has_open_btn and not has_save_btn and not title_save_as:
            return "open"
        return "save_as"
    if has_open_btn and has_file_name and not has_save_btn:
        return "open"
    if title_open and has_file_name:
        return "open"
    if title_print and (
        has_file_name or any("printer" in n or "copies" in n for n in names)
    ):
        return "print"
    if (
        any(n == "file" for n in names)
        and any("save as" in n for n in names)
        and not has_file_name
    ):
        return "file_menu"
    if has_file_name or any(r == "dialog" for r in roles):
        return "other_dialog"
    return "paint"


def _dismiss_alert_if_any(gw: GlasswarpClient, sid: str) -> bool:
    """Dismiss Paint/Explorer alerts (bad Width, or 'cannot save to This PC')."""
    if _classify_paint_ui(gw, sid) != "alert":
        return False
    print("  → dismissing alert (wrong field or unsavable location)")
    ok = _click_exact_named(gw, sid, "OK", roles=("button",))
    if ok is None:
        gw.key_press(sid, "Enter")
    time.sleep(0.5)
    return True


def _dismiss_image_properties(gw: GlasswarpClient, sid: str) -> None:
    """Close Image Properties via Cancel — never OK (would apply garbage Width)."""
    print("  → wrong window (Image Properties) — Cancel / Escape")
    cancel = _click_exact_named(gw, sid, "Cancel", roles=("button",))
    if cancel is None:
        gw.key_press(sid, "Escape")
    time.sleep(0.5)


def _dismiss_wrong_window(gw: GlasswarpClient, sid: str, *, max_rounds: int = 6) -> None:
    """Clear alerts / Image Properties / Open / File menu until Paint or Save As."""
    for _ in range(max_rounds):
        kind = _classify_paint_ui(gw, sid)
        if kind in ("save_as", "paint"):
            return
        if kind == "alert":
            _dismiss_alert_if_any(gw, sid)
            continue
        if kind == "image_properties":
            _dismiss_image_properties(gw, sid)
            continue
        print(f"  → wrong window ({kind}) — Escape")
        gw.key_press(sid, "Escape")
        time.sleep(0.45)
    gw.key_press(sid, "Escape")
    time.sleep(0.35)


def _try_f12_save_as(gw: GlasswarpClient, sid: str) -> None:
    """F12 = Save As in classic MS Paint (not Ctrl+E Image Properties)."""
    gw.key_press(sid, "F12")
    time.sleep(1.3)


def _try_ctrl_shift_s(gw: GlasswarpClient, sid: str) -> None:
    gw.send_input(
        sid,
        [
            KeyDown(key="Control"),
            KeyDown(key="Shift"),
            KeyPress(key="s"),
            KeyUp(key="Shift"),
            KeyUp(key="Control"),
        ],
    )
    time.sleep(1.2)


def _try_file_menu_save_as(gw: GlasswarpClient, sid: str) -> None:
    """File → Save as via UIA only — no Alt letter chords (those hit Image Properties)."""
    file_btn = _click_exact_named(
        gw,
        sid,
        "File",
        roles=("button", "menuitem", "splitbutton", "tab", "link"),
    )
    if file_btn is None:
        # Open File menu without typing other accelerators afterward blindly.
        gw.key_press(sid, "Alt")
        time.sleep(0.15)
        gw.type_text(sid, "f")
        time.sleep(0.7)
    else:
        time.sleep(0.5)

    if _classify_paint_ui(gw, sid) == "save_as":
        return

    # Must be Save as — never Properties / Image properties / Save / Open.
    hit = None
    for target in gw.list_targets(sid):
        name = (target.name or "").lower().strip()
        role = (target.role or "").lower()
        if role not in ("menuitem", "button", "listitem", "link", "splitbutton"):
            continue
        if "propert" in name:
            continue
        if name in ("save as", "save as.") or name.startswith("save as"):
            gw.click_target(sid, target)
            hit = target
            time.sleep(0.5)
            break
    if hit is None:
        # Last resort only while File menu is open: accelerator A = Save As.
        if _classify_paint_ui(gw, sid) == "file_menu":
            gw.type_text(sid, "a")
            time.sleep(0.3)
    time.sleep(1.1)


def _open_paint_save_as(gw: GlasswarpClient, sid: str) -> None:
    """Open Paint File → Save As and *verify* before typing any path.

    Screenshot failure mode: Image Properties opened and 'Desktop' was typed into
    Width → 'Please enter a positive number.' Detect that, dismiss, use F12.
    """
    _dismiss_wrong_window(gw, sid)
    if _classify_paint_ui(gw, sid) == "save_as":
        print("  → Save As dialog already open")
        return

    strategies = (
        ("F12 (Save As)", _try_f12_save_as),
        ("Ctrl+Shift+S", _try_ctrl_shift_s),
        ("File → Save as (UIA)", _try_file_menu_save_as),
        ("F12 retry", _try_f12_save_as),
    )
    for label, action in strategies:
        print(f"  → opening Save As via {label}")
        _dismiss_wrong_window(gw, sid)
        action(gw, sid)
        kind = _classify_paint_ui(gw, sid)
        if kind == "save_as":
            print("  → confirmed Save As dialog (UIA)")
            return
        print(f"  → after {label}: got {kind!r}, not Save As — recovering")
        _dismiss_wrong_window(gw, sid)

    raise RuntimeError(
        "Could not open Paint File → Save As (got Image Properties or other)\n"
        f"ui={_classify_paint_ui(gw, sid)}\n{_dump_targets(gw, sid, limit=60)}"
    )


def _require_save_as_dialog(gw: GlasswarpClient, sid: str) -> None:
    _dismiss_alert_if_any(gw, sid)
    kind = _classify_paint_ui(gw, sid)
    if kind == "image_properties":
        _dismiss_image_properties(gw, sid)
        kind = _classify_paint_ui(gw, sid)
    if kind != "save_as":
        raise RuntimeError(
            f"Refusing to type — expected Save As dialog, got {kind!r}\n"
            f"{_dump_targets(gw, sid, limit=60)}"
        )


def _normalize_location_name(name: str) -> str:
    return (
        (name or "")
        .lower()
        .replace("/", "\\")
        .replace(">", "\\")
        .replace("|", "\\")
        .strip()
    )


def _location_names(gw: GlasswarpClient, sid: str) -> list[str]:
    """Current-folder clues from address / breadcrumb only (not the whole tree)."""
    out: list[str] = []
    for target in gw.list_targets(sid):
        raw = target.name or ""
        name = _normalize_location_name(raw)
        role = (target.role or "").lower()
        if not name:
            continue
        # Prefer explicit address/location chrome — broad edit/splitbutton scans
        # pick up list-view cells and false-positive "This PC…" breadcrumbs.
        if (
            "address" in name
            or "location" in name
            or "breadcrumb" in name
            or role == "toolbartarget"
        ):
            out.append(name)
            continue
        # Breadcrumb segments often surface as buttons / splitbuttons whose
        # *entire* name is a path fragment (This PC, Desktop, Documents…).
        if role in ("button", "splitbutton", "edit", "textbox", "combobox"):
            if name in (
                "this pc",
                "desktop",
                "documents",
                "downloads",
                "pictures",
                "music",
                "videos",
            ) or "\\desktop" in name or name.endswith("\\desktop"):
                out.append(name)
    return out


def _location_is_this_pc_root(name: str) -> bool:
    """True only for This PC *root* — not This PC\\Desktop (which is savable)."""
    n = _normalize_location_name(name).rstrip("\\")
    if not n:
        return False
    # Exact root.
    if n in ("this pc", "address: this pc", "location: this pc"):
        return True
    # Trailing segment is This PC (and nothing after it).
    if n.endswith("\\this pc") or n.endswith(": this pc"):
        return True
    # "This PC\\Desktop" / "This PC > Desktop" are Desktop — NOT This PC root.
    if n.startswith("this pc\\") or n.startswith("this pc "):
        rest = n[len("this pc") :].lstrip("\\ ").strip()
        return rest == ""
    return False


def _location_mentions_desktop(name: str) -> bool:
    n = _normalize_location_name(name).rstrip("\\")
    if not n:
        return False
    if n in ("desktop", "desktop (pinned)") or n.endswith("\\desktop"):
        return True
    if "\\desktop\\" in n or n.endswith("\\desktop"):
        return True
    # "This PC\\Desktop" / "Quick access\\Desktop"
    parts = [p.strip() for p in n.split("\\") if p.strip()]
    return bool(parts) and parts[-1] in ("desktop", "desktop (pinned)")


def _on_this_pc(gw: GlasswarpClient, sid: str) -> bool:
    """True when the Save dialog's current folder is This PC root (not savable)."""
    locs = _location_names(gw, sid)
    if any(_location_mentions_desktop(n) for n in locs):
        return False
    return any(_location_is_this_pc_root(n) for n in locs)


def _focus_save_nav_pane(gw: GlasswarpClient, sid: str) -> None:
    """Focus the left navigation tree so PageDown/Home scroll Desktop into view."""
    nav = (
        _find_target(gw, sid, "navigation pane", "navigation")
        or _find_target(gw, sid, "tree")
        or _find_target(gw, sid, "quick access")
    )
    if nav is not None:
        gw.click_target(sid, nav)
        time.sleep(0.35)


def _click_desktop_nav_treeitem(gw: GlasswarpClient, sid: str):
    """Click Desktop in the *left nav only* — never a Desktop folder in the file list.

    Prefer Quick access ``Desktop (pinned)`` — it is the user's Desktop and sits
    above This PC. Exact ``Desktop`` under This PC is second choice.
    """
    targets = [
        t
        for t in gw.list_targets(sid)
        if (t.role or "").lower() == "treeitem"
    ]
    pinned = next(
        (
            t
            for t in targets
            if (t.name or "").lower().strip() in (
                "desktop (pinned)",
                "desktop - pinned",
            )
        ),
        None,
    )
    if pinned is not None:
        gw.click_target(sid, pinned)
        time.sleep(0.45)
        return pinned
    # Prefer the topmost exact "Desktop" (Quick access) over deeper duplicates.
    exact = [
        t
        for t in targets
        if (t.name or "").lower().strip() == "desktop"
    ]
    if not exact:
        return None
    exact.sort(key=lambda t: (t.y, t.x))
    hit = exact[0]
    gw.click_target(sid, hit)
    time.sleep(0.45)
    return hit


def _scroll_and_click_desktop(gw: GlasswarpClient, sid: str) -> bool:
    """Observe → click left-nav Desktop → verify folder (not This PC root).

    Only targets ``treeitem`` Desktop / Desktop (pinned). Arrow keys stay on the
    nav tree — never the right-hand file list.
    """
    _require_save_as_dialog(gw, sid)
    if _desktop_destination_ok(gw, sid, strict=False):
        print("  → already on Desktop — skip nav")
        return True

    print("  → left nav → Desktop (treeitem only)")

    hit = _click_desktop_nav_treeitem(gw, sid)
    if hit is not None:
        time.sleep(0.8)
        print(f"  → clicked {(hit.name or 'Desktop')!r} in left nav")
        if _desktop_destination_ok(gw, sid, strict=False):
            print("  → destination OK (left-nav Desktop)")
            return True
        # Click landed; if we are no longer on This PC root, proceed — Save As
        # will put the file in the current folder once File name + Save run.
        if not _on_this_pc(gw, sid):
            print("  → left This PC root after Desktop click — proceed")
            return True

    _focus_save_nav_pane(gw, sid)
    gw.key_press(sid, "Home")
    time.sleep(0.25)

    for i in range(20):
        _dismiss_alert_if_any(gw, sid)
        hit = _click_desktop_nav_treeitem(gw, sid)
        if hit is not None:
            time.sleep(0.8)
            if _desktop_destination_ok(gw, sid, strict=False) or not _on_this_pc(
                gw, sid
            ):
                print("  → destination OK (left-nav Desktop)")
                return True
            print("  → still on This PC root after click; keep scrolling nav")
        # Keep focus on the tree (re-click pane) so Down doesn't walk the file list.
        if i % 3 == 2:
            _focus_save_nav_pane(gw, sid)
        if i == 8:
            gw.key_press(sid, "Home")
            time.sleep(0.2)
        gw.key_press(sid, "Down")
        time.sleep(0.2)
    return False


def _focus_save_address_bar(gw: GlasswarpClient, sid: str) -> None:
    """Focus the Save As address/path field (only when Save As is confirmed)."""
    _require_save_as_dialog(gw, sid)
    # Never Alt+D — on the wrong window that contributed to typing into Width.
    address = (
        _find_target(gw, sid, "address", "location")
        or _find_target(gw, sid, "all locations")
    )
    if address is not None:
        gw.click_target(sid, address)
        time.sleep(0.3)
        _require_save_as_dialog(gw, sid)
        return
    _chord(gw, sid, "Control", "l")
    time.sleep(0.3)
    _require_save_as_dialog(gw, sid)


def _navigate_save_dialog_to_desktop(gw: GlasswarpClient, sid: str) -> None:
    """Put Save As on the Desktop folder, then stop navigating.

    Canonical agent loop for this step:
      observe (UIA) → think (This PC root vs Desktop) → act (click pinned
      Desktop) → verify (location / not This PC root). Once Desktop is selected,
      typing File name + Save writes there — no further path gymnastics.
    """
    _dismiss_alert_if_any(gw, sid)
    _require_save_as_dialog(gw, sid)
    print(f"  → navigating Save As to Desktop (nav click first) → {RIG_DESKTOP_FOLDER}")

    if _scroll_and_click_desktop(gw, sid):
        return

    # --- Fallback: address bar (never leave the dialog parked on This PC) ---
    print("  → nav click missed Desktop; trying address bar path")
    _focus_save_address_bar(gw, sid)
    file_name = _find_target(gw, sid, "file name", "filename")
    if file_name is None:
        raise RuntimeError(
            "Save As File name field missing — refusing to type a folder path\n"
            f"{_dump_targets(gw, sid, limit=40)}"
        )
    _chord(gw, sid, "Control", "a")
    gw.type_text(sid, RIG_DESKTOP_FOLDER)
    time.sleep(0.2)
    if _classify_paint_ui(gw, sid) in ("alert", "image_properties"):
        _dismiss_wrong_window(gw, sid)
        raise RuntimeError(
            "Typed folder path into Image Properties instead of Save As — aborted"
        )
    gw.key_press(sid, "Enter")
    time.sleep(1.0)
    _dismiss_alert_if_any(gw, sid)

    if _desktop_destination_ok(gw, sid, strict=False) or not _on_this_pc(gw, sid):
        print("  → destination OK (address bar → Desktop)")
        return

    print("  → address bar left us off Desktop; scrolling nav again")
    if _scroll_and_click_desktop(gw, sid):
        return
    raise RuntimeError(
        "Could not reach Desktop in Save As (stuck on This PC or similar)\n"
        f"{_dump_targets(gw, sid, limit=60)}"
    )


def _desktop_destination_ok(
    gw: GlasswarpClient, sid: str, *, strict: bool = False
) -> bool:
    """True if UIA evidence says the Save dialog folder is Desktop (not This PC root)."""
    if _on_this_pc(gw, sid):
        return False

    locs = _location_names(gw, sid)
    if any(_location_mentions_desktop(n) for n in locs):
        return True

    targets = gw.list_targets(sid)
    for target in targets:
        name = _normalize_location_name(target.name or "")
        role = (target.role or "").lower()
        if "desktop" not in name:
            continue
        pathish = (
            "\\desktop" in name
            or name.rstrip("\\").endswith("desktop")
            or name.strip() in ("desktop", "desktop\\", "desktop (pinned)")
        )
        if pathish and role in (
            "edit",
            "textbox",
            "text",
            "toolbartarget",
            "button",
            "splitbutton",
            "combobox",
        ):
            return True

    if strict:
        return False

    # Soft OK after a Desktop nav click: not on This PC root. Do NOT treat
    # "Desktop treeitem exists in the nav" as proof — that is always true.
    return False


def _set_save_as_jpeg_type(gw: GlasswarpClient, sid: str) -> None:
    """Select JPEG via Alt+T — never click the list-view Type column header."""
    _require_save_as_dialog(gw, sid)
    type_box = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() in ("combobox", "button", "splitbutton")
            and "save as type" in (t.name or "").lower()
        ),
        None,
    )
    if type_box is not None:
        gw.click_target(sid, type_box)
        time.sleep(0.25)
        gw.type_text(sid, "JPEG")
        time.sleep(0.15)
        gw.key_press(sid, "Enter")
        time.sleep(0.3)
        return
    # Prefer accelerator: UIA "Type" matches the folder list column and opens docs.
    print("  → Alt+T → JPEG (avoid list Type column)")
    gw.key_press(sid, "Alt")
    time.sleep(0.15)
    gw.type_text(sid, "t")
    time.sleep(0.3)
    gw.type_text(sid, "JPEG")
    time.sleep(0.15)
    gw.key_press(sid, "Enter")
    time.sleep(0.3)


def _set_save_filename(gw: GlasswarpClient, sid: str, filename: str) -> None:
    """Alt+N → type filename. Never click list Name cells or Desktop files."""
    _require_save_as_dialog(gw, sid)
    # Exact File name field only — substring "name" hits every list row's Name edit.
    name_edit = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() in ("edit", "textbox", "combobox")
            and (t.name or "").lower().strip()
            in ("file name", "file name:", "filename")
        ),
        None,
    )
    if name_edit is not None:
        gw.click_target(sid, name_edit)
        time.sleep(0.15)
    else:
        print("  → Alt+N (File name) — do not touch Desktop file list")
        gw.key_press(sid, "Alt")
        time.sleep(0.15)
        gw.type_text(sid, "n")
        time.sleep(0.3)
    _chord(gw, sid, "Control", "a")
    gw.type_text(sid, filename)
    time.sleep(0.25)
    if _classify_paint_ui(gw, sid) not in ("save_as", "alert"):
        raise RuntimeError(
            f"Lost Save As while typing filename — ui={_classify_paint_ui(gw, sid)!r}\n"
            f"{_dump_targets(gw, sid, limit=40)}"
        )


def _click_save_button(gw: GlasswarpClient, sid: str) -> None:
    save_btn = next(
        (
            t
            for t in gw.list_targets(sid)
            if (t.role or "").lower() == "button"
            and (t.name or "").lower().strip() == "save"
        ),
        None,
    )
    if save_btn is not None:
        gw.click_target(sid, save_btn)
    else:
        gw.key_press(sid, "Alt")
        time.sleep(0.12)
        gw.type_text(sid, "s")
    time.sleep(1.0)


def _confirm_save(gw: GlasswarpClient, sid: str, filename: str) -> None:
    """Click Save; if Windows says 'can't save here', pick Desktop and retry."""
    for attempt in range(3):
        _require_save_as_dialog(gw, sid)
        # Only re-navigate when stuck on This PC — soft "Desktop treeitem exists"
        # is not a reason to start clicking around the file list again.
        if _on_this_pc(gw, sid):
            print("  → on This PC before Save — left-nav Desktop, then rename")
            if not _scroll_and_click_desktop(gw, sid):
                _navigate_save_dialog_to_desktop(gw, sid)
            _set_save_filename(gw, sid, filename)

        _click_save_button(gw, sid)

        # Overwrite Yes, or dismiss "cannot save to this location".
        if _classify_paint_ui(gw, sid) == "alert":
            joined = " ".join(
                (t.name or "").lower() for t in gw.list_targets(sid)
            )
            if (
                "cannot save" in joined
                or "can't save" in joined
                or "choose another" in joined
            ):
                print(
                    "  → Windows: cannot save to this location — "
                    "dismiss, click Desktop, retry"
                )
                _dismiss_alert_if_any(gw, sid)
                time.sleep(0.4)
                if not _scroll_and_click_desktop(gw, sid):
                    _navigate_save_dialog_to_desktop(gw, sid)
                _set_save_as_jpeg_type(gw, sid)
                _set_save_filename(gw, sid, filename)
                continue
            # Overwrite / other OK prompts.
            _dismiss_alert_if_any(gw, sid)
            time.sleep(0.4)
            return

        yes = next(
            (
                t
                for t in gw.list_targets(sid)
                if (t.role or "").lower() == "button"
                and (t.name or "").lower().strip() in ("yes", "ok")
            ),
            None,
        )
        if yes is not None:
            gw.click_target(sid, yes)
            time.sleep(0.5)
        return

    raise RuntimeError(
        "Save kept failing (This PC / unsavable location) after Desktop retries\n"
        f"{_dump_targets(gw, sid, limit=60)}"
    )


def _save_jpeg_on_rig_desktop(
    gw: GlasswarpClient, sid: str, filename: str = RIG_SAVE_FILENAME
) -> str:
    """Paint File → Save As JPEG onto the Windows *rig* Desktop.

    Prefer left-nav Desktop click over typed paths (This PC is not savable).
    """
    dest = f"{RIG_DESKTOP_FOLDER}\\{filename}"
    log_intent("save", "File → Save As JPEG on rig Desktop", dest=dest)
    print(f"  → File → Save As JPEG on rig Desktop → {dest}")

    _open_paint_save_as(gw, sid)
    _require_save_as_dialog(gw, sid)
    _navigate_save_dialog_to_desktop(gw, sid)

    # After nav: only refuse This PC *root*. Breadcrumb often says
    # "This PC\\Desktop" — that is Desktop and is savable. Once the folder is
    # selected, File name + Save writes there; no more list/nav clicks.
    if _on_this_pc(gw, sid):
        raise RuntimeError(
            "Refusing to Save — still on This PC root (unsavable)\n"
            f"{_dump_targets(gw, sid, limit=60)}"
        )
    if _desktop_destination_ok(gw, sid, strict=False):
        print("  → verified Desktop folder — File name, JPEG type, Save")
    else:
        print(
            "  → left This PC root — File name, JPEG type, Save "
            "(no more list/nav clicks)"
        )

    # Stop navigating. Typing while focus is on the file list selects other docs.
    _set_save_filename(gw, sid, filename)
    _set_save_as_jpeg_type(gw, sid)
    # Re-focus File name after type dropdown (dropdown can steal focus).
    _set_save_filename(gw, sid, filename)

    kind = _classify_paint_ui(gw, sid)
    if kind not in ("save_as", "alert"):
        print(f"  → lost Save As dialog ({kind!r}); reopening")
        _dismiss_wrong_window(gw, sid)
        _open_paint_save_as(gw, sid)
        _navigate_save_dialog_to_desktop(gw, sid)
        _set_save_filename(gw, sid, filename)
        _set_save_as_jpeg_type(gw, sid)
        _set_save_filename(gw, sid, filename)
    elif _on_this_pc(gw, sid):
        print("  → still on This PC; left-nav Desktop once more")
        _scroll_and_click_desktop(gw, sid)
        _set_save_filename(gw, sid, filename)

    _require_save_as_dialog(gw, sid)
    _confirm_save(gw, sid, filename)
    print(f"  → saved on rig Desktop: {dest}")
    return dest


def _parse_json_object(text: str) -> dict | None:
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _gemini_json(jpeg: bytes, prompt: str) -> dict | None:
    """One-shot Gemini vision → JSON object. Returns None if unavailable."""
    if not GEMINI_API_KEY:
        return None
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("  warn: google-genai not installed — pip install google-genai")
        return None

    client = genai.Client(api_key=GEMINI_API_KEY)
    models = [
        GEMINI_MODEL,
        "gemini-flash-latest",
        "gemini-2.5-flash",
        "gemini-pro-latest",
    ]
    seen: set[str] = set()
    for model in models:
        if not model or model in seen:
            continue
        seen.add(model)
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
                            types.Part.from_text(text=prompt),
                        ],
                    )
                ],
            )
            text = (response.text or "").strip()
            print(f"  Gemini ({model}): {text[:280]}{'…' if len(text) > 280 else ''}")
            return _parse_json_object(text)
        except Exception as exc:
            print(f"  Gemini ({model}) failed: {exc}")
            continue
    return None


def _vision_place_artwork(
    jpeg: bytes,
    width: int,
    height: int,
) -> tuple[tuple[int, int, int, int], str, str] | None:
    """Agent decides where the mosaic should live inside the Paint canvas.

    Returns ``((left, top, right, bottom), see, why)`` in *JPEG* pixel space,
    or None if vision is unavailable / invalid.
    """
    prompt = f"""You are a computer-use agent. This JPEG is a Windows desktop with
Microsoft Paint maximized. Image size: {width}x{height} pixels (origin top-left).

Goal: place a portrait mosaic (Mona Lisa) on the WHITE drawing canvas.

Think briefly, then reply with ONLY one JSON object:
{{
  "left": <int>,
  "top": <int>,
  "right": <int>,
  "bottom": <int>,
  "see": "<what you see: ribbon, canvas, taskbar…>",
  "why": "<why this rect is the best place for the portrait>"
}}

Rules:
- left/top/right/bottom are pixel coords in THIS image.
- The rect must sit entirely on the white canvas (not the ribbon, not the
  dark window chrome, not the Windows taskbar).
- Prefer a centered letterbox: leave a small margin inside the canvas;
  portrait aspect is taller than wide (~2:3).
- right > left and bottom > top; rect should use most of the usable canvas
  without touching UI chrome.
- Do not invent coords outside 0..{width - 1}, 0..{height - 1}.
"""
    data = _gemini_json(jpeg, prompt)
    if not data:
        return None
    try:
        left = int(data["left"])
        top = int(data["top"])
        right = int(data["right"])
        bottom = int(data["bottom"])
    except (KeyError, TypeError, ValueError):
        return None
    # Clamp + sanity.
    left = max(0, min(left, width - 2))
    top = max(0, min(top, height - 2))
    right = max(left + 8, min(right, width))
    bottom = max(top + 8, min(bottom, height))
    if (right - left) < width * 0.15 or (bottom - top) < height * 0.15:
        print("  vision place: rect too small — ignoring")
        return None
    see = str(data.get("see", ""))
    why = str(data.get("why", ""))
    return (left, top, right, bottom), see, why


def _vision_verify(jpeg: bytes) -> dict | None:
    """Agent glances at the finished canvas — verify step."""
    prompt = """You are reviewing an agent's Paint reproduction of the Mona Lisa
as a color mosaic on a Windows desktop.

Reply with ONLY one JSON object:
{
  "ok": true|false,
  "see": "<what you see on the canvas>",
  "notes": "<centered? recognizable? clipped by UI? wrong corner?>"
}
"""
    return _gemini_json(jpeg, prompt)


def _resolve_canvas_bounds(shot) -> tuple[int, int, int, int]:
    """Prefer agent placement; fall back to CV white-blob locator."""
    if USE_VISION:
        print("  → agent looking at screen to place the artwork…")
        placed = _vision_place_artwork(shot.jpeg, shot.width, shot.height)
        if placed:
            jpeg_bounds, see, why = placed
            print(f"  → agent see: {see}")
            print(f"  → agent why: {why}")
            native = _bounds_to_native(jpeg_bounds, shot)
            print(f"  → agent place jpeg={jpeg_bounds} native={native}")
            return native
        print("  warn: vision placement failed — falling back to CV canvas detect")

    bounds = _bounds_to_native(_canvas_bounds(shot.jpeg), shot)
    print(f"  → CV canvas={bounds}")
    return bounds


def _screenshot_with_retry(
    gw: GlasswarpClient,
    sid: str,
    *,
    max_width: int | None = 1920,
    quality: int = 90,
    attempts: int = 6,
    delay_s: float = 1.0,
):
    """Wait out capture warm-up / transient host gaps.

    Persistent 504s mean the **host daemon** has no frames (old binary without
    GDI self-heal, or display off). Rebuild/restart the Windows agent once —
    you should not need to cancel+restart every run after that.
    """
    last: Exception | None = None
    for i in range(1, attempts + 1):
        try:
            return gw.screenshot(sid, max_width=max_width, quality=quality)
        except GlasswarpError as exc:
            last = exc
            if exc.status != 504:
                raise
            print(f"  screenshot 504 (attempt {i}/{attempts}) — waiting {delay_s:.0f}s")
            time.sleep(delay_s)
    assert last is not None
    raise SystemExit(
        f"{last}\n\n"
        "Host screenshot path is empty. On the Windows rig:\n"
        "  1. Wake the monitor / unlock the session\n"
        "  2. Rebuild & restart desktop-daemon (GDI screenshot self-heal)\n"
        "     cd desktop-daemon && cargo build --release\n"
        "  3. OBS: use Capture Method 'Windows 10 (New)', not DXGI\n"
        "You should not need to cancel+restart the daemon every run after (2)."
    ) from last


def _bounds_to_native(
    bounds: tuple[int, int, int, int],
    shot,
) -> tuple[int, int, int, int]:
    """Map JPEG-space canvas bounds into native click coordinates."""
    if (
        shot.width <= 0
        or shot.height <= 0
        or shot.native_width <= 0
        or shot.native_height <= 0
        or (shot.width == shot.native_width and shot.height == shot.native_height)
    ):
        return bounds
    sx = shot.native_width / shot.width
    sy = shot.native_height / shot.height
    left, top, right, bottom = bounds
    return (
        int(round(left * sx)),
        int(round(top * sy)),
        int(round(right * sx)),
        int(round(bottom * sy)),
    )


def _grid_geometry(
    bounds: tuple[int, int, int, int], cols: int, rows: int
) -> tuple[int, int, float, float]:
    """Letterbox the mosaic into the canvas so tiles stay square (no stretch).

    Stretching happened because we previously filled the whole landscape
    canvas with a portrait grid — cells became much wider than tall.
    """
    left, top, right, bottom = bounds
    inset_x = int((right - left) * 0.04)
    inset_y = int((bottom - top) * 0.04)
    left, top = left + inset_x, top + inset_y
    right, bottom = right - inset_x, bottom - inset_y
    avail_w = right - left
    avail_h = bottom - top

    # Square cells ⇒ mosaic aspect equals cols:rows.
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
    origin: tuple[int, int, float, float],
    cols: int,
    rows: int,
) -> None:
    left, top, cell_w, cell_h = origin
    right = int(left + cols * cell_w)
    bottom = int(top + rows * cell_h)
    steps = GRID_DRAG_STEPS
    for c in range(cols + 1):
        x = int(left + c * cell_w)
        gw.drag(sid, x, int(top), x, bottom, steps=steps)
    for r in range(rows + 1):
        y = int(top + r * cell_h)
        gw.drag(sid, int(left), y, right, y, steps=steps)


def _fill_mosaic(
    gw: GlasswarpClient,
    sid: str,
    origin: tuple[int, int, float, float],
    cols: int,
    palette: list[tuple[int, int, int]],
    cell_index: list[list[int]],
) -> None:
    left, top, cell_w, cell_h = origin

    # Group tiles by palette index; paint each color in one pass to minimize
    # trips through the Edit Colors dialog.
    by_color: dict[int, list[tuple[int, int]]] = {}
    for r, row in enumerate(cell_index):
        for c, idx in enumerate(row):
            by_color.setdefault(idx, []).append((c, r))

    # Most-used colors first (backgrounds/skin), so leaks favor the dominant hue.
    order = sorted(by_color, key=lambda i: len(by_color[i]), reverse=True)

    _click_named(gw, sid, "fill with color", "fill with colour", "fill")
    for n, idx in enumerate(order, start=1):
        rgb = palette[idx]
        cells = by_color[idx]
        print(f"  → color {n}/{len(order)} rgb={rgb} tiles={len(cells)}")
        # Accidental Alt KeyTips can pop Save/Don't Save mid-fill — Cancel & continue.
        _dismiss_paint_save_prompt(gw, sid)
        _set_primary_color(gw, sid, rgb)
        _dismiss_paint_save_prompt(gw, sid)
        # Re-select the bucket in case the dialog stole tool focus.
        _click_named(gw, sid, "fill with color", "fill with colour", "fill")
        # Batch clicks — one RTT per FILL_BATCH tiles instead of per tile.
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


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")
    if not os.path.exists(MONA_SRC):
        raise SystemExit(
            f"Source image not found: {MONA_SRC}\n"
            "Set MONA_SRC=/path/to/portrait.jpg (any public-domain portrait)."
        )

    print_safe_session_banner(mode="example/paint_mona_lisa_demo_robust")
    ensure_app_allowed(PAINT_PATH)
    if not confirm_risky(
        f"Save As JPEG to Desktop as {RIG_SAVE_FILENAME}",
        kind="save_as",
    ):
        raise SystemExit("Save As denied (REQUIRE_CONFIRM=1)")

    rows, palette, cell_index = _build_plan(MONA_SRC, GRID_COLS, PALETTE_SIZE)
    tiles = GRID_COLS * rows
    print(
        f"Plan: {GRID_COLS}x{rows} = {tiles} tiles, "
        f"{len(set(i for row in cell_index for i in row))} colors from {MONA_SRC}"
    )
    print(f"Rig Desktop save: {RIG_DESKTOP_FOLDER}\\{RIG_SAVE_FILENAME}")
    if USE_VISION:
        print(f"Brain: Gemini placement+verify ({GEMINI_MODEL})")
    else:
        print("Brain: CV canvas locate (USE_VISION=0 or no GEMINI_API_KEY)")

    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rig = next(
        (r for r in gw.list_rigs() if r.online and r.api_access_enabled), None
    )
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
    # Capture loop needs at least one DXGI frame before screenshot works.
    time.sleep(1.0)

    try:
        print(f"  → launch_app {PAINT_PATH}")
        print(f"  launch_app result: {gw.launch_app(sid, PAINT_PATH)}")
        time.sleep(2.0)

        gw.send_input(
            sid,
            [KeyDown(key="Meta"), KeyPress(key="ArrowUp"), KeyUp(key="Meta")],
        )
        time.sleep(0.7)

        # 1920 long-edge: avoids 4K JPEG WS 504s; coords scaled to native below.
        shot = _screenshot_with_retry(gw, sid, max_width=1920, quality=90)
        print(
            f"  → frame jpeg={shot.width}x{shot.height} "
            f"native={shot.native_width}x{shot.native_height}"
        )
        bounds = _resolve_canvas_bounds(shot)

        origin = _grid_geometry(bounds, GRID_COLS, rows)
        left, top, cell_w, cell_h = origin
        # Focus the canvas so the ribbon exposes tool / color UIA targets.
        gw.click(
            sid,
            int(left + cell_w * GRID_COLS / 2),
            int(top + cell_h * rows / 2),
        )
        time.sleep(0.3)

        print(f"  → drawing {GRID_COLS}x{rows} tile grid")
        _set_primary_color(gw, sid, GRID_RGB)
        _click_named(gw, sid, "pencil")
        _draw_grid(gw, sid, origin, GRID_COLS, rows)

        print("  → painting tiles by color")
        _fill_mosaic(gw, sid, origin, GRID_COLS, palette, cell_index)

        time.sleep(0.4)
        # Navigate Save As → Desktop → rationalize → JPEG filename → Save.
        saved = _save_jpeg_on_rig_desktop(gw, sid, RIG_SAVE_FILENAME)

        # Optional verify frame for Live View / local debugging (not the deliverable).
        final = _screenshot_with_retry(gw, sid, max_width=1280, quality=90)
        with open("paint_mona_lisa_verify.jpg", "wb") as f:
            f.write(final.jpeg)
        print("  → wrote local verify frame paint_mona_lisa_verify.jpg")

        if USE_VISION:
            print("  → agent verifying the result…")
            verdict = _vision_verify(final.jpeg)
            if verdict:
                print(f"  → agent ok={bool(verdict.get('ok'))} see={verdict.get('see', '')}")
                print(f"  → agent notes={verdict.get('notes', '')}")
            else:
                print("  warn: vision verify skipped")

        print(f"Result: ok — Mona Lisa JPEG saved on the rig Desktop ({saved})")
    finally:
        gw.end_session(sid, keep_apps=True)
        print("Session ended.")


if __name__ == "__main__":
    main()
