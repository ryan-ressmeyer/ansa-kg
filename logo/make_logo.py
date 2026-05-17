# /// script
# requires-python = ">=3.11"
# dependencies = ["matplotlib", "numpy"]
# ///
"""Render the ansa logo: two hubs (4 spokes left, 3 spokes right) joined by a
thicker anastomotic edge, with a slight clockwise tilt between the hubs."""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle

HERE = Path(__file__).parent

# Style
FG = "#1f2933"          # nodes + spokes
OUTLINE = "#f5f1e8"     # warm off-white halo (visible on dark bg)
ACCENT = "#d97706"      # anastomotic edge (amber)
BG = "none"             # transparent
HUB_R = 0.21
LEAF_R = 0.11
SPOKE_LW = 3.2
ANAST_LW = 8.5
OUTLINE_LW = 1.8        # node stroke width
SPOKE_HALO_LW = 6.0     # halo behind spokes
ANAST_HALO_LW = 11.6    # halo behind anastomotic edge


def rotate(p: tuple[float, float], theta: float) -> tuple[float, float]:
    c, s = math.cos(theta), math.sin(theta)
    return (c * p[0] - s * p[1], s * p[0] + c * p[1])


def spoke_endpoints(
    hub: tuple[float, float],
    n: int,
    angle_center: float,
    spread: float,
    length: float,
    seed: int,
) -> list[tuple[float, float]]:
    """n endpoints fanned around angle_center within +/- spread, jittered for
    a near-uniform but non-regular feel."""
    rng = np.random.default_rng(seed)
    # Start from evenly spaced angles, then jitter each by up to half a slot.
    slots = np.linspace(-spread, spread, n)
    slot_width = (2 * spread) / max(n - 1, 1)
    jitter = rng.uniform(-0.35, 0.35, size=n) * slot_width
    angles = slots + jitter
    # Slight length variation so it doesn't look like a wheel.
    lengths = length * rng.uniform(0.92, 1.08, size=n)
    out = []
    for a, L in zip(angles, lengths):
        out.append((hub[0] + L * math.cos(angle_center + a),
                    hub[1] + L * math.sin(angle_center + a)))
    return out


def draw(ax: plt.Axes) -> None:
    ax.set_aspect("equal")
    ax.axis("off")

    # Tilt: rotate the whole figure ~15deg clockwise around the midpoint.
    tilt = math.radians(-15)

    # Hubs along a horizontal axis pre-tilt, then rotate.
    left_raw = (-0.38, 0.0)
    right_raw = (0.38, 0.0)
    left = rotate(left_raw, tilt)
    right = rotate(right_raw, tilt)

    # Spokes fan outward from each hub (left hub points left, right points right).
    left_leaves_raw = spoke_endpoints(
        hub=left_raw, n=4, angle_center=math.pi,
        spread=math.radians(70), length=0.75, seed=7,
    )
    right_leaves_raw = spoke_endpoints(
        hub=right_raw, n=3, angle_center=0.0,
        spread=math.radians(65), length=0.75, seed=3,
    )
    left_leaves = [rotate(p, tilt) for p in left_leaves_raw]
    right_leaves = [rotate(p, tilt) for p in right_leaves_raw]

    # Halos behind spokes (drawn first, slightly wider).
    for leaf in left_leaves:
        ax.plot([left[0], leaf[0]], [left[1], leaf[1]],
                color=OUTLINE, lw=SPOKE_HALO_LW, solid_capstyle="round", zorder=0)
    for leaf in right_leaves:
        ax.plot([right[0], leaf[0]], [right[1], leaf[1]],
                color=OUTLINE, lw=SPOKE_HALO_LW, solid_capstyle="round", zorder=0)
    # Halo behind anastomotic edge.
    ax.plot([left[0], right[0]], [left[1], right[1]],
            color=OUTLINE, lw=ANAST_HALO_LW, solid_capstyle="round", zorder=0)

    # Spokes.
    for leaf in left_leaves:
        ax.plot([left[0], leaf[0]], [left[1], leaf[1]],
                color=FG, lw=SPOKE_LW, solid_capstyle="round", zorder=1)
    for leaf in right_leaves:
        ax.plot([right[0], leaf[0]], [right[1], leaf[1]],
                color=FG, lw=SPOKE_LW, solid_capstyle="round", zorder=1)

    # Anastomotic edge.
    ax.plot([left[0], right[0]], [left[1], right[1]],
            color=ACCENT, lw=ANAST_LW, solid_capstyle="round", zorder=2)

    # Leaves (with outline).
    for leaf in left_leaves + right_leaves:
        ax.add_patch(Circle(leaf, LEAF_R, facecolor=FG,
                            edgecolor=OUTLINE, linewidth=OUTLINE_LW, zorder=3))

    # Hubs (drawn last so the anastomotic edge tucks under them).
    for hub in (left, right):
        ax.add_patch(Circle(hub, HUB_R, facecolor=FG,
                            edgecolor=OUTLINE, linewidth=OUTLINE_LW, zorder=4))

    # Bounds with a little margin.
    ax.set_xlim(-1.5, 1.5)
    ax.set_ylim(-1.0, 1.0)


def render(path: Path, size_px: int | None = None, dpi: int = 300,
           square: bool = False, bg: str | None = None) -> None:
    if square:
        fig, ax = plt.subplots(figsize=(4, 4))
        ax.set_xlim(-1.2, 1.2)
        ax.set_ylim(-1.2, 1.2)
    else:
        fig, ax = plt.subplots(figsize=(6, 4))
    draw(ax)
    if square:
        ax.set_xlim(-1.2, 1.2)
        ax.set_ylim(-1.2, 1.2)
    if bg is None:
        fig.patch.set_alpha(0)
        save_kwargs = {"transparent": True, "bbox_inches": "tight", "pad_inches": 0.05}
    else:
        fig.patch.set_facecolor(bg)
        ax.set_facecolor(bg)
        save_kwargs = {"facecolor": bg, "bbox_inches": "tight", "pad_inches": 0.1}
    if size_px is not None:
        # Force exact pixel size by setting dpi against the figure inches.
        fig_w_in = fig.get_size_inches()[0]
        save_kwargs["dpi"] = size_px / fig_w_in
    else:
        save_kwargs["dpi"] = dpi
    fig.savefig(path, **save_kwargs)
    plt.close(fig)


def main() -> None:
    HERE.mkdir(exist_ok=True)
    render(HERE / "ansa-logo.svg")
    render(HERE / "ansa-logo.png", dpi=400)
    render(HERE / "favicon.png", size_px=256, square=True)
    # Dark-bg preview to verify the halo (not for distribution).
    render(HERE / "preview-dark.png", dpi=200, bg="#0b1220")
    print(f"wrote: {HERE / 'ansa-logo.svg'}")
    print(f"wrote: {HERE / 'ansa-logo.png'}")
    print(f"wrote: {HERE / 'favicon.png'}")


if __name__ == "__main__":
    main()
