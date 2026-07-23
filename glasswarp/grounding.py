"""Set-of-Mark (SoM) helpers for agent grounding."""

from __future__ import annotations

import io
from typing import Sequence

from glasswarp.types import Target


def som_annotate(
    jpeg: bytes,
    targets: Sequence[Target],
    *,
    native_width: int,
    native_height: int,
    style: str = "badge",
) -> bytes:
    """Draw numbered marks on a JPEG for VLM grounding.

    Target bboxes are in *native capture* coords; the JPEG may be downscaled.
    ``style``:
      - ``badge`` (default): cyan box + opaque red id badge (good for sparse UIA)
      - ``corner``: thin outline + tiny corner id — keeps cell contents readable
        (needed for dense grids like Minesweeper)

    Requires Pillow (``pip install pillow``).
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as e:
        raise ImportError(
            "som_annotate requires Pillow — pip install pillow"
        ) from e

    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    draw = ImageDraw.Draw(img)
    jw, jh = img.size
    sx = jw / max(1, native_width)
    sy = jh / max(1, native_height)

    corner = style == "corner"
    font_size = 9 if corner else 12
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", font_size)
    except Exception:
        font = ImageFont.load_default()

    for t in targets:
        x0 = t.x * sx
        y0 = t.y * sy
        x1 = (t.x + t.w) * sx
        y1 = (t.y + t.h) * sy
        outline = (0, 180, 255) if corner else (0, 200, 255)
        draw.rectangle([x0, y0, x1, y1], outline=outline, width=1 if corner else 2)
        label = t.id
        bx, by = x0 + 1, y0 + 1
        if corner:
            tw = max(8, 5 * len(label))
            th = 10
            # Semi-transparent feel via dark red (small — leaves cell center free)
            draw.rectangle([bx, by, bx + tw, by + th], fill=(200, 30, 30))
            draw.text((bx + 1, by), label, fill=(255, 255, 255), font=font)
        else:
            tw = max(10, 7 * len(label))
            th = 14
            draw.rectangle([bx, by, bx + tw, by + th], fill=(255, 40, 40))
            draw.text((bx + 2, by + 1), label, fill=(255, 255, 255), font=font)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def targets_from_grid(
    *,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    rows: int,
    cols: int,
    id_prefix: str = "",
    source: str = "grid",
) -> list[Target]:
    """Build one target per cell of a rectangular grid (native coords)."""
    cell_w = (x1 - x0) / max(1, cols)
    cell_h = (y1 - y0) / max(1, rows)
    out: list[Target] = []
    n = 1
    for r in range(rows):
        for c in range(cols):
            tx = int(round(x0 + c * cell_w))
            ty = int(round(y0 + r * cell_h))
            tw = int(round(cell_w))
            th = int(round(cell_h))
            tid = f"{id_prefix}{n}" if id_prefix else str(n)
            out.append(
                Target(
                    id=tid,
                    x=tx,
                    y=ty,
                    w=tw,
                    h=th,
                    role="cell",
                    name=f"{r},{c}",
                    source=source,
                )
            )
            n += 1
    return out
