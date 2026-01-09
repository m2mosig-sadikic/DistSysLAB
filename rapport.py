#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import re
import csv
import time
import json
import signal
import tempfile
import subprocess
import selectors
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
import matplotlib.pyplot as plt

DELIVER_RE_ANY = re.compile(r"\[Process\s+(\d+)\]\s+DELIVERED\s+(.+?)\s*$")

@dataclass
class RunResult:
    n: int
    x: Optional[int]
    scenario: str
    delivered_by_pid: Dict[int, List[str]]  # store ALL deliveries per pid
    global_distinct_values: List[str]
    all_pids_delivered_at_least_once: bool
    any_pid_delivered_multiple: bool
    split_between_processes_on_first_delivery: bool
    timed_out: bool


# FS helpers
def ensure_out_dir(root: Path) -> Path:
    out_dir = root / "results"
    out_dir.mkdir(exist_ok=True)
    return out_dir


def write_csv(path: Path, rows: List[Dict[str, object]], fieldnames: List[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def cleanup_logs(lab_dir: Path) -> None:
    for log in lab_dir.glob("log*.txt"):
        try:
            log.unlink()
        except Exception:
            pass
    lat = lab_dir / "latency.txt"
    if lat.exists():
        try:
            lat.unlink()
        except Exception:
            pass


# Process runner (fault/byz)
def kill_process_tree(procs: List[subprocess.Popen]) -> None:
    for p in procs:
        if p.poll() is None:
            try:
                p.send_signal(signal.SIGTERM)
            except Exception:
                pass
    time.sleep(0.15)
    for p in procs:
        if p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass


def find_process_command(lab_dir: Path) -> List[str]:
    p_exec = lab_dir / "process"
    p_py = lab_dir / "process.py"
    if p_exec.exists() and os.access(p_exec, os.X_OK):
        return ["./process"]
    if p_py.exists():
        return ["python3", "process.py"]
    raise FileNotFoundError(f"Neither {p_exec} executable nor {p_py} found.")


def summarize_deliveries(n: int, delivered_by_pid: Dict[int, List[str]]):
    global_vals = sorted({v for vals in delivered_by_pid.values() for v in vals})
    all_once = all(pid in delivered_by_pid and len(delivered_by_pid[pid]) >= 1 for pid in range(n))
    any_multi = any(len(vals) >= 2 for vals in delivered_by_pid.values())

    split_first = False
    if all_once:
        firsts = {delivered_by_pid[pid][0] for pid in range(n)}
        split_first = (len(firsts) >= 2)

    return global_vals, all_once, any_multi, split_first


def run_one_case_spawn_processes(
    lab_dir: Path,
    n: int,
    test_lines: List[str],
    scenario: str,
    x: Optional[int],
    timeout_s: float,
) -> RunResult:

    cmd_base = find_process_command(lab_dir)

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        test_file = td_path / "test_generated.txt"
        test_file.write_text("\n".join(test_lines).strip() + "\n", encoding="utf-8")

        procs: List[subprocess.Popen] = []
        delivered_by_pid: Dict[int, List[str]] = {}

        sel = selectors.DefaultSelector()

        try:
            for pid in range(n):
                p = subprocess.Popen(
                    cmd_base + [str(pid), str(test_file)],
                    cwd=str(lab_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
                procs.append(p)
                if p.stdout:
                    sel.register(p.stdout, selectors.EVENT_READ, data=pid)

            deadline = time.perf_counter() + timeout_s

            while time.perf_counter() < deadline:
                events = sel.select(timeout=0.05)

                for key, _ in events:
                    f = key.fileobj
                    try:
                        line = f.readline()
                    except Exception:
                        line = ""

                    if not line:
                        try:
                            sel.unregister(f)
                        except Exception:
                            pass
                        continue

                    m = DELIVER_RE_ANY.search(line.strip())
                    if m:
                        got_pid = int(m.group(1))
                        msg = m.group(2).strip()
                        delivered_by_pid.setdefault(got_pid, []).append(msg)

                # early stop if everyone delivered at least once and all processes exited
                all_once = all(pid in delivered_by_pid and delivered_by_pid[pid] for pid in range(n))
                if all_once and all(p.poll() is not None for p in procs):
                    break

            timed_out = not all(pid in delivered_by_pid and delivered_by_pid[pid] for pid in range(n))

        finally:
            try:
                for p in procs:
                    if p.stdout:
                        try:
                            sel.unregister(p.stdout)
                        except Exception:
                            pass
                sel.close()
            except Exception:
                pass

            kill_process_tree(procs)

    global_vals, all_once, any_multi, split_first = summarize_deliveries(n, delivered_by_pid)

    return RunResult(
        n=n,
        x=x,
        scenario=scenario,
        delivered_by_pid=delivered_by_pid,
        global_distinct_values=global_vals,
        all_pids_delivered_at_least_once=all_once,
        any_pid_delivered_multiple=any_multi,
        split_between_processes_on_first_delivery=split_first,
        timed_out=timed_out,
    )


# Performance via run.pl + latency.txt
def generate_test_file(lab_dir: Path, rel_path: Path, lines: List[str]) -> None:
    p = lab_dir / rel_path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def read_latency_txt_first_ms(lab_dir: Path) -> Optional[float]:
    p = lab_dir / "latency.txt"
    if not p.exists():
        return None
    try:
        txt = p.read_text(encoding="utf-8").strip()
        if not txt:
            return None
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        if lines and lines[0].lower().startswith("msg") and "latency" in lines[0].lower():
            for l in lines[1:]:
                parts = [x.strip() for x in l.split(",")]
                if len(parts) >= 2:
                    return float(parts[1])
            return None
        return float(lines[0])
    except Exception:
        return None


def measure_perf_with_runpl(lab_dir: Path, n: int, runs: int = 3, timeout_s: float = 12.0) -> Dict[str, object]:
    rel = Path("tests") / f"perf_test_n{n}.txt"
    generate_test_file(lab_dir, rel, [str(n), f"BCAST 1 {n}"])

    latencies: List[float] = []
    sources: List[str] = []
    cwd0 = Path.cwd()

    for _ in range(runs):
        try:
            os.chdir(lab_dir)
            cleanup_logs(Path("."))

            t0 = time.perf_counter()
            result = subprocess.run(["perl", "run.pl", str(rel)], capture_output=True, text=True, timeout=timeout_s)
            t1 = time.perf_counter()

            if "All processes delivered" not in result.stdout:
                continue

            lat = read_latency_txt_first_ms(Path("."))
            if lat is not None:
                latencies.append(lat)
                sources.append("latency.txt")
            else:
                latencies.append((t1 - t0) * 1000.0)
                sources.append("wall_clock_runpl")
        except subprocess.TimeoutExpired:
            continue
        finally:
            os.chdir(cwd0)

    try:
        (lab_dir / rel).unlink()
    except Exception:
        pass

    if not latencies:
        return {"mean_ms": None, "std_ms": None, "runs_ok": 0, "runs_total": runs, "source": None}

    return {
        "mean_ms": float(np.mean(latencies)),
        "std_ms": float(np.std(latencies)),
        "runs_ok": len(latencies),
        "runs_total": runs,
        "source": ",".join(sorted(set(sources))),
    }


# Graphes
def plot_perf(perf_rows: List[Dict[str, object]], out_dir: Path) -> None:
    raft = [(r["n"], r["mean_ms"], r["std_ms"]) for r in perf_rows if r["algo"] == "raft" and r["mean_ms"] is not None]
    bracha = [(r["n"], r["mean_ms"], r["std_ms"]) for r in perf_rows if r["algo"] == "bracha" and r["mean_ms"] is not None]
    raft.sort()
    bracha.sort()

    plt.figure(figsize=(11, 5.5))
    if raft:
        plt.errorbar([x for x, _, _ in raft], [m for _, m, _ in raft], yerr=[s for _, _, s in raft],
                     marker="o", capsize=4, linewidth=2, label="Raft (Lab02)")
    if bracha:
        plt.errorbar([x for x, _, _ in bracha], [m for _, m, _ in bracha], yerr=[s for _, _, s in bracha],
                     marker="s", capsize=4, linewidth=2, label="Bracha/Bachar (Lab03)")

    plt.xlabel("N (number of processes)")
    plt.ylabel("Latency (ms)")
    plt.title("Performance: latency vs N (BCAST 1 N)")
    plt.grid(True, alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_dir / "performance_latency.png", dpi=200)
    plt.close()


def plot_min_x(minx_rows: List[Dict[str, object]], out_png: Path, title: str) -> None:
    algos = sorted(set(r["algo"] for r in minx_rows))
    plt.figure(figsize=(7, 5))
    for algo in algos:
        pts = [(int(r["n"]), int(r["min_x"])) for r in minx_rows if r["algo"] == algo and r["min_x"] is not None]
        pts.sort()
        if pts:
            plt.plot([n for n, _ in pts], [x for _, x in pts], marker="o", label=algo)
    plt.xlabel("N")
    plt.ylabel("Minimum X")
    plt.title(title)
    plt.grid(True, alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_png, dpi=200)
    plt.close()


def plot_byzantine_summary(rows_byz: List[Dict[str, object]], out_png: Path) -> None:
    # collect Ns
    ns = sorted({int(r["n"]) for r in rows_byz})
    raft_multi = []
    bracha_nodeliver = []

    for n in ns:
        raft_cases = [r for r in rows_byz if r["algo"] == "raft" and int(r["n"]) == n]
        bracha_cases = [r for r in rows_byz if r["algo"] == "bracha" and int(r["n"]) == n]

        if raft_cases:
            raft_multi.append(sum(1 for r in raft_cases if r["any_pid_delivered_multiple"]) / len(raft_cases))
        else:
            raft_multi.append(0.0)

        if bracha_cases:
            bracha_nodeliver.append(sum(1 for r in bracha_cases if not r["all_delivered_at_least_once"]) / len(bracha_cases))
        else:
            bracha_nodeliver.append(0.0)

    x = np.arange(len(ns))
    width = 0.38

    plt.figure(figsize=(10, 4.5))
    plt.bar(x - width/2, raft_multi, width, label="Raft: P(multi-delivery)")
    plt.bar(x + width/2, bracha_nodeliver, width, label="Bracha: P(no/partial delivery)")

    plt.xticks(x, [str(n) for n in ns])
    plt.ylim(0.0, 1.0)
    plt.xlabel("N")
    plt.ylabel("Fraction of X cases")
    plt.title("Byzantine leader split summary (single-run sweep)")
    plt.grid(True, axis="y", alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_png, dpi=200)
    plt.close()

def main() -> int:
    root = Path(__file__).resolve().parent
    lab02 = root / "Lab02"
    lab03 = root / "Lab03"
    if not lab02.exists() or not lab03.exists():
        print("ERROR: expected Lab02/ and Lab03/ next to this script.")
        return 2

    out_dir = ensure_out_dir(root)

    # Performance
    print("PERFORMANCE")

    n_values = list(range(4, 21, 2)) + list(range(25, 101, 5))
    perf_rows: List[Dict[str, object]] = []

    for n in n_values:
        print(f"Testing N={n}...", end=" ", flush=True)
        raft = measure_perf_with_runpl(lab02, n, runs=3, timeout_s=12.0)
        bracha = measure_perf_with_runpl(lab03, n, runs=3, timeout_s=12.0)
        perf_rows.append({"algo": "raft", "n": n, **raft})
        perf_rows.append({"algo": "bracha", "n": n, **bracha})

        rtxt = f"RAFT {raft['mean_ms']:.2f}ms" if raft["mean_ms"] is not None else "RAFT TIMEOUT"
        btxt = f"BRACHA {bracha['mean_ms']:.2f}ms" if bracha["mean_ms"] is not None else "BRACHA TIMEOUT"
        print(f"{rtxt} | {btxt}")

    (out_dir / "performance.json").write_text(json.dumps(perf_rows, indent=2), encoding="utf-8")
    write_csv(out_dir / "performance.csv", perf_rows, ["algo", "n", "mean_ms", "std_ms", "runs_ok", "runs_total", "source"])
    plot_perf(perf_rows, out_dir)

    # Fault tolerance
    print("FAULT TOLERANCE: min X for 'BCAST 1 X' to deliver (all processes deliver at least once)")

    Ns_fault = [4, 7, 10]
    minx_rows: List[Dict[str, object]] = []

    for algo_name, lab in [("raft", lab02), ("bracha", lab03)]:
        for n in Ns_fault:
            min_x = None
            for x in range(1, n + 1):
                test = [str(n), f"BCAST 1 {x}"]
                rr = run_one_case_spawn_processes(lab, n, test, "fault_min_x", x, timeout_s=max(3.0, 0.25 * n))

                if rr.all_pids_delivered_at_least_once and len(rr.global_distinct_values) >= 1:
                    min_x = x
                    break

                time.sleep(0.05)

            minx_rows.append({"algo": algo_name, "n": n, "min_x": min_x})
            print(f"{algo_name} N={n} => minX={min_x}")

    write_csv(out_dir / "fault_min_x.csv", minx_rows, ["algo", "n", "min_x"])
    plot_min_x(minx_rows, out_dir / "fault_min_x.png", "Fault tolerance: minimum X for BCAST 1 X to deliver")

    # Byzantine
    print("\n" + "=" * 60)
    print("BYZANTINE (leader split): detect multi-delivery vs split-between-processes")
    print("=" * 60)

    Ns_byz = [3, 4, 7, 10]
    rows_byz: List[Dict[str, object]] = []

    for algo_name, lab in [("raft", lab02), ("bracha", lab03)]:
        for n in Ns_byz:
            for x in range(1, n):
                test = [str(n), f"BCAST 1 {x}", f"BCAST 2 {n-x}"]
                rr = run_one_case_spawn_processes(lab, n, test, "byz_leader_split", x, timeout_s=max(3.0, 0.30 * n))

                rows_byz.append({
                    "algo": algo_name,
                    "n": n,
                    "x": x,
                    "all_delivered_at_least_once": rr.all_pids_delivered_at_least_once,
                    "any_pid_delivered_multiple": rr.any_pid_delivered_multiple,
                    "split_first_delivery_between_pids": rr.split_between_processes_on_first_delivery,
                    "global_distinct_values": ",".join(rr.global_distinct_values),
                    "timed_out": rr.timed_out,
                })

                print(f"{algo_name} N={n} X={x} "
                      f"all_once={rr.all_pids_delivered_at_least_once} "
                      f"multi={rr.any_pid_delivered_multiple} "
                      f"split_first={rr.split_between_processes_on_first_delivery} "
                      f"global_vals={rr.global_distinct_values}")

    write_csv(out_dir / "byzantine_detailed.csv", rows_byz, [
        "algo", "n", "x",
        "all_delivered_at_least_once",
        "any_pid_delivered_multiple",
        "split_first_delivery_between_pids",
        "global_distinct_values",
        "timed_out"
    ])

    plot_byzantine_summary(rows_byz, out_dir / "byzantine_summary.png")
    print(f"Results in: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
