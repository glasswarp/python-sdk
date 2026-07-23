"""Template — observe → think → act → verify.

EXAMPLE / CUSTOMER CODE — not platform. Glasswarp owns observe + act primitives;
this file is the brain (even when the "think" step is a simple rule).

  Observe  — gw.observe / list_targets
  Think    — decide next action (swap in your model)
  Act      — click_target / type_text / …
  Verify   — observe again before the next act

Safe-session hygiene: see docs.glasswarp.com/guides/safe-agent-sessions
and examples/safe_session.py (budgets, intent logs).
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from typing import Literal

from glasswarp import GlasswarpClient

_HERE = os.path.dirname(os.path.abspath(__file__))
_SDK = os.path.abspath(os.path.join(_HERE, "..", ".."))
_EXAMPLES = os.path.join(_SDK, "examples")
if _SDK not in sys.path:
    sys.path.insert(0, _SDK)
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)

from safe_session import (  # noqa: E402
    SessionBudget,
    log_intent,
    print_safe_session_banner,
)

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
# TEMPLATE_MAX_STEPS kept as alias; MAX_STEPS also works via SessionBudget.
_DEFAULT_STEPS = int(os.environ.get("TEMPLATE_MAX_STEPS", os.environ.get("MAX_STEPS", "8")))


@dataclass
class Action:
    kind: Literal["done", "click_target", "wait"]
    target_id: str | None = None
    reason: str = ""


def _think(obs) -> Action:
    """Customer brain. Replace with a model call that returns structured actions."""
    targets = list(obs.targets or [])
    # Demo policy: if we see any UIA target, click the largest once, then stop.
    if not targets:
        return Action(kind="done", reason="no targets — nothing to click")
    largest = max(targets, key=lambda t: (t.w or 0) * (t.h or 0))
    if getattr(_think, "_clicked", False):
        return Action(kind="done", reason="already acted once (verify pass)")
    _think._clicked = True  # type: ignore[attr-defined]
    return Action(
        kind="click_target",
        target_id=str(largest.id),
        reason=f"largest target role={largest.role!r} name={largest.name!r}",
    )


def _act(gw: GlasswarpClient, sid: str, action: Action, targets) -> None:
    if action.kind == "click_target" and action.target_id:
        gw.click_target(sid, action.target_id, targets=targets)
    elif action.kind == "wait":
        time.sleep(0.5)


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

    print_safe_session_banner(mode="template/observe_think_act")
    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)
    rig = next((r for r in gw.list_rigs() if r.online and r.api_access_enabled), None)
    if rig is None:
        raise SystemExit("No online rig with API access enabled")

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    sid = session.session_id
    print(f"Session: {sid}")
    print(f"Live View: Console → Sessions → Eye on {sid}")
    budget = SessionBudget.from_env(default_steps=_DEFAULT_STEPS)

    try:
        while budget.tick():
            step = budget.step
            # Cheap skip when the desktop has not changed (VP0).
            if step > 1 and not gw.dirty_rects(sid):
                print(f"[{step}] dirty empty — skip model/think")
                time.sleep(0.4)
                continue

            obs = gw.observe(sid, max_width=1280, quality=85, mark=True)
            print(
                f"[{step}] observe {obs.width}x{obs.height} "
                f"targets={len(obs.targets or [])} dirty={obs.dirty}"
            )

            action = _think(obs)
            print(f"[{step}] think → {action.kind} ({action.reason})")
            if action.kind == "done":
                break

            log_intent(step, f"act {action.kind}", reason=action.reason)
            _act(gw, sid, action, obs.targets)
            # Verify = next loop's observe (never assume the click worked).
            time.sleep(0.3)

        print("Result: ok — template finished")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
