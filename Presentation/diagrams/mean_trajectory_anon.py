"""Anonymised copy of PreliminaryData/Average_4_participants/mean_com_trajectory
for the slides: same figure, but the legend shows naive / non-naive instead of
participant names. The analysis script itself is not modified.

Rebuild: python3 diagrams/mean_trajectory_anon.py   (from Presentation/)
"""
import shutil
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib.axes import Axes

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "PreliminaryData"))
import average_4_participants as avg  # noqa: E402

OUT = HERE.parent / "public" / "images" / "results" / "mean_com_trajectory_4p.png"

# participant name -> legend label, based on the script's line styles
GROUP = {p: ("Naive" if ls == "--" else "Non-naive") for p, ls in avg.PART_LS.items()}

_legend = Axes.legend


def anon_legend(self, *args, **kwargs):
    handles, labels = self.get_legend_handles_labels()
    seen = {}
    for h, lab in zip(handles, labels):
        seen.setdefault(GROUP.get(lab, lab), h)
    return _legend(self, list(seen.values()), list(seen.keys()), **kwargs)


Axes.legend = anon_legend

with tempfile.TemporaryDirectory() as tmp:
    avg.OUT_DIR = Path(tmp)
    trials = avg.load_trials()
    avg.plot_mean_trajectories(trials, avg.block_info(trials))
    shutil.copy(Path(tmp) / "mean_com_trajectory.png", OUT)
print(OUT)
