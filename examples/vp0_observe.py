"""VP0 observe helpers for agent loops: dirty skip + ROI screenshots.

Pattern (docs.glasswarp.com/guides/observe):
  1. Poll dirty_rects — empty ⇒ skip vision (wait / poll again)
  2. Coalesce dirty into a padded ROI crop
  3. Screenshot ROI (or full frame if ROI is huge / first step)
  4. Model returns coords relative to the JPEG it saw; add roi origin for clicks
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from glasswarp import GlasswarpClient, Screenshot


@dataclass
class ObserveResult:
    """One observe step for a vision model."""

    skipped: bool
    reason: str
    shot: Screenshot | None
    """Native desktop origin of the JPEG top-left (0,0 if full frame)."""
    roi_x: int = 0
    roi_y: int = 0
    """Native size of the region encoded into the JPEG (before max_width)."""
    roi_w: int = 0
    roi_h: int = 0
    """Capture-buffer size the dirty rects were measured against."""
    dirty_width: int = 0
    dirty_height: int = 0
    rect_count: int = 0


def coalesce_rects(
    rects: list[list[int] | tuple[int, ...]],
    *,
    pad: int,
    max_w: int,
    max_h: int,
) -> tuple[int, int, int, int] | None:
    """Merge dirty rects into one padded AABB in capture coords."""
    if not rects:
        return None
    xs0: list[int] = []
    ys0: list[int] = []
    xs1: list[int] = []
    ys1: list[int] = []
    for r in rects:
        if len(r) < 4:
            continue
        x, y, w, h = int(r[0]), int(r[1]), int(r[2]), int(r[3])
        if w <= 0 or h <= 0:
            continue
        xs0.append(x)
        ys0.append(y)
        xs1.append(x + w)
        ys1.append(y + h)
    if not xs0:
        return None
    x0 = max(0, min(xs0) - pad)
    y0 = max(0, min(ys0) - pad)
    x1 = min(max_w, max(xs1) + pad)
    y1 = min(max_h, max(ys1) + pad)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1 - x0, y1 - y0


def wait_for_dirty(
    gw: GlasswarpClient,
    session_id: str,
    *,
    timeout_s: float = 2.5,
    poll_s: float = 0.15,
) -> dict[str, Any]:
    """Poll until dirty rects appear or timeout. Returns last dirty payload."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {"rects": [], "width": 0, "height": 0}
    while time.monotonic() < deadline:
        last = gw.dirty_rects(session_id)
        rects = last.get("rects") or []
        if rects:
            return last
        time.sleep(poll_s)
    return last


def observe_for_vision(
    gw: GlasswarpClient,
    session_id: str,
    *,
    force_full: bool = False,
    pad: int = 48,
    max_roi_fraction: float = 0.55,
    max_width: int = 1280,
    quality: int = 80,
    dirty_wait_s: float = 2.0,
) -> ObserveResult:
    """VP0 observe: dirty gate + ROI (or full) JPEG for the VLM.

    ``force_full`` — use on step 1 so the model sees the whole desktop once.
    """
    if force_full:
        # Drain any pending dirty so the next step is relative to "after bootstrap".
        try:
            gw.dirty_rects(session_id)
        except Exception:
            pass
        shot = gw.screenshot(session_id, max_width=max_width, quality=quality)
        nw = shot.native_width or shot.width
        nh = shot.native_height or shot.height
        return ObserveResult(
            skipped=False,
            reason="full_frame",
            shot=shot,
            roi_x=0,
            roi_y=0,
            roi_w=nw,
            roi_h=nh,
            dirty_width=nw,
            dirty_height=nh,
            rect_count=0,
        )

    dirty = wait_for_dirty(gw, session_id, timeout_s=dirty_wait_s)
    rects = dirty.get("rects") or []
    dw = int(dirty.get("width") or 0)
    dh = int(dirty.get("height") or 0)

    if not rects:
        return ObserveResult(
            skipped=True,
            reason="no_dirty",
            shot=None,
            dirty_width=dw,
            dirty_height=dh,
            rect_count=0,
        )

    if dw <= 0 or dh <= 0:
        shot = gw.screenshot(session_id, max_width=max_width, quality=quality)
        nw = shot.native_width or shot.width
        nh = shot.native_height or shot.height
        return ObserveResult(
            skipped=False,
            reason="full_frame_unknown_size",
            shot=shot,
            roi_x=0,
            roi_y=0,
            roi_w=nw,
            roi_h=nh,
            dirty_width=nw,
            dirty_height=nh,
            rect_count=len(rects),
        )

    bbox = coalesce_rects(rects, pad=pad, max_w=dw, max_h=dh)
    if bbox is None:
        return ObserveResult(
            skipped=True,
            reason="empty_coalesce",
            shot=None,
            dirty_width=dw,
            dirty_height=dh,
            rect_count=len(rects),
        )

    rx, ry, rw, rh = bbox
    area_frac = (rw * rh) / float(dw * dh)
    if area_frac >= max_roi_fraction:
        shot = gw.screenshot(session_id, max_width=max_width, quality=quality)
        return ObserveResult(
            skipped=False,
            reason=f"full_frame_large_dirty({area_frac:.0%})",
            shot=shot,
            roi_x=0,
            roi_y=0,
            roi_w=dw,
            roi_h=dh,
            dirty_width=dw,
            dirty_height=dh,
            rect_count=len(rects),
        )

    shot = gw.screenshot(
        session_id,
        x=rx,
        y=ry,
        w=rw,
        h=rh,
        quality=quality,
    )
    return ObserveResult(
        skipped=False,
        reason=f"roi_{rw}x{rh}@{rx},{ry}",
        shot=shot,
        roi_x=rx,
        roi_y=ry,
        roi_w=rw,
        roi_h=rh,
        dirty_width=dw,
        dirty_height=dh,
        rect_count=len(rects),
    )


def map_click_to_desktop(
    x: int,
    y: int,
    *,
    roi_x: int,
    roi_y: int,
    jpeg_w: int,
    jpeg_h: int,
    roi_w_native: int | None = None,
    roi_h_native: int | None = None,
) -> tuple[int, int]:
    """Map click from JPEG-local pixels to native desktop pixels.

    If the JPEG was downscaled from the ROI, scale local coords back to the
    ROI's native size first, then add the ROI origin.
    """
    if (
        roi_w_native
        and roi_h_native
        and jpeg_w > 0
        and jpeg_h > 0
        and (jpeg_w != roi_w_native or jpeg_h != roi_h_native)
    ):
        x = int(round(x * (roi_w_native / jpeg_w)))
        y = int(round(y * (roi_h_native / jpeg_h)))
    return roi_x + x, roi_y + y
