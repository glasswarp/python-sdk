"""AI agent loop: screenshot → decide → act → repeat.

EXAMPLE / CUSTOMER CODE — not platform. Shows how a computer-use agent consumes
Glasswarp. Replace `decide_action` with your vision model.

Safe-session hygiene (docs.glasswarp.com/guides/safe-agent-sessions):
  budgets, intent logs, optional REQUIRE_CONFIRM=1 for risky acts, always end_session.
"""

from __future__ import annotations

import os
import sys
import time

from glasswarp import GlasswarpClient

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)

from safe_session import (  # noqa: E402
    SessionBudget,
    confirm_risky,
    log_intent,
    print_safe_session_banner,
)

API_KEY = os.environ.get("GLASSWARP_API_KEY", "gw_live_sk_REPLACE_WITH_YOUR_KEY")
RIG_ID = os.environ.get("GLASSWARP_RIG_ID", "your-rig-uuid")
GOAL = os.environ.get("AGENT_GOAL", "Open Notepad and type 'Hello World'")


def decide_action(screenshot_bytes: bytes, goal: str) -> dict | None:
    """Stub: send screenshot to a vision model, get back an action.

    In production this calls OpenAI, Anthropic, or your own model.
    Never put passwords or API secrets into the prompt text.
    """
    _ = (screenshot_bytes, goal)
    return None


def main() -> None:
    print_safe_session_banner(mode="example/ai_agent_loop")
    gw = GlasswarpClient(api_key=API_KEY)
    session = gw.create_session(rig_id=RIG_ID, mode="desktop")
    print(f"Session: {session.session_id}")
    print("Live View: Console → Sessions → Eye")
    budget = SessionBudget.from_env(default_steps=40)

    try:
        while budget.tick():
            step = budget.step
            screenshot = gw.screenshot(session.session_id)
            print(f"Step {step}: screenshot {screenshot.width}x{screenshot.height}")

            action = decide_action(screenshot.jpeg, GOAL)
            if action is None:
                print("No action — goal reached or model returned None.")
                break

            kind = str(action.get("type", ""))
            log_intent(step, f"model proposed {kind}", action=action)
            if not confirm_risky(
                f"{kind} {action}",
                kind=kind if kind in ("delete", "send", "purchase", "install") else None,
                tags=[kind],
            ):
                print("Risky action denied — stopping.")
                break

            if kind == "click":
                gw.click(session.session_id, x=action["x"], y=action["y"])
            elif kind == "type":
                gw.type_text(session.session_id, action["text"])
            elif kind == "key":
                gw.key_press(session.session_id, action["key"])
            elif kind in ("done", "fail"):
                break

            time.sleep(1)
    finally:
        gw.end_session(session.session_id)
        print("Session ended.")


if __name__ == "__main__":
    main()
