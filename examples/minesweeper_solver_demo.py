"""Minesweeper, solved through Glasswarp — deterministic, no LLM in the loop.

EXAMPLE / CUSTOMER CODE — not platform. See docs.glasswarp.com (eyes and hands; you supply the brain) (messaging
law): Glasswarp gives the agent *eyes and hands* on a real Windows machine; the
customer supplies the *brain*. Here the platform does the hard parts — real-time
capture via ``observe``, pixel-accurate grounding, native input via
``click_target`` — while the "brain" (board-reading CV + deterministic solver in
this same examples/ folder) supplies the moves. It wins reliably, at click-speed.

Frame it as: *"an agent solved Minesweeper on a real PC through the Glasswarp
API,"* never *"Glasswarp solves Minesweeper."*

Each round (docs.glasswarp.com (eyes and hands; you supply the brain)):
  Observe — gw.observe (eyes)
  Think   — CV grid + read_board + solve()  (this file / examples — the brain)
  Act     — gw.click_target (hands)
  Verify  — observe again before the next round

Requires:
  pip install pillow
  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY

Safe-session: budgets + end_session; see examples/safe_session.py and
docs.glasswarp.com/guides/safe-agent-sessions
"""

from __future__ import annotations

import os
import sys
import time

from glasswarp import GlasswarpClient, Target

_EXAMPLES = os.path.dirname(os.path.abspath(__file__))
if _EXAMPLES not in sys.path:
    sys.path.insert(0, _EXAMPLES)
_SDK = os.path.join(_EXAMPLES, "..")
if _SDK not in sys.path:
    sys.path.insert(0, _SDK)

from safe_session import ensure_app_allowed, print_safe_session_banner  # noqa: E402

from minesweeper_grid import (  # noqa: E402
    COVERED,
    FLAG,
    MINE,
    BoardGrid,
    board_changed,
    cell_rgb_at_target,
    detect_grid,
    read_board,
    snap_target_to_covered,
)
from minesweeper_solver import solve  # noqa: E402

GLASSWARP_API_KEY = os.environ.get("GLASSWARP_API_KEY", "")
GLASSWARP_BASE_URL = os.environ.get(
    "GLASSWARP_BASE_URL", "https://signal.glasswarp.com"
)

DEMO_BOOTSTRAP_CHROME = os.environ.get("DEMO_BOOTSTRAP_CHROME", "1") != "0"
CHROME_PATH = os.environ.get(
    "CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"
)
CHROME_URL = os.environ.get("CHROME_URL", "https://www.google.com/fbx?fbx=minesweeper")
CHROME_ARGS = ["--start-maximized", "--new-window", CHROME_URL]

TOTAL_MINES = int(os.environ.get("TOTAL_MINES", "40"))  # Google "Medium" = 40
MAX_ROUNDS = int(os.environ.get("MAX_ROUNDS", "60"))
CLICK_PAUSE_S = float(os.environ.get("CLICK_PAUSE_S", "0.12"))


def _cell_target(grid: BoardGrid, r: int, c: int) -> Target:
    """Center target (native coords) for board cell (r, c)."""
    cw = (grid.x1 - grid.x0) / grid.cols
    ch = (grid.y1 - grid.y0) / grid.rows
    x = int(round(grid.x0 + c * cw))
    y = int(round(grid.y0 + r * ch))
    return Target(
        id=f"{r},{c}",
        x=x,
        y=y,
        w=int(round(cw)),
        h=int(round(ch)),
        role="cell",
        name=f"{r},{c}",
        source="grid",
    )


def _observe_grid(gw: GlasswarpClient, sid: str):
    obs = gw.observe(sid, max_width=1280, quality=85, mark=False)
    grid = detect_grid(obs.jpeg, native_w=obs.native_width, native_h=obs.native_height)
    return obs, grid


def _observe(gw: GlasswarpClient, sid: str):
    return gw.observe(sid, max_width=1280, quality=85, mark=False)


def _board_is_stale(board: list[list[int]]) -> bool:
    """True when the locked grid no longer maps to a real board.

    Happens if a win/end overlay replaces the board: almost no covered cells and
    almost no readable numbers, i.e. the read is mostly UNKNOWN.
    """
    from minesweeper_grid import UNKNOWN

    cells = [v for row in board for v in row]
    if not cells:
        return True
    unknown = sum(1 for v in cells if v == UNKNOWN)
    numbers = sum(1 for v in cells if 0 <= v <= 8)
    return unknown / len(cells) > 0.6 and numbers < 6


def _render(board: list[list[int]]) -> str:
    sym = {COVERED: ".", FLAG: "F", -3: "*", -4: "?", 0: " "}
    return "\n".join(
        "".join(sym.get(v, str(v)) for v in row) for row in board
    )


