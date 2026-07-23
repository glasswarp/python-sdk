"""Gemini Minesweeper — Glasswarp eyes/hands + Gemini brain.

EXAMPLE / CUSTOMER CODE — not platform. docs.glasswarp.com (eyes and hands; you supply the brain).

Each step:
  Observe — unmarked frame + sparse SoM on unopened cells (eyes)
  Think   — Gemini returns a target id (brain — this script)
  Act     — gw.click_target (hands)
  Verify  — board_changed / re-observe before the next click

Setup:
  1. CV finds the green board → full Target grid
  2. Unmarked screenshot for board reading + confirm click effects
  3. Sparse corner SoM on *unopened* cells only (numbers stay visible)
  4. Gemini → click_target → verify

Requires:
  pip install "glasswarp[grounding]" google-genai
  export GEMINI_API_KEY=...
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import time

from google import genai
from google.genai import types
from google.genai.errors import ClientError
from PIL import Image
from glasswarp import GlasswarpClient, Target
from glasswarp.grounding import som_annotate

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)
_SDK = os.path.join(_EXAMPLES, "..")
if _SDK not in sys.path:
    sys.path.insert(0, _SDK)

from minesweeper_grid import (  # noqa: E402
    board_changed,
    cell_rgb_at_target,
    detect_grid,
    filter_unopened_targets,
    looks_like_game_over,
    snap_target_to_covered,
)

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")

GOAL = (
    "Play Google Minesweeper correctly. Clear safe cells using number logic; "
    "right-click to flag definite mines. If you hit a mine, say fail."
)

DEMO_BOOTSTRAP_CHROME = os.environ.get("DEMO_BOOTSTRAP_CHROME", "1") != "0"
CHROME_PATH = os.environ.get(
    "CHROME_PATH",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)
CHROME_URL = os.environ.get(
    "CHROME_URL",
    "https://www.google.com/fbx?fbx=minesweeper",
)
CHROME_ARGS = ["--start-maximized", "--new-window", CHROME_URL]

# Minesweeper needs real reasoning. Default to Pro (smartest that resolves via the
# *-latest alias on typical keys); thinking is enabled (see _gen_config_for).
# Override with GEMINI_MODEL=gemini-flash-latest for a faster, weaker player.
MODEL = os.environ.get("GEMINI_MODEL", "gemini-pro-latest")
MODEL_FALLBACKS = [
    MODEL,
    "gemini-pro-latest",
    "gemini-3.5-flash",
    "gemini-flash-latest",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
]
# THINK controls reasoning depth: minimal | low | medium | high.
# Pro defaults to medium for solid logic; flash to minimal for speed.
THINK = os.environ.get("THINK", "").strip().lower()
_resolved_model: str | None = None
MAX_STEPS = int(os.environ.get("MAX_STEPS", "40"))
STEP_PAUSE_S = float(os.environ.get("STEP_PAUSE_S", "0.6"))

PLAY_SYSTEM = """You are playing Minesweeper. You receive TWO images:
  (1) CLEAN board — read numbers / opened / flags / mines here.
  (2) MARKED board — every STILL-COVERED cell has a tiny red id number in its
      corner. Ids run 1..N and ONLY appear on covered cells you may click.

Reply with ONLY one JSON object:
  {"type":"target","id":"42","button":"left","see":"what you read","why":"logic"}
  {"type":"target","id":"42","button":"right","see":"...","why":"flag mine"}
  {"type":"done","reason":"won / large safe clear"}
  {"type":"fail","reason":"hit mine / stuck"}

Rules:
- READ the clean image first. Decide from number logic (adjacent counts).
- You WIN by revealing every safe cell. You do NOT need to flag mines. Track
  mines in your head; only ever LEFT-CLICK cells you have deduced are SAFE.
- Forced-safe rule: if a number N already has N mines among its neighbors
  (mines you deduced), every OTHER covered neighbor is SAFE — open one of those.
- NEVER left-click a cell you believe is a mine.
- The id you return MUST be a number printed on the MARKED image (a covered cell).
  Opened/number cells have NO id — never reference them as a click target.
- If no move is 100% forced, open the covered cell least likely to be a mine
  (touching the largest opened area / a low number with many covered neighbors).
