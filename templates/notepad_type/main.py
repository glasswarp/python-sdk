"""Template — Notepad via UIA targets + native type.

EXAMPLE / CUSTOMER CODE — not platform. Eyes/hands = Glasswarp; choosing Notepad
and the string to type = brain (this script).

Safe-session hygiene: allowlisted launch, intent logs, always end_session.
See docs.glasswarp.com/guides/safe-agent-sessions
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

from safe_session import (  # noqa: E402
    ensure_app_allowed,
    log_intent,
    print_safe_session_banner,
)

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
NOTEPAD_PATH = os.environ.get("NOTEPAD_PATH", r"C:\Windows\System32\notepad.exe")
DEMO_TEXT = os.environ.get(
    "DEMO_TEXT",
    "Hello from an agent on a real Windows PC — through the Glasswarp API.\n",
)


def _find_edit_target(targets):
    for t in targets:
        role = (t.role or "").lower()
        name = (t.name or "").lower()
        if role in ("edit", "document", "text") or "edit" in role:
            return t
        if "document" in name or name in ("text editor", "rich edit"):
            return t
    if targets:
        return max(targets, key=lambda t: (t.w or 0) * (t.h or 0))
    return None


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

    print_safe_session_banner(mode="template/notepad_type")
    ensure_app_allowed(NOTEPAD_PATH)

    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rig = next((r for r in gw.list_rigs() if r.online and r.api_access_enabled), None)
    if rig is None:
        raise SystemExit("No online rig with API access enabled")

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    sid = session.session_id
    print(f"Session: {sid}")
    print(f"Live View: Console → Sessions → Eye on {sid}")

    try:
        log_intent(0, "launch_app", app=NOTEPAD_PATH)
        gw.launch_app(sid, NOTEPAD_PATH)
        time.sleep(1.2)

        # OBSERVE
        obs = gw.observe(sid, max_width=1280, quality=85, mark=True)
        print(f"observe targets={len(obs.targets or [])}")

        # THINK — pick the edit surface from structure (not pixels).
        edit = _find_edit_target(obs.targets or gw.list_targets(sid))

        # ACT
        if edit is not None:
            log_intent(1, "click_target", role=edit.role, name=edit.name)
            print(f"click_target id={edit.id} role={edit.role!r}")
            gw.click_target(sid, edit)
            time.sleep(0.2)
        log_intent(2, "type_text", chars=len(DEMO_TEXT))
        gw.type_text(sid, DEMO_TEXT)
        time.sleep(0.3)

        # VERIFY
        shot = gw.screenshot(sid, max_width=1280, quality=90)
        with open("template_notepad_final.jpg", "wb") as f:
            f.write(shot.jpeg)
        print("Result: ok — typed into Notepad (template_notepad_final.jpg)")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
