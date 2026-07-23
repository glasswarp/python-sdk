"""Quickstart: connect to a rig, take a screenshot, click, and disconnect.

EXAMPLE / CUSTOMER CODE. Prefer a dedicated API-enabled rig — not your daily
driver. See docs.glasswarp.com/guides/safe-agent-sessions
"""

from __future__ import annotations

import os
import sys

from glasswarp import GlasswarpClient

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)

from safe_session import log_intent, print_safe_session_banner  # noqa: E402

print_safe_session_banner(mode="example/quickstart")

gw = GlasswarpClient(api_key=os.environ.get("GLASSWARP_API_KEY", "gw_live_sk_REPLACE_WITH_YOUR_KEY"))

# 1. List your rigs
rigs = gw.list_rigs()
print(f"Found {len(rigs)} rig(s)")

rig = next((r for r in rigs if r.online and r.api_access_enabled), None)
if not rig:
    print("No online, API-enabled rig found.")
    raise SystemExit(1)

print(f"Using rig: {rig.name} ({rig.id})")

# 2. Start a desktop session
session = gw.create_session(rig_id=rig.id, mode="desktop")
print(f"Session started: {session.session_id}")
print("Live View: Console → Sessions → Eye")

try:
    # 3. Take a screenshot
    screenshot = gw.screenshot(session.session_id)
    with open("screen.jpg", "wb") as f:
        f.write(screenshot.jpeg)
    print(f"Screenshot saved: {screenshot.width}x{screenshot.height}")

    # 4–5. Demo click + type (log intent — brain hygiene)
    log_intent(1, "click", x=500, y=400)
    gw.click(session.session_id, x=500, y=400)

    log_intent(2, "type_text", text="Hello from the Glasswarp SDK!")
    gw.type_text(session.session_id, "Hello from the Glasswarp SDK!")
finally:
    # 6. Always end — triggers safety_restore on the host
    gw.end_session(session.session_id)
    print("Session ended.")
