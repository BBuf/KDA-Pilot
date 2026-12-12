"""Replay the grouped-MLA comparison from JSON using only the standard library."""

import argparse
import json
import math
from pathlib import Path
import re
from statistics import geometric_mean, mean, median


def read(path):
    return json.loads(path.read_text())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def summarize_micro(path):
    report = read(path)
    check(report["task"] == "glm47_flash__mla_decode_grouped", "wrong task")
    check((report["timer"], report["l2"]) == ("graph", "cold"), "wrong timing regime")
    seen, speedups = set(), []
    for row in report["rows"]:
        key = row["row_id"]
        check(key not in seen, f"duplicate workload {key}")
        seen.add(key)
        check(row["correct"] is True and not row.get("unstable"), f"{key}: failed gate")
        for arm in ("baseline", "candidate"):
            samples = row[f"{arm}_trials"]
            check(len(samples) == 7 and all(math.isfinite(t) and t > 0 for t in samples),
                  f"{key}: invalid {arm} trials")
            check(median(samples) == row[f"{arm}_us"], f"{key}: {arm} median drift")
        # Times are exported to 0.001 us. Bound the ratio using both rounding intervals.
        base, cand = row["baseline_us"], row["candidate_us"]
        lo, hi = (base - 0.0005) / (cand + 0.0005), (base + 0.0005) / (cand - 0.0005)
        check(lo - .00005 <= row["speedup"] <= hi + .00005, f"{key}: speedup drift")
        speedups.append(row["speedup"])
    expected = {f"triton_decode_attention_grouped#{i:02d}" for i in range(15)}
    check(seen == expected, "expected all 15 grouped MLA shapes")
    geo = geometric_mean(speedups)
    check(round(geo, 4) == report["geomean_speedup"], "geometric mean drift")
    print(f"Micro: {len(seen)} shapes, geometric mean {geo:.4f}x")


def load_trials(path):
    report = read(path)
    probes = report["probes"]
    check(len(probes) == 3 and all(len(p) == 16 for p in probes), f"{path}: probe count")
    rows = {}
    for row in report["trials"]:
        key = row["input_length"], row["seed"]
        check(key not in rows, f"{path}: duplicate {key}")
        check((row["prompts"], row["output_length"], row["concurrency"]) == (64, 128, 16),
              f"{path}: changed serving workload")
        elapsed = row["elapsed_s"]
        check(math.isfinite(elapsed) and elapsed > 0, f"{path}: invalid wall time")
        rate = row["prompts"] * row["output_length"] / elapsed
        check(math.isclose(rate, row["output_tok_s"]), f"{path}: inconsistent token rate")
        check(re.fullmatch("[0-9a-f]{64}", row["output_hash"]), f"{path}: invalid digest")
        rows[key] = (rate, row["output_hash"])
    check(set(rows) == {(n, s) for n in (1, 1024) for s in (1001, 1002, 1003)},
          f"{path}: need both input lengths and all paired seeds")
    return probes, rows


def summarize_serving(directory):
    first_probe_set = None
    runs = {}
    for order in ("forward", "reverse"):
        for arm in ("baseline", "candidate"):
            if (directory / order).is_dir():
                path = directory / order / f"{arm}.json"
            else:
                path = directory / f"{arm}{'-reverse' if order == 'reverse' else ''}.json"
            probes, runs[order, arm] = load_trials(path)
            if first_probe_set is None:
                first_probe_set = probes
            check(probes == first_probe_set, f"{path}: greedy probes differ")
    print("Input  Order     Seed   Native tok/s  Candidate tok/s   Change   Digest equal")
    for n in (1, 1024):
        base, candidate = [], []
        for order in ("forward", "reverse"):
            for seed in (1001, 1002, 1003):
                rate_b, hash_b = runs[order, "baseline"][n, seed]
                rate_c, hash_c = runs[order, "candidate"][n, seed]
                base.append(rate_b)
                candidate.append(rate_c)
                print(f"{n:5d}  {order:8} {seed} {rate_b:14.2f} {rate_c:16.2f}"
                      f" {rate_c/rate_b - 1:+8.2%}   {hash_b == hash_c}")
        delta = mean(candidate) / mean(base) - 1
        print(f"Ratio of means: {mean(base):.2f} -> {mean(candidate):.2f} tok/s ({delta:+.2%})")
        for arm in ("baseline", "candidate"):
            matched = sum(runs["forward", arm][n, seed][1] == runs["reverse", arm][n, seed][1]
                          for seed in (1001, 1002, 1003))
            print(f"{arm} repeated batch digests matched: {matched}/3")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", default=Path(__file__).with_name("results"))
    args = parser.parse_args()
    summarize_micro(args.results / "micro.json")
    summarize_serving(args.results)
