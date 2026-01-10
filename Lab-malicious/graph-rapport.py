#!/usr/bin/env python3
import subprocess
import tempfile
import os
from collections import Counter
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, BoundaryNorm

N_MIN = 4
N_MAX = 10               
TIMEOUT_SEC = 20         
REPEATS_PER_POINT = 3  
OUTPUT_PNG = "bracha_step2_heatmap1.png"


def classify_output(text: str) -> str:
    if "All processes delivered the message 1" in text:
        return "DELIVER_1"
    if "All processes delivered the message HACK" in text:
        return "DELIVER_HACK"
    if "Multiple distinct messages delivered" in text:
        return "INCONSISTENT"
    if "Not all processes delivered" in text:
        return "NO_DELIVERY"
    if "No messages delivered" in text:
        return "NO_DELIVERY"
    # Any other error/timeout should count as failure-to-decide here:
    return "NO_DELIVERY"


def run_one(n: int, m: int) -> str:
    """
    Runs one experiment for (n,m). Returns a classification string.
    """
    with tempfile.NamedTemporaryFile(mode="w", delete=False) as tf:
        tf.write(f"{n}\nBCAST 1 {n}\n")
        testfile = tf.name

    try:
        env = os.environ.copy()
        env["MALICIOUS"] = str(m)

        proc = subprocess.run(
            ["./run.pl", testfile],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=TIMEOUT_SEC,
            text=True,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        return classify_output(combined)

    except subprocess.TimeoutExpired:
        return "NO_DELIVERY"
    finally:
        os.unlink(testfile)


def run_point(n: int, m: int) -> str:
    outcomes = [run_one(n, m) for _ in range(REPEATS_PER_POINT)]
    if "INCONSISTENT" in outcomes:
        return "INCONSISTENT"
    return Counter(outcomes).most_common(1)[0][0]


def main():
    ns = list(range(N_MIN, N_MAX + 1))
    max_m = max(ns)
    outcome_to_val = {
        "INCONSISTENT": 0,
        "DELIVER_HACK": 1,
        "NO_DELIVERY": 2,
        "DELIVER_1": 3,
    }

    grid = np.full((len(ns), max_m + 1), np.nan)

    print("Running experiments...")
    for i, n in enumerate(ns):
        for m in range(0, n + 1):
            result = run_point(n, m)
            grid[i, m] = outcome_to_val[result]
            print(f"n={n:2d}, m={m:2d} -> {result}")

    cmap = ListedColormap([
        "purple",   # 0 INCONSISTENT
        "red",      # 1 DELIVER_HACK
        "khaki",    # 2 NO_DELIVERY
        "green",    # 3 DELIVER_1
    ])
    norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], cmap.N)

    plt.figure(figsize=(11, 6))
    im = plt.imshow(grid, aspect="auto", cmap=cmap, norm=norm, interpolation="nearest")

    plt.xticks(range(0, max_m + 1))
    plt.gca().set_xticks(np.arange(-0.5, max_m + 1, 1), minor=True)  
    plt.grid(which="minor", axis="x", color="white", linewidth=1)    
    plt.tick_params(which="minor", bottom=False)

    for i, n in enumerate(ns):
        f = (n - 1) // 3

        # boundary between DELIVER_1 and NO_DELIVERY
        plt.plot([f + 0.5, f + 0.5], [i - 0.5, i + 0.5],
                 color="black", linewidth=2)

        # boundary between NO_DELIVERY and DELIVER_HACK
        plt.plot([n - f - 0.5, n - f - 0.5], [i - 0.5, i + 0.5],
                 color="black", linewidth=2)

    cbar = plt.colorbar(im, ticks=[0, 1, 2, 3])
    cbar.ax.set_yticklabels(["INCONSISTENT", "DELIVER HACK", "NO DELIVERY", "DELIVER 1"])

    plt.xlabel("m = number of malicious processes")
    plt.ylabel("n = number of processes")
    plt.yticks(range(len(ns)), ns)
    plt.title("Bracha RB – Step-2 Echo(HACK) attack outcome (majority over repeats)")

    plt.tight_layout()
    plt.savefig(OUTPUT_PNG, dpi=200)
    print(f"Saved plot to {OUTPUT_PNG}")


if __name__ == "__main__":
    main()