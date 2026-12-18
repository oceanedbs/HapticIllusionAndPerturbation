"""Schematic of the 4 trial metrics (synthetic CoM path).

Definitions follow PreliminaryData/segment_trials.py:
  - CoM centred at onset (cm), mirrored so the movement goes to +x
  - Final position: y at target validation (last sample)
  - Max forward: max(y, 0)      Max backward: min(y, 0)
  - Path area: sum |y| dx between the path and the straight line y = 0
  - Movement time: time from movement onset to the CoM entering the target
    column (fruit_reached event), before target validation

Rebuild: python3 diagrams/metrics.py   (from Presentation/)
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy.interpolate import make_interp_spline

OUT = Path(__file__).resolve().parent.parent / "public" / "images" / "metrics.svg"

# Synthetic CoM path: forward bump, backward dip near the target, small hook
pts = np.array([(0, 0), (3, 0.9), (6.5, 1.6), (9.5, 0.6), (12, -1.1),
                (13.6, -1.0), (13.3, -0.7)])
t = np.linspace(0, 1, len(pts))
spl = make_interp_spline(t, pts, k=3)
x, y = spl(np.linspace(0, 1, 400)).T

i_fwd, i_bwd = np.argmax(y), np.argmin(y)
PATH, ACC = "#333333", "#e8743b"

DARK = "#a04a1c"

fig, ax = plt.subplots(figsize=(9, 3.8))
ax.axhline(0, color="0.6", ls="--", lw=1)
ax.text(0, -0.3, "onset", ha="center", va="top", fontsize=10, color="0.3")
ax.axvspan(13, 14, color="#5b9bd5", alpha=0.18, lw=0, zorder=0)
ax.text(13.5, 2.05, "target\n(x only)", ha="center", va="top", fontsize=10, color="#3b6fa0")

# Area
ax.fill_between(x, y, 0, color=ACC, alpha=0.25, lw=0)
ax.plot(x, y, color=PATH, lw=2.2, zorder=3)
ax.plot(0, 0, "o", color=PATH, ms=6, zorder=4)
ax.text(3.4, 0.35, "Path deviation area\n" + r"$\int |y|\,dx$", ha="center",
        fontsize=10, color=DARK)

arrow = dict(arrowstyle="->", color=ACC, lw=2, shrinkA=0, shrinkB=0)

# Max forward
ax.annotate("", xy=(x[i_fwd], y[i_fwd]), xytext=(x[i_fwd], 0), arrowprops=arrow)
ax.plot(x[i_fwd], y[i_fwd], "o", color=ACC, ms=7, zorder=5)
ax.text(x[i_fwd] + 0.3, y[i_fwd] + 0.15, "Max forward = max(y)",
        fontsize=10, color=DARK, va="bottom")

# Max backward
ax.annotate("", xy=(x[i_bwd], y[i_bwd]), xytext=(x[i_bwd], 0), arrowprops=arrow)
ax.plot(x[i_bwd], y[i_bwd], "o", color=ACC, ms=7, zorder=5)
ax.text(x[i_bwd] - 0.3, y[i_bwd] - 0.2, "Max backward = min(y)",
        fontsize=10, color=DARK, ha="right", va="top")

# Final position
xf = x[-1] + 2.2
ax.plot([x[-1], xf + 0.2], [y[-1]] * 2, color=ACC, lw=1, ls=":")
ax.annotate("", xy=(xf, y[-1]), xytext=(xf, 0), arrowprops=arrow)
ax.plot(x[-1], y[-1], "X", color=ACC, ms=10, zorder=5)
ax.text(xf, y[-1] - 0.2, "Final position\n= y at target\nvalidation",
        fontsize=10, color=DARK, ha="center", va="top")

# Movement time: onset (t = 0) -> first entry in the target column
i_reach = int(np.argmax(x >= 13))
BLUE = "#3b6fa0"
ax.plot(x[i_reach], y[i_reach], "D", color=BLUE, ms=7, zorder=6)
ax.text(0, 0.25, r"$t_0$", ha="center", fontsize=12, color=BLUE)
ax.text(x[i_reach] + 0.1, y[i_reach] - 0.2, r"$t_{reach}$", ha="left",
        va="top", fontsize=12, color=BLUE)
ax.text(-0.6, -2.25, r"Movement time $= t_{reach} - t_0$  (target entered, before validation)",
        fontsize=10, color=BLUE, va="bottom")

ax.set_xlim(-1, 18)
ax.set_ylim(-2.4, 2.2)
ax.set_xlabel("x: toward target (cm)")
ax.set_ylabel("y: forward (+) / backward (−) (cm)")
for sp in ("top", "right"):
    ax.spines[sp].set_visible(False)

fig.tight_layout()
fig.savefig(OUT, transparent=True)
fig.savefig("/tmp/claude-1000/s/603167200140/scratchpad/metrics.png", dpi=90)
print(OUT)
