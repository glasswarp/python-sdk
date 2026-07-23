"""Template — human-in-the-loop via Console Live View.

EXAMPLE / CUSTOMER CODE — not platform. Opens a metered session so a human can
watch (and kill) from the Console while your agent would otherwise run.

This is the HITL pattern from Safe agent sessions — supervise before autonomy.
"""

from __future__ import annotations

import os
import sys
import time

from glasswarp import GlasswarpClient

_HERE = os.path.dirname(os.path.abspath(__file__))
_SDK = os.path.abspath(os.path.join(_HERE, "..", ".."))
_EXAMPLES = os.path.join(_SDK, "examples")
if _SDK not in sys.path:
    sys.path.insert(0, _SDK)
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)

from safe_session import print_safe_session_banner  # noqa: E402

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
HITL_SECONDS = int(os.environ.get("HITL_SECONDS", "90"))
CONSOLE_HINT = os.environ.get(
    "GLASSWARP_CONSOLE_URL", "https://www.glasswarp.com/console/sessions"
)


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

    print_safe_session_banner(mode="template/live_view_hitl")
    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rig = next((r for r in gw.list_rigs() if r.online and r.api_access_enabled), None)
    if rig is None:
        raise SystemExit("No online rig with API access enabled")

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    sid = session.session_id
    print(f"Session: {sid}")
    print(f"Live View: {CONSOLE_HINT}")
    print(f"  → open Sessions → Eye on {sid[:12]}…")
    print(f"Holding session open for {HITL_SECONDS}s (Ctrl+C or Console kill to end).")

    try:
        deadline = time.time() + HITL_SECONDS
        while time.time() < deadline:
            # Light observe so Live View / dirty path stay warm; no agent acts.
            _ = gw.dirty_rects(sid)
            time.sleep(2.0)
            left = int(deadline - time.time())
            if left % 15 == 0:
                print(f"  … {left}s left — human can watch or kill in Console")
        print("Result: ok — HITL hold finished")
    except KeyboardInterrupt:
        print("Interrupted — ending session")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
