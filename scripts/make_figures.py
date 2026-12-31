"""Draw the README figure by re-running the benchmark: python scripts/make_figures.py (needs matplotlib)."""

import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from vsql.data import build
from vsql.evaluate import LAYERS, evaluate
from vsql.spec import load_all

ROOT = Path(__file__).resolve().parents[1]
BLUE, EMPTY, INK = "#257de0", "#e4e4e4", "#191919"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "bench.duckdb"
        build(db)
        cases = evaluate(db, load_all())["cases"]
    keys = ["runs_without_error", "static"]
    labels = [LAYERS[k] for k in keys]
    plt.rcParams.update({"font.size": 10, "text.color": INK})
    fig, ax = plt.subplots(figsize=(8.5, 7.2))
    for row, case in enumerate(cases[::-1]):
        for col, key in enumerate(keys):
            caught = case[key]
            ax.add_patch(plt.Rectangle((col + 0.04, row + 0.08), 0.92, 0.84,
                                       color=BLUE if caught else EMPTY))
            ax.text(col + 0.5, row + 0.5, "caught" if caught else "missed", ha="center",
                    va="center", color="white" if caught else INK, fontsize=9)
    ax.set_xlim(0, len(keys))
    ax.set_ylim(0, len(cases))
    ax.set_yticks([i + 0.5 for i in range(len(cases))], [c["mutant"] for c in cases[::-1]])
    ax.set_xticks([i + 0.5 for i in range(len(keys))],
                  [f"{label}\n{sum(c[k] for c in cases)}/{len(cases)}"
                   for label, k in zip(labels, keys, strict=True)])
    ax.xaxis.tick_top()
    ax.tick_params(length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.suptitle(f"{len(cases)} planted SQL bugs: what each layer catches", x=0.02, ha="left",
                 fontweight="bold", fontsize=12)
    fig.tight_layout()
    out = ROOT / "docs" / "benchmark.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, facecolor="white")


if __name__ == "__main__":
    main()