- One action per turn; always {"button":"left"}.
- Include brief "see" (what you read on the clean board) and "why".
"""


def parse_action(text: str) -> dict | None:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    blob = text[start : end + 1]

    def _load(s: str) -> dict | None:
        try:
            data = json.loads(s)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    data = _load(blob)
    if data is None:
        fixed = re.sub(r"([\{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', blob)
        data = _load(fixed)
    if not data:
        return None
    kind = data.get("type")
    if kind == "target" and "id" not in data:
        return None
    if kind == "cell" and ("row" not in data or "col" not in data):
        return None
    return data


def _jpeg_board_crop(
    jpeg: bytes,
    *,
    box_native: tuple[int, int, int, int],
    native_w: int,
    native_h: int,
    pad: int = 24,
) -> bytes:
    """Crop to the Minesweeper board (+pad) so Gemini isn't fed a full desktop."""
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    jw, jh = img.size
    sx = jw / max(1, native_w)
    sy = jh / max(1, native_h)
    x0, y0, x1, y1 = box_native
    left = max(0, int(x0 * sx) - pad)
    top = max(0, int(y0 * sy) - pad)
    right = min(jw, int(x1 * sx) + pad)
    bottom = min(jh, int(y1 * sy) + pad)
    crop = img.crop((left, top, right, bottom))
    out = io.BytesIO()
    crop.save(out, format="JPEG", quality=85)
    return out.getvalue()


_THINK_LEVELS = {
    "minimal": "MINIMAL",
    "low": "LOW",
    "medium": "MEDIUM",
    "high": "HIGH",
}


def _think_level_for(model: str) -> str:
    """Reasoning depth. Pro → high (best play), flash → minimal; THINK overrides."""
    if THINK in _THINK_LEVELS:
        return _THINK_LEVELS[THINK]
    name = model.lower()
    if "pro" in name:
        return "HIGH"
    return "MINIMAL"


def _gen_config_for(model: str) -> types.GenerateContentConfig | None:
    """Set thinking depth per model family.

    Gemini 3.x + ``*-latest`` aliases use ``thinking_level``; Gemini 2.5 uses
    ``thinking_budget``. Lite models have no thinking knob. A 400 here is caught
    in ``ask_gemini`` and retried without config.
    """
    name = model.lower()
    if "lite" in name:
        return None
    level_name = _think_level_for(model)
    try:
        if "2.5" in name:
            # 2.5 has no thinking_level; approximate with a budget.
            budget = {"MINIMAL": 0, "LOW": 512, "MEDIUM": 2048, "HIGH": 8192}[
                level_name
            ]
            return types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(thinking_budget=budget),
            )
        return types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(
                thinking_level=getattr(types.ThinkingLevel, level_name),
            ),
        )
    except Exception:
        return None


def ask_gemini(
    client: genai.Client,
    clean_jpeg: bytes,
    marked_jpeg: bytes,
    *,
    extra: str = "",
) -> dict | None:
    global _resolved_model
    with Image.open(io.BytesIO(clean_jpeg)) as img:
        vw, vh = img.size

    prompt = (
        f"{PLAY_SYSTEM}\n\n"
        f"Goal: {GOAL}\n"
        f"Image size: {vw}x{vh}\n"
        f"{extra}"
        "Image 1 = CLEAN board. Image 2 = MARKED (clickable ids). "
        "Return the next JSON action."
    )

    models: list[str] = []
    if _resolved_model:
        models.append(_resolved_model)
    for m in MODEL_FALLBACKS:
        if m and m not in models:
            models.append(m)

    last_err: Exception | None = None
    for model in models:
        for attempt in range(3):
            print(f"  → calling Gemini model={model} (attempt {attempt + 1})…", flush=True)
            t0 = time.time()
            try:
                kwargs: dict = {
                    "model": model,
                    "contents": [
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_text(text="CLEAN board:"),
                                types.Part.from_bytes(
                                    data=clean_jpeg, mime_type="image/jpeg"
                                ),
                                types.Part.from_text(
                                    text="MARKED board (click these ids):"
                                ),
                                types.Part.from_bytes(
                                    data=marked_jpeg, mime_type="image/jpeg"
                                ),
                                types.Part.from_text(text=prompt),
                            ],
                        )
                    ],
                }
                cfg = _gen_config_for(model)
                if cfg is not None:
                    kwargs["config"] = cfg
                response = client.models.generate_content(**kwargs)
                _resolved_model = model
                text = (response.text or "").strip()
                print(
                    f"  Gemini ({model}, {time.time() - t0:.1f}s): {text}",
                    flush=True,
                )
                return parse_action(text)
            except ClientError as e:
                last_err = e
                msg = str(e)
                print(
                    f"  Gemini error ({model}, {time.time() - t0:.1f}s): "
                    f"code={getattr(e, 'code', '?')} {msg[:200]}",
                    flush=True,
                )
                if e.code == 404 or "NOT_FOUND" in msg or "no longer available" in msg:
                    print(f"  Model {model} unavailable — trying next", flush=True)
                    break
                # Bad thinking config on this model — retry once without it
                if e.code == 400 and "thinking" in msg.lower() and attempt == 0:
                    print("  retrying without thinking config…", flush=True)
                    try:
                        response = client.models.generate_content(
                            model=model,
                            contents=kwargs["contents"],
                        )
                        _resolved_model = model
                        text = (response.text or "").strip()
                        print(f"  Gemini ({model}): {text}", flush=True)
                        return parse_action(text)
                    except ClientError as e2:
                        last_err = e2
                        break
                if e.code == 429:
                    wait = 5 * (attempt + 1)
                    print(f"  Gemini rate limit — retry in {wait}s", flush=True)
                    time.sleep(wait)
                    continue
                raise
    raise last_err or RuntimeError("Gemini request failed")


