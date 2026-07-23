"""Notepad on a real Windows PC — through Glasswarp (UIA + native input).

EXAMPLE / CUSTOMER CODE — not platform. docs.glasswarp.com (eyes and hands; you supply the brain): Glasswarp gives
the agent eyes and hands; you supply the brain. This demo shows the platform
loop on a *native* Win32 app (not a browser page):

  launch_app(notepad) → observe/list_targets (UIA) → type → screenshot → done

Competitive frame vs VNC: structure (targets) + native-res pixels + native
input on real Windows — not a soft framebuffer guessing clicks.

Requires:
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
"""

from __future__ import annotations

import os
import sys
import time

from glasswarp import GlasswarpClient

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
_SDK = os.path.join(_EXAMPLES, "..")
for p in (_EXAMPLES, _SDK):
    if p not in sys.path:
        sys.path.insert(0, p)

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
    """Prefer a document/edit control from host UIA targets."""
    for t in targets:
        role = (t.role or "").lower()
        name = (t.name or "").lower()
        if role in ("edit", "document", "text") or "edit" in role:
            return t
        if "document" in name or name in ("text editor", "rich edit"):
            return t
    # Fall back to largest target (often the edit surface)
    if targets:
        return max(targets, key=lambda t: (t.w or 0) * (t.h or 0))
    return None


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

    from safe_session import ensure_app_allowed, log_intent, print_safe_session_banner

    print_safe_session_banner(mode="example/notepad_uia_demo")
    ensure_app_allowed(NOTEPAD_PATH)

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
        log_intent(0, "launch_app", app=NOTEPAD_PATH)
        print(f"  → launch_app {NOTEPAD_PATH}")
        launched = gw.launch_app(sid, NOTEPAD_PATH)
        print(f"  launch_app result: {launched}")
        time.sleep(1.5)

        obs = gw.observe(sid, max_width=1280, quality=85, mark=True)
        with open("notepad_observe.jpg", "wb") as f:
            f.write(obs.jpeg)
        print(
            f"  → observe jpeg {obs.width}x{obs.height} "
            f"targets={len(obs.targets)} dirty={obs.dirty}"
        )

        targets = obs.targets or gw.list_targets(sid)
        edit = _find_edit_target(targets)
        if edit is not None:
            print(
                f"  → UIA edit target id={edit.id} role={edit.role!r} "
                f"name={edit.name!r} center={edit.center}"
            )
            gw.click_target(sid, edit, button="left")
            time.sleep(0.2)
        else:
            print("  → no UIA edit target — typing into focused window")

        gw.type_text(sid, DEMO_TEXT)
        time.sleep(0.4)

        shot = gw.screenshot(sid, max_width=1280, quality=90)
        with open("notepad_final.jpg", "wb") as f:
            f.write(shot.jpeg)
        print("  → typed into Notepad; saved notepad_final.jpg")
        print("Result: ok (native Win32 app via observe/targets/input)")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
