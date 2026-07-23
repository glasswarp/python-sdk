"""Deterministic Minesweeper solver.

EXAMPLE / CUSTOMER CODE — this is the agent "brain," not Glasswarp platform code
(docs.glasswarp.com (eyes and hands; you supply the brain)). The platform provides eyes + hands; task logic like this
solver belongs to the customer / example layer.


Consumes a board matrix from ``minesweeper_grid.read_board`` (COVERED / FLAG /
0..8) and returns definitely-safe cells, definitely-mine cells, and a
best-probability guess when no forced move exists.

Logic: single-constraint rules + constraint subtraction (catches 1-1 / 1-2
patterns), iterated to a fixpoint, with a probability fallback for guesses.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from minesweeper_grid import COVERED, FLAG, MINE, UNKNOWN

Cell = tuple[int, int]


@dataclass
class Solution:
    safe: list[Cell] = field(default_factory=list)
    mines: set[Cell] = field(default_factory=set)
    guess: Cell | None = None
    probs: dict[Cell, float] = field(default_factory=dict)
    solved: bool = False  # no covered cells remain

    @property
    def has_safe(self) -> bool:
        return bool(self.safe)


def _neighbors(r: int, c: int, rows: int, cols: int) -> list[Cell]:
    out = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols:
                out.append((nr, nc))
    return out


def solve(board: list[list[int]], *, total_mines: int | None = None) -> Solution:
    rows = len(board)
    cols = len(board[0]) if rows else 0

    covered: set[Cell] = set()
    known_mines: set[Cell] = set()
    for r in range(rows):
        for c in range(cols):
            v = board[r][c]
            if v == COVERED:
                covered.add((r, c))
            elif v == FLAG:
                known_mines.add((r, c))

    sol = Solution()
    if not covered:
        sol.solved = True
        return sol

    safe: set[Cell] = set()

    def build_constraints() -> list[tuple[frozenset[Cell], int]]:
        """One constraint per number: (covered-unknown cells, mines still needed).

        ``mines`` is already net of currently-known mines, and the cell set
        already excludes known mines and cells proven safe. So a constraint is
        simply: exactly ``mines`` of ``cells`` are mines.
        """
        cons: list[tuple[frozenset[Cell], int]] = []
        for r in range(rows):
            for c in range(cols):
                v = board[r][c]
                if not (0 <= v <= 8):
                    continue
                unknown: list[Cell] = []
                mines_adj = 0
                ambiguous = False
                for nr, nc in _neighbors(r, c, rows, cols):
                    cell = (nr, nc)
                    nv = board[nr][nc]
                    if nv in (UNKNOWN, MINE):
                        ambiguous = True
                        break
                    if cell in known_mines:
                        mines_adj += 1
                    elif cell in covered and cell not in safe:
                        unknown.append(cell)
                if ambiguous or not unknown:
                    continue
                remaining = v - mines_adj
                # Skip contradictory constraints (misread) instead of trusting them.
                if remaining < 0 or remaining > len(unknown):
                    continue
                cons.append((frozenset(unknown), remaining))
        return cons

    # Iterate simple rules + subtraction to a fixpoint. Deduce from a consistent
    # snapshot each pass, then apply — never mutate mid-scan.
    changed = True
    while changed:
        changed = False
        cons = build_constraints()

        new_safe: set[Cell] = set()
        new_mines: set[Cell] = set()
        for cells, mines in cons:
            if mines == 0:
                new_safe |= cells
            elif mines == len(cells):
                new_mines |= cells

        if new_safe - safe:
            safe |= new_safe
            changed = True
        if new_mines - known_mines:
            known_mines |= new_mines
            changed = True
        if changed:
            continue

        # Constraint subtraction: A ⊂ B ⇒ (B−A) holds exactly (mB−mA) mines.
        for i in range(len(cons)):
            ca, ma = cons[i]
            for j in range(len(cons)):
                if i == j:
                    continue
                cb, mb = cons[j]
                if ca < cb:  # strict subset
                    diff = cb - ca
                    dm = mb - ma
                    if dm == 0:
                        if diff - safe:
                            safe |= diff
                            changed = True
                    elif dm == len(diff):
                        if diff - known_mines:
                            known_mines |= diff
                            changed = True
            if changed:
                break

    remaining_covered = [c for c in covered if c not in known_mines and c not in safe]

    sol.safe = sorted(safe)
    sol.mines = set(known_mines)

    if sol.safe:
        return sol

    # No forced move — estimate mine probability for each covered-unknown cell.
    cons = build_constraints()
    max_density: dict[Cell, float] = {}
    for cells, mines in cons:
        live = [x for x in cells if x not in known_mines]
        m = mines - len([x for x in cells if x in known_mines])
        if not live or m < 0:
            continue
        d = m / len(live)
        for cell in live:
            if cell not in max_density or d > max_density[cell]:
                max_density[cell] = d

    # Global density for cells not touched by any constraint
    if total_mines is not None:
        rem_mines = max(0, total_mines - len(known_mines))
        unconstrained = [c for c in remaining_covered if c not in max_density]
        global_d = rem_mines / len(unconstrained) if unconstrained else 0.15
    else:
        global_d = (
            sum(max_density.values()) / len(max_density) if max_density else 0.15
        )

    probs: dict[Cell, float] = {}
    for cell in remaining_covered:
        probs[cell] = max_density.get(cell, global_d)
    sol.probs = probs

    if probs:
        sol.guess = min(probs, key=lambda k: (probs[k], k))
    return sol