def classify_end(client: genai.Client, jpeg: bytes) -> str:
    """Ask Gemini whether the board is a WIN, LOSS, or still PLAYING."""
    prompt = (
        "This is a Google Minesweeper board. Reply with ONE word only:\n"
        "WIN — all safe cells revealed / 'You win' / confetti.\n"
        "LOSS — a mine exploded (red cell) / bombs revealed / 'Game over'.\n"
        "PLAYING — game still in progress with covered cells.\n"
    )
    models = [_resolved_model] if _resolved_model else [MODEL]
    for model in models:
        try:
            resp = client.models.generate_content(
                model=model,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
                            types.Part.from_text(text=prompt),
                        ],
                    )
                ],
            )
            word = (resp.text or "").strip().upper()
            for tag in ("WIN", "LOSS", "PLAYING"):
                if tag in word:
                    return tag
        except ClientError:
            continue
    return "UNKNOWN"


def _center_target(targets: list[Target]) -> Target:
    """True geometric center cell (not list midpoint — that is left edge)."""
    by_name = {t.name: t for t in targets if t.name}
    rows = sorted({int(n.split(",")[0]) for n in by_name})
    cols = sorted({int(n.split(",")[1]) for n in by_name})
    if rows and cols:
        name = f"{rows[len(rows) // 2]},{cols[len(cols) // 2]}"
        if name in by_name:
            return by_name[name]
    return targets[len(targets) // 2]


def main() -> None:
    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")
    if not GEMINI_API_KEY:
        raise SystemExit("Set GEMINI_API_KEY")

    # Customer/brain hygiene — see examples/safe_session.py + docs safe-agent-sessions
    from safe_session import ensure_app_allowed, print_safe_session_banner

    print_safe_session_banner(mode="example/gemini_agent_loop")
    if DEMO_BOOTSTRAP_CHROME:
        ensure_app_allowed(CHROME_PATH)

    gemini = genai.Client(api_key=GEMINI_API_KEY)
    gw = GlasswarpClient(api_key=GLASSWARP_API_KEY, base_url=GLASSWARP_BASE_URL)

    rigs = gw.list_rigs()
    rig = next((r for r in rigs if r.online and r.api_access_enabled), None)
    if not rig:
        raise SystemExit("No online rig with API access enabled")

    print(f"Rig: {rig.name} ({rig.id})")
    print(f"Model: {MODEL}")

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
    print(f"  Console Live View: open /console sessions → Eye on {sid}")
    time.sleep(1.0)

    gw.key_press(sid, "Escape")
    time.sleep(0.3)
    gw.key_press(sid, "Escape")
    time.sleep(0.3)

    if DEMO_BOOTSTRAP_CHROME:
        print(f"  → launch_app {CHROME_PATH} {CHROME_ARGS}")
        print(f"  launch_app result: {gw.launch_app(sid, CHROME_PATH, args=CHROME_ARGS)}")
        time.sleep(6.0)

    targets: list[Target] = []
    grid_box = None
    for attempt in range(8):
        obs = gw.observe(sid, max_width=1280, quality=85, mark=False)
        grid = detect_grid(
            obs.jpeg, native_w=obs.native_width, native_h=obs.native_height
        )
        with open("gemini_calibrate.jpg", "wb") as f:
            f.write(obs.jpeg)
        if grid is not None:
            targets = grid.to_targets()
            grid_box = (grid.x0, grid.y0, grid.x1, grid.y1)
            print(
                f"  → CV board ({grid.x0},{grid.y0})-({grid.x1},{grid.y1}) "
                f"{grid.rows}x{grid.cols} → {len(targets)} targets"
            )
            break
        print(f"  CV board not found (attempt {attempt + 1}/8)")
        time.sleep(1.0)

    if not targets or grid_box is None:
        raise SystemExit("Could not detect Minesweeper board — see gemini_calibrate.jpg")

    mid = _center_target(targets)
    print(f"  → start click_target {mid.id} center {mid.center} name={mid.name}")
    before = gw.observe(sid, max_width=1280, quality=85, mark=False)
    gw.click_target(sid, mid, button="left")
    time.sleep(1.0)
    after = gw.observe(sid, max_width=1280, quality=85, mark=False)
    changed, mad = board_changed(
        before.jpeg,
        after.jpeg,
        x0=grid_box[0],
        y0=grid_box[1],
        x1=grid_box[2],
        y1=grid_box[3],
        native_w=after.native_width,
        native_h=after.native_height,
    )
    print(f"  → confirm start click: changed={changed} mad={mad:.1f}")
    with open("gemini_confirm_start.jpg", "wb") as f:
        f.write(after.jpeg)

    grid = detect_grid(
        after.jpeg, native_w=after.native_width, native_h=after.native_height
    )
    if grid is not None:
        targets = grid.to_targets()
        grid_box = (grid.x0, grid.y0, grid.x1, grid.y1)
        print(f"  → re-calibrated {grid.rows}x{grid.cols} ({len(targets)} targets)")

    history: list[str] = []
    failed_names: set[str] = set()  # blacklist opened/no-effect cells by row,col
    last_confirm = "none yet"

    try:
        for step in range(1, MAX_STEPS + 1):
            # Dismiss any Chrome context menu from a prior right-click
            gw.key_press(sid, "Escape")
            time.sleep(0.15)

            clean = gw.observe(sid, max_width=1280, quality=85, mark=False)
            if looks_like_game_over(
                clean.jpeg,
                box_native=grid_box,
                native_w=clean.native_width,
                native_h=clean.native_height,
            ):
                print(f"\nStep {step}: 💥 hit a mine — game over")
                with open("gemini_final.jpg", "wb") as f:
                    f.write(clean.jpeg)
                break

            # Re-detect the grid each step (cheap, keeps geometry honest)
            g = detect_grid(
                clean.jpeg,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )
            if g is not None:
                targets = g.to_targets()
                grid_box = (g.x0, g.y0, g.x1, g.y1)

            covered = filter_unopened_targets(
                clean.jpeg,
                targets,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )
            playable = [t for t in covered if t.name not in failed_names]
            if not playable:
                with open("gemini_final.jpg", "wb") as f:
                    f.write(clean.jpeg)
                # Ask the model to confirm — no green cells could be a win OR a
                # mine explosion that revealed everything.
                verdict = classify_end(gemini, clean.jpeg)
                if verdict == "WIN":
                    print(f"\nStep {step}: 🏆 all safe cells revealed — WIN!")
                elif verdict == "LOSS":
                    print(f"\nStep {step}: 💥 board cleared by a mine — LOSS")
                elif not covered:
                    print(f"\nStep {step}: no covered cells left (verdict {verdict})")
                else:
                    print(
                        f"\nStep {step}: no playable cells "
                        f"({len(covered)} covered, all blacklisted; verdict {verdict})"
                    )
                break
            covered = playable

            # Renumber clickable cells 1..N so every visible mark is valid and
            # covered. The model literally cannot name an opened cell.
            clickable: list[Target] = []
            for i, t in enumerate(covered, start=1):
                clickable.append(
                    Target(
                        id=str(i),
                        x=t.x,
                        y=t.y,
                        w=t.w,
                        h=t.h,
                        role=t.role,
                        name=t.name,
                        source=t.source,
                    )
                )
            by_id = {t.id: t for t in clickable}

            marked_jpeg = som_annotate(
                clean.jpeg,
                clickable,
                native_width=clean.native_width,
                native_height=clean.native_height,
                style="corner",
            )

            clean_for_llm = _jpeg_board_crop(
                clean.jpeg,
                box_native=grid_box,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )
            marked_for_llm = _jpeg_board_crop(
                marked_jpeg,
                box_native=grid_box,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )

            print(
                f"\nStep {step}: jpeg {clean.width}x{clean.height} "
                f"clickable={len(clickable)}/{len(targets)} "
                f"native={clean.native_width}x{clean.native_height}",
                flush=True,
            )
            with open(f"gemini_step_{step:02d}_clean.jpg", "wb") as f:
                f.write(clean.jpeg)
            with open(f"gemini_step_{step:02d}_marked.jpg", "wb") as f:
                f.write(marked_jpeg)

            hist = "\n".join(history[-8:]) if history else "(none)"
            action = ask_gemini(
                gemini,
                clean_for_llm,
                marked_for_llm,
                extra=(
                    f"Clickable mark ids are 1..{len(clickable)} "
                    "(each printed on a still-COVERED green cell).\n"
                    f"Last click confirm: {last_confirm}\n"
                    f"Recent actions:\n{hist}\n"
                    "Return ONLY an id shown on the MARKED image.\n"
                ),
            )
            if not action or "type" not in action:
                print("Could not parse action — retrying.")
                continue

            kind = action["type"]
            history.append(json.dumps(action))
            if action.get("see") or action.get("why"):
                print(f"  see: {action.get('see', '')}")
                print(f"  why: {action.get('why', '')}")

            if kind == "done":
                print(f"Done: {action.get('reason', '')}")
                break
            if kind == "fail":
                print(f"Fail: {action.get('reason', '')}")
                break

            button = str(action.get("button") or "left").lower()
            if button not in ("left", "right", "middle"):
                button = "left"

            tid = str(action["id"]) if kind == "target" else None
            if tid is None or tid not in by_id:
                print(
                    f"  ⚠ id {tid} not in 1..{len(clickable)} — skipping",
                    flush=True,
                )
                history.append(f'{{"note":"rejected out-of-range id {tid}"}}')
                continue

            chosen = by_id[tid]
            snapped = snap_target_to_covered(
                clean.jpeg,
                chosen,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )
            if snapped is None:
                rgb = cell_rgb_at_target(
                    clean.jpeg,
                    chosen,
                    native_w=clean.native_width,
                    native_h=clean.native_height,
                )
                print(
                    f"  ⚠ id {tid} ({chosen.name}) not covered (rgb={rgb}) — "
                    "grid drift; blacklisting",
                    flush=True,
                )
                if chosen.name:
                    failed_names.add(chosen.name)
                continue

            rgb = cell_rgb_at_target(
                clean.jpeg,
                snapped,
                native_w=clean.native_width,
                native_h=clean.native_height,
            )
            print(
                f"  → click id {tid} (cell {chosen.name}) {button} "
                f"at {snapped.center} rgb={rgb}",
                flush=True,
            )
            before = clean
            gw.move_mouse(sid, snapped.center[0], snapped.center[1])
            time.sleep(0.08)
            gw.click_target(sid, snapped, button=button)
            time.sleep(STEP_PAUSE_S)
            after = gw.observe(sid, max_width=1280, quality=85, mark=False)
            changed, mad = board_changed(
                before.jpeg,
                after.jpeg,
                x0=grid_box[0],
                y0=grid_box[1],
                x1=grid_box[2],
                y1=grid_box[3],
                native_w=after.native_width,
                native_h=after.native_height,
            )
            last_confirm = (
                f"cell={chosen.name} button={button} changed={changed} mad={mad:.1f}"
            )
            print(f"  → confirm: {last_confirm}", flush=True)
            with open(f"gemini_confirm_{step:02d}.jpg", "wb") as f:
                f.write(after.jpeg)
            if looks_like_game_over(
                after.jpeg,
                box_native=grid_box,
                native_w=after.native_width,
                native_h=after.native_height,
            ):
                print("  → 💥 hit a mine — game over")
                with open("gemini_final.jpg", "wb") as f:
                    f.write(after.jpeg)
                break
            if not changed:
                # Left-click on a covered cell that didn't change = coord/edge miss
                # (right-click flags may legitimately not move enough pixels).
                if button != "right" and chosen.name:
                    print(
                        "  ⚠ left-click had no effect — blacklisting cell",
                        flush=True,
                    )
                    failed_names.add(chosen.name)
                gw.key_press(sid, "Escape")
    finally:
        gw.end_session(sid)
        print("\nSession ended.")


if __name__ == "__main__":
    main()
