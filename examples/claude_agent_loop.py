"""Claude vision agent loop on Glasswarp.

VP0 observe (dirty skip + ROI) → Claude decides → act → repeat.

Requires:
  pip install anthropic
  export ANTHROPIC_API_KEY=sk-ant-...
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
  Optional: export VP0=0 to disable dirty/ROI (always full frame)
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time

import anthropic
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
from vp0_observe import map_click_to_desktop, observe_for_vision  # noqa: E402

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# Change this to whatever you want Claude to do on the rig
GOAL = "Open Notepad and type Hello from Glasswarp"

MODEL = "claude-sonnet-4-20250514"
STEP_PAUSE_S = 0.8
VP0_ENABLED = os.environ.get("VP0", "1") != "0"
IDLE_WAIT_S = float(os.environ.get("VP0_IDLE_WAIT_S", "0.35"))

SYSTEM = """You are a computer-use agent controlling a Windows desktop via screenshots.

You receive a JPEG of the screen (full desktop or a cropped region that changed).
Click coordinates are pixels in THIS JPEG: origin top-left (0,0) of the image.

Reply with ONLY a single JSON object (no markdown, no prose):
  {"type":"click","x":123,"y":456}
  {"type":"type","text":"hello"}
  {"type":"key","key":"Enter"}
  {"type":"wait","ms":1000}
  {"type":"done","reason":"goal completed"}
  {"type":"fail","reason":"why you cannot continue"}

Rules:
- One action per turn.
- Click x/y are relative to the JPEG you see (image width x height in the prompt).
- Prefer clicking Start / search / icons you can actually see.
- After typing, press Enter only if needed.
- When the goal is clearly done, return type=done.
- Never ask for or type passwords, secrets, or payment details.
- Do not delete files, send email, install software, or change security settings
  unless the goal explicitly requires it (human should confirm those).
"""


def parse_action(text: str) -> dict | None:
    text = text.strip()
    # Tolerate accidental ```json fences
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def decide_action(
    client: anthropic.Anthropic,
    screenshot_jpeg: bytes,
    width: int,
    height: int,
    goal: str,
    history: list[str],
    *,
    observe_note: str = "",
) -> dict | None:
    b64 = base64.b64encode(screenshot_jpeg).decode("ascii")
    history_block = "\n".join(history[-8:]) if history else "(none)"
    crop_line = f"Observe mode: {observe_note}\n" if observe_note else ""

    message = client.messages.create(
        model=MODEL,
        max_tokens=300,
        system=SYSTEM,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            f"Goal: {goal}\n"
                            f"Image size (use these click coords): {width}x{height}\n"
                            f"{crop_line}"
                            f"Recent actions:\n{history_block}\n"
                            "Return the next JSON action."
                        ),
                    },
                ],
            }
        ],
    )

    text = "".join(
        block.text for block in message.content if getattr(block, "type", None) == "text"
    )
    print(f"  Claude: {text}")
    return parse_action(text)


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")
    if not ANTHROPIC_API_KEY:
        raise SystemExit("Set ANTHROPIC_API_KEY")

    print_safe_session_banner(mode="example/claude_agent_loop")
    claude = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)

    rigs = gw.list_rigs()
    rig = next((r for r in rigs if r.online and r.api_access_enabled), None)
    if not rig:
        raise SystemExit("No online rig with API access enabled")

    print(f"Rig: {rig.name} ({rig.id})")
    print(f"VP0 dirty+ROI: {'on' if VP0_ENABLED else 'off'}")
    print(f"Goal: {GOAL}")

    session = gw.create_session(rig_id=rig.id, mode="desktop")
    print(f"Session: {session.session_id}")
    print("Live View: Console → Sessions → Eye")
    time.sleep(1.0)  # let last-frame buffer warm up

    history: list[str] = []
    budget = SessionBudget.from_env(default_steps=20)
    try:
        while budget.tick():
            step = budget.step
            obs = observe_for_vision(
                gw,
                session.session_id,
                force_full=(step == 1) or not VP0_ENABLED,
                dirty_wait_s=2.0 if VP0_ENABLED else 0.0,
            )
            if obs.skipped:
                print(
                    f"\nStep {step}: skip vision ({obs.reason}, "
                    f"dirty={obs.rect_count}) — waiting {IDLE_WAIT_S}s"
                )
                time.sleep(IDLE_WAIT_S)
                continue

            assert obs.shot is not None
            shot = obs.shot
            print(
                f"\nStep {step}: {obs.reason} jpeg {shot.width}x{shot.height} "
                f"(roi origin {obs.roi_x},{obs.roi_y} native {obs.roi_w}x{obs.roi_h}), "
                f"{len(shot.jpeg)} bytes, dirty_rects={obs.rect_count}"
            )
            with open(f"claude_step_{step:02d}.jpg", "wb") as f:
                f.write(shot.jpeg)

            action = decide_action(
                claude,
                shot.jpeg,
                shot.width,
                shot.height,
                GOAL,
                history,
                observe_note=obs.reason,
            )
            if not action or "type" not in action:
                print("Could not parse action — stopping.")
                break

            kind = action["type"]
            history.append(json.dumps(action))
            log_intent(step, f"model → {kind}", action=action)
            if not confirm_risky(f"{kind}", kind=kind, tags=[kind]):
                print("Risky action denied — stopping.")
                break

            if kind == "done":
                print(f"Done: {action.get('reason', '')}")
                break
            if kind == "fail":
                print(f"Fail: {action.get('reason', '')}")
                break
            if kind == "wait":
                time.sleep(max(0.1, action.get("ms", 1000) / 1000.0))
                continue
            if kind == "click":
                lx, ly = int(action["x"]), int(action["y"])
                x, y = map_click_to_desktop(
                    lx,
                    ly,
                    roi_x=obs.roi_x,
                    roi_y=obs.roi_y,
                    jpeg_w=shot.width,
                    jpeg_h=shot.height,
                    roi_w_native=obs.roi_w or None,
                    roi_h_native=obs.roi_h or None,
                )
                print(f"  → click jpeg ({lx}, {ly}) → desktop ({x}, {y})")
                gw.click(session.session_id, x=x, y=y)
            elif kind == "type":
                gw.type_text(session.session_id, str(action["text"]))
            elif kind == "key":
                gw.key_press(session.session_id, str(action["key"]))
            else:
                print(f"Unknown action type: {kind}")
                break

            time.sleep(STEP_PAUSE_S)
    finally:
        gw.end_session(session.session_id)
        print("\nSession ended.")


if __name__ == "__main__":
    main()
