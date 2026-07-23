"""Demo runners — example/customer brains, not platform logic.

See docs.glasswarp.com (eyes and hands; you supply the brain): Glasswarp is eyes and hands; these demos supply a
deterministic brain loop. Prefer ``glasswarp-demo <name>`` over putting an LLM
in the observe→click inner loop (MCP tools).
"""

__all__ = ["main"]


def main() -> None:
    from glasswarp.demos.cli import main as _main

    _main()
