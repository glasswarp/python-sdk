"""CLI: ``glasswarp-demo <name>`` — run shipped showcase brains at click-speed.

Example / customer code entrypoints. Not Glasswarp platform logic.
Run contracts mirror mcp-server/src/demos.ts (list_demos / get_demo).
"""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
from pathlib import Path
from typing import Any

# Keep fields aligned with mcp-server/src/demos.ts DemoRunContract.
DEMOS: dict[str, dict[str, Any]] = {
    "minesweeper": {
        "script": "minesweeper_solver_demo.py",
        "title": "Minesweeper",
        "summary": "Clear Google Minesweeper on a real Windows PC at click-speed (CV + deterministic solver).",
        "command": "glasswarp-demo minesweeper",
        "install": 'pip install "glasswarp[demos]"',
        "docs_url": "https://docs.glasswarp.com/examples/minesweeper",
    },
    "mona-lisa": {
        "script": "paint_mona_lisa_demo.py",
        "title": "Mona Lisa (Paint)",
        "summary": "Paint a simplified Mona Lisa mosaic in Microsoft Paint and save it to the Desktop.",
        "command": "glasswarp-demo mona-lisa",
        "install": 'pip install "glasswarp[demos]"',
        "docs_url": "https://docs.glasswarp.com/examples/mona-lisa",
    },
    "paint": {
        "script": "paint_mark_demo.py",
        "title": "Paint mark",
        "summary": "Draw a themed GLASSWARP outline in Paint with native drag.",
        "command": "glasswarp-demo paint",
        "install": 'pip install "glasswarp[demos]"',
        "docs_url": "https://docs.glasswarp.com/examples/paint",
    },
    "notepad": {
        "script": "notepad_uia_demo.py",
        "title": "Notepad (UIA)",
        "summary": "Type into Notepad via Windows UI Automation targets.",
        "command": "glasswarp-demo notepad",
        "install": 'pip install "glasswarp[demos]"',
        "docs_url": "https://docs.glasswarp.com/examples/notepad",
    },
}

GUIDE = "https://docs.glasswarp.com/guides/ways-to-run-agents"


def _candidate_roots() -> list[Path]:
    """Resolve where example scripts live (env, package data, or repo checkout)."""
    roots: list[Path] = []
    env = os.environ.get("GLASSWARP_EXAMPLES", "").strip()
    if env:
        roots.append(Path(env).expanduser().resolve())

    pkg_scripts = Path(__file__).resolve().parent / "scripts"
    roots.append(pkg_scripts)

    here = Path.cwd().resolve()
    roots.extend(
        [
            here / "examples",
            here / "sdk" / "python" / "examples",
            here / "python" / "examples",
        ]
    )
    for parent in [here, *here.parents]:
        cand = parent / "sdk" / "python" / "examples"
        roots.append(cand)
        if parent.name == "python" and (parent / "examples").is_dir():
            roots.append(parent / "examples")

    seen: set[Path] = set()
    out: list[Path] = []
    for r in roots:
        try:
            r = r.resolve()
        except OSError:
            continue
        if r in seen:
            continue
        seen.add(r)
        out.append(r)
    return out


def find_script(demo: str) -> Path:
    meta = DEMOS[demo]
    name = meta["script"]
    for root in _candidate_roots():
        path = root / name
        if path.is_file():
            return path
    searched = "\n".join(f"  - {r}" for r in _candidate_roots()[:8])
    raise SystemExit(
        f"Could not find {name} for demo '{demo}'.\n"
        f"Searched:\n{searched}\n\n"
        "Fix: clone the Glasswarp repo and run from sdk/python, or set\n"
        "  export GLASSWARP_EXAMPLES=/path/to/sdk/python/examples\n"
        f"Docs: {meta.get('docs_url', GUIDE)}"
    )


def _contracts_for_json() -> list[dict[str, Any]]:
    return [
        {
            "id": demo_id,
            "title": meta["title"],
            "summary": meta["summary"],
            "install": meta["install"],
            "command": meta["command"],
            "command_alt": f"python -m glasswarp.demos {demo_id}",
            "docs_url": meta["docs_url"],
        }
        for demo_id, meta in DEMOS.items()
    ]


def _print_list(*, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"demos": _contracts_for_json()}, indent=2))
        return
    print("Glasswarp showcases (example brains — Glasswarp is eyes/hands)\n")
    print("Lanes: Assist=MCP tools · Showcase=these commands · Build=your SDK agent\n")
    for demo_id, meta in DEMOS.items():
        print(f"  {demo_id:12}  {meta['summary']}")
    print(
        "\nUsage:\n"
        "  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY\n"
        "  glasswarp-demo minesweeper\n"
        "  glasswarp-demo mona-lisa\n"
        "\n"
        "MCP: list_demos / get_demo return the same run contracts.\n"
        f"Guide: {GUIDE}"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="glasswarp-demo",
        description=(
            "Run Glasswarp showcase demos (deterministic example brains). "
            "Glasswarp provides eyes and hands; these scripts decide what to do."
        ),
    )
    parser.add_argument(
        "demo",
        nargs="?",
        choices=[*DEMOS.keys(), "list"],
        help="Demo to run, or 'list'",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="With list: print run contracts as JSON (matches MCP list_demos)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the script path and exit",
    )
    args = parser.parse_args(argv)

    if not args.demo or args.demo == "list":
        _print_list(as_json=args.json)
        return

    script = find_script(args.demo)
    if args.dry_run:
        print(script)
        return

    if not os.environ.get("GLASSWARP_API_KEY", "").strip():
        raise SystemExit(
            "Set GLASSWARP_API_KEY first (Console → API Keys).\n"
            "  export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY"
        )

    script_dir = str(script.parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)

    print(f"glasswarp-demo: running {script.name} ({args.demo})")
    print(
        "  Framing: an agent did this through the Glasswarp API — not “Glasswarp did it.”"
    )
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
