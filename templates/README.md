# Glasswarp templates

Outcome-named starters for agents on **real Windows machines**.

Glasswarp supplies **eyes** (`observe`, screenshots, UIA targets) and **hands**
(`click_target`, `type_text`, `drag`, …). **You supply the brain** — model,
prompts, CV, planners. Nothing in this folder is platform code; it is example /
customer-shaped task logic (`https://docs.glasswarp.com` §0).

Canonical loop (every template):

```
Observe  — screenshot / dirty / UIA / SoM
Think    — your code or model decides the next step
Act      — one native action (or a small batch)
Verify   — observe again; correct or stop
```

## Catalog

| Template | What it shows | Run |
| --- | --- | --- |
| [`observe_think_act/`](observe_think_act/) | Minimal agent-loop skeleton (no LLM required) | `python templates/observe_think_act/main.py` |
| [`notepad_type/`](notepad_type/) | Launch Notepad → UIA edit → type | `python templates/notepad_type/main.py` |
| [`live_view_hitl/`](live_view_hitl/) | Start session, print Live View, wait for human | `python templates/live_view_hitl/main.py` |

### Showcase demos (longer; under `examples/`)

| Demo | Why it exists |
| --- | --- |
| `examples/paint_mona_lisa_demo.py` | Slim Mona Lisa + Desktop save (Paint left open) |
| `examples/paint_mona_lisa_demo_robust.py` | Same demo with long Save As recovery (optional) |
| `examples/minesweeper_solver_demo.py` | Demo: observe → CV+solver → `click_target` → verify (fast) |
| `examples/gemini_agent_loop.py` | Same Minesweeper demo with Gemini + SoM as the brain |
| `examples/paint_mark_demo.py` | Paint wordmark / ribbon targeting |

## vs Browserbase templates

Browserbase sells **cloud browsers**. Stagehand adds `observe` / `act` / `extract`
/ `agent` — often with their Model Gateway in the LLM path. That stacks
**runtime + automation + model routing**.

Glasswarp sells **eyes and hands on a Windows PC you already own**. Templates
here stay thin transports around your brain. We do **not** ship an opaque
“agent that does the job” as the product.

## Setup

```bash
pip install "glasswarp[grounding]"   # grounding optional; needed for SoM helpers
export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
# From sdk/python/
python templates/observe_think_act/main.py
```

Watch any session: **Console → Sessions → Eye**.

## Safe session hygiene

Templates import `examples/safe_session.py` (budgets, intent logs, app
allowlist, optional `REQUIRE_CONFIRM=1`). That matches
[Safe agent sessions](https://docs.glasswarp.com/guides/safe-agent-sessions) —
Glasswarp is the I/O layer; these helpers are the brain layer.

```bash
export REQUIRE_CONFIRM=1   # prompt before risky acts
export MAX_STEPS=40
export ALLOWED_APPS=notepad.exe,mspaint.exe,chrome.exe
```
