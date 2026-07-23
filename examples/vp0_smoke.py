#!/usr/bin/env python3
"""VP0 smoke: dirty rects + ROI screenshot vs full frame.

Usage:
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
  export GLASSWARP_BASE_URL=https://signal.glasswarp.com
  export GLASSWARP_RIG_ID=<rig uuid>   # optional; uses first online rig
  python examples/vp0_smoke.py
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from glasswarp import GlasswarpClient


def main() -> None:
    base = os.environ.get(
        "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
    )
    key = os.environ.get("GLASSWARP_API_KEY")
    if not key:
        print("Set GLASSWARP_API_KEY", file=sys.stderr)
        sys.exit(1)

    gw = GlasswarpClient(api_key=key, base_url=base)
    rig_id = os.environ.get("GLASSWARP_RIG_ID")
    if not rig_id:
        rigs = gw.list_rigs()
        online = [r for r in rigs if getattr(r, "online", None) or getattr(r, "status", None) == "online"]
        pick = online[0] if online else (rigs[0] if rigs else None)
        if not pick:
            print("No rigs found", file=sys.stderr)
            sys.exit(1)
        rig_id = pick.id
        print(f"Using rig {rig_id} ({getattr(pick, 'name', '')})")

    session = gw.create_session(rig_id=rig_id)
    sid = session.session_id
    out_dir = os.path.join(os.path.dirname(__file__), "vp0_out")
    os.makedirs(out_dir, exist_ok=True)
    print(f"session {sid}")
    print(f"writing JPEGs to {out_dir}")
    try:
        time.sleep(0.4)  # let capture loop warm

        full = gw.screenshot(sid, max_width=1280, quality=80)
        full_path = os.path.join(out_dir, "full.jpg")
        with open(full_path, "wb") as f:
            f.write(full.jpeg)
        print(
            f"full: {full.width}x{full.height} jpeg={len(full.jpeg)} "
            f"native={full.native_width}x{full.native_height} → {full_path}"
        )

        dirty = gw.dirty_rects(sid)
        print(
            f"dirty #1: {dirty.get('width')}x{dirty.get('height')} "
            f"rects={len(dirty.get('rects') or [])} sample={(dirty.get('rects') or [])[:3]}"
        )

        # Force some change: move mouse; then poll dirty again
        gw.move_mouse(sid, 100, 100)
        time.sleep(0.3)
        dirty2 = gw.dirty_rects(sid)
        print(
            f"dirty #2 after move: rects={len(dirty2.get('rects') or [])} "
            f"sample={(dirty2.get('rects') or [])[:5]}"
        )

        # ROI: top-left 400x300 of native desktop
        roi = gw.screenshot(sid, x=0, y=0, w=400, h=300, quality=85)
        roi_path = os.path.join(out_dir, "roi_400x300.jpg")
        with open(roi_path, "wb") as f:
            f.write(roi.jpeg)
        print(
            f"roi 400x300: jpeg={len(roi.jpeg)} out={roi.width}x{roi.height} "
            f"(expect ~400x300; smaller than full {len(full.jpeg)} bytes) → {roi_path}"
        )

        ok = len(roi.jpeg) < len(full.jpeg) and roi.width <= 400 and roi.height <= 300
        print("PASS" if ok else "CHECK MANUALLY — ROI should be smaller than full")
        print(f"open: open {out_dir}")
    finally:
        gw.end_session(sid)
        print("session ended")


if __name__ == "__main__":
    main()