def main() -> None:
    print_safe_session_banner(mode="example/minesweeper_solver_demo")
    if DEMO_BOOTSTRAP_CHROME:
        ensure_app_allowed(CHROME_PATH)

    if not GLASSWARP_API_KEY:
        raise SystemExit("Set GLASSWARP_API_KEY")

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
    print(f"  Console Live View: open /console sessions → Eye on {sid}")
    time.sleep(1.0)

    gw.key_press(sid, "Escape")
    time.sleep(0.2)
    gw.key_press(sid, "Escape")
    time.sleep(0.2)

    if DEMO_BOOTSTRAP_CHROME:
        print(f"  → launch_app {CHROME_PATH} {CHROME_ARGS}")
        print(f"  launch_app result: {gw.launch_app(sid, CHROME_PATH, args=CHROME_ARGS)}")
        time.sleep(6.0)

    result = "unknown"
    try:
        # Find the board
        grid = None
        obs = None
        for attempt in range(8):
            obs, grid = _observe_grid(gw, sid)
            with open("gemini_calibrate.jpg", "wb") as f:
                f.write(obs.jpeg)
            if grid is not None:
                print(
                    f"  → CV board ({grid.x0},{grid.y0})-({grid.x1},{grid.y1}) "
                    f"{grid.rows}x{grid.cols}"
                )
                break
            print(f"  board not found ({attempt + 1}/8)")
            time.sleep(1.0)
        if grid is None or obs is None:
            raise SystemExit("Could not detect board — see gemini_calibrate.jpg")

        # Opening move: center cell (first click is always safe)
        start = _cell_target(grid, grid.rows // 2, grid.cols // 2)
        print(f"  → opening click at center {start.center}")
        gw.click_target(sid, start, button="left")
        time.sleep(0.8)

        # The board never moves during a game, so lock the grid from the initial
        # detection and stop re-detecting — re-detection keys off green covered
        # tiles, which vanish as the board clears (that caused early "board not
        # detected" bail-outs and mid-game mis-alignment).
        for rnd in range(1, MAX_ROUNDS + 1):
            obs = _observe(gw, sid)
            board = read_board(
                obs.jpeg, grid, native_w=obs.native_width, native_h=obs.native_height
            )
            # A revealed detonated mine cell = we lost. (Red "3" digits do NOT
            # count — read_board only flags fully-red cells as MINE.)
            if any(v == MINE for row in board for v in row):
                with open("gemini_final.jpg", "wb") as f:
                    f.write(obs.jpeg)
                result = "loss"
                print(f"\nRound {rnd}: 💥 detonated mine on board — LOSS")
                print(_render(board))
                break

            if _board_is_stale(board):
                with open("gemini_final.jpg", "wb") as f:
                    f.write(obs.jpeg)
                result = "win" if rnd > 1 else "ended"
                print(
                    f"\nRound {rnd}: board cleared / end overlay — "
                    f"{'🏆 WIN' if result == 'win' else 'ended'} "
                    "(see gemini_final.jpg)"
                )
                break

            covered = sum(row.count(COVERED) for row in board)
            sol = solve(board, total_mines=TOTAL_MINES)

            print(f"\nRound {rnd}: covered={covered} native={obs.native_width}x{obs.native_height}")
            print(_render(board))
            print(
                f"  solver: safe={len(sol.safe)} mines={len(sol.mines)} "
                f"guess={sol.guess}"
            )

            remaining_covered = covered - len(sol.mines)
            remaining_mines = TOTAL_MINES - len(sol.mines)

            if covered == 0 or remaining_covered <= 0:
                result = "win"
                print("  🏆 all safe cells revealed — WIN!")
                break

            # Choose the moves for this round
            if sol.safe:
                moves = sol.safe
            else:
                # No forced move. If everything left is a mine, we've won.
                if remaining_covered <= remaining_mines:
                    result = "win"
                    print("  🏆 only mines remain covered — WIN!")
                    break
                if sol.guess is None:
                    print("  no move available — stopping")
                    break
                p = sol.probs.get(sol.guess, 0.0)
                print(f"  ⚠ no forced move — guessing {sol.guess} (p_mine≈{p:.2f})")
                moves = [sol.guess]

            clicked = 0
            for (r, c) in moves:
                t = _cell_target(grid, r, c)
                snapped = snap_target_to_covered(
                    obs.jpeg,
                    t,
                    native_w=obs.native_width,
                    native_h=obs.native_height,
                )
                if snapped is None:
                    continue  # already opened / not covered anymore
                gw.click_target(sid, snapped, button="left")
                clicked += 1
                time.sleep(CLICK_PAUSE_S)
            print(f"  → clicked {clicked} cell(s)")
            if clicked == 0:
                print("  nothing left to click this round — stopping")
                break
            time.sleep(0.5)

        # Final frame + verdict
        final, _ = _observe_grid(gw, sid)
        with open("gemini_final.jpg", "wb") as f:
            f.write(final.jpeg)
        print(f"\nResult: {result} (final frame saved to gemini_final.jpg)")
    finally:
        gw.end_session(sid)
        print("Session ended.")


if __name__ == "__main__":
    main()
