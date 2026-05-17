# /// script
# requires-python = ">=3.11"
# dependencies = ["matplotlib", "numpy"]
# ///
"""Render the ansa README banner: logo glyph + 'ansa' wordmark + expansion
'Anastomotic Node Store & API' with the four acronym capitals highlighted."""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.transforms import Bbox

from make_logo import ACCENT, FG, OUTLINE, draw as draw_glyph

HERE = Path(__file__).parent

WORDMARK = "ansa"
EXPANSION = [
    ("A", True), ("nastomotic ", False),
    ("N", True), ("ode ", False),
    ("S", True), ("tore & ", False),
    ("A", True), ("PI", False),
]


def render_banner(path: Path, bg: str | None = None, dpi: int = 300) -> None:
    fig = plt.figure(figsize=(12, 3.2))
    if bg is not None:
        fig.patch.set_facecolor(bg)
        text_fg = OUTLINE
    else:
        fig.patch.set_alpha(0)
        text_fg = FG

    # Glyph on the left (square axes, ~25% of width).
    ax_glyph = fig.add_axes([0.02, 0.05, 0.26, 0.9])
    draw_glyph(ax_glyph)
    if bg is not None:
        ax_glyph.set_facecolor(bg)

    # Text area on the right.
    ax_text = fig.add_axes([0.30, 0.05, 0.68, 0.9])
    ax_text.axis("off")
    ax_text.set_xlim(0, 1)
    ax_text.set_ylim(0, 1)
    if bg is not None:
        ax_text.set_facecolor(bg)

    # Wordmark.
    ax_text.text(
        0.0, 0.72, WORDMARK,
        fontsize=82, fontweight="bold", color=text_fg,
        family="DejaVu Sans", va="center", ha="left",
    )

    # Expansion: lay out segment by segment so the four capitals can be
    # rendered in the accent color while preserving correct kerning approx.
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    x_cursor_disp = None  # in display coords, established after first segment

    base_y_axes = 0.22
    for i, (segment, highlight) in enumerate(EXPANSION):
        kwargs = dict(
            fontsize=32,
            fontweight="bold" if highlight else "regular",
            color=ACCENT if highlight else text_fg,
            family="DejaVu Sans",
            va="center", ha="left",
        )
        if i == 0:
            t = ax_text.text(0.0, base_y_axes, segment, **kwargs)
        else:
            # Place at the current display-space cursor, converted to axes coords.
            inv = ax_text.transAxes.inverted()
            x_axes, _ = inv.transform((x_cursor_disp, 0))
            t = ax_text.text(x_axes, base_y_axes, segment, **kwargs)
        # Update cursor: right edge of this text's window extent in display coords.
        bb: Bbox = t.get_window_extent(renderer=renderer)
        x_cursor_disp = bb.x1

    save_kwargs = {"bbox_inches": "tight", "pad_inches": 0.15}
    if bg is None:
        save_kwargs["transparent"] = True
    else:
        save_kwargs["facecolor"] = bg
    save_kwargs["dpi"] = dpi
    fig.savefig(path, **save_kwargs)
    plt.close(fig)


def main() -> None:
    render_banner(HERE / "banner.svg")
    render_banner(HERE / "banner.png", dpi=300)
    render_banner(HERE / "banner-dark.png", bg="#0b1220", dpi=200)
    for name in ("banner.svg", "banner.png", "banner-dark.png"):
        print(f"wrote: {HERE / name}")


if __name__ == "__main__":
    main()
