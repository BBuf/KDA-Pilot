"""Run the two-PR replay against the task's frozen grouped-MLA baseline."""

import argparse
import hashlib
import importlib.util
import json
import runpy
from pathlib import Path
import sys
from unittest.mock import patch

import torch

TASK = Path(__file__).resolve().parents[2]
TOOLS = TASK.parent / "tools"
SUBMISSION_SHA256 = "f53af3db40661613040a76e73a4600935e4c968d7b860c2cd4d8902fffc9952b"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    candidate = TASK / "solution/entry.py"
    if hashlib.sha256(candidate.read_bytes()).hexdigest() != SUBMISSION_SHA256:
        parser.error("solution/entry.py differs from the reviewed PR blob")

    # The snapshot imports shared utilities from the installed SGLang. Only
    # this process resolves the grouped decode module to the captured source.
    module = "sglang.kernels.ops.attention.decode_attention"
    source = TASK / "baseline/kernels/ops/attention/decode_attention.py"
    spec = importlib.util.spec_from_file_location(module, source)
    snapshot = importlib.util.module_from_spec(spec)
    sys.modules[module] = snapshot
    spec.loader.exec_module(snapshot)

    torch.manual_seed(1210)
    runpy.run_path(str(TASK / "tests/test_solution.py"), run_name="__main__")
    torch.manual_seed(1210)
    sys.path.insert(0, str(TOOLS))
    import bench_harness

    sys.argv = ["bench_harness", str(TASK), "--timer", "graph", "--l2", "cold",
                "--trials", "7", "--iters", "200", "--json", str(args.output)]
    capture = bench_harness._capture

    def require_graph(fn, kwargs):
        graph = capture(fn, kwargs)
        if graph is None:
            raise RuntimeError("this replay requires a CUDA graph on both arms")
        return graph

    with patch.object(bench_harness, "_capture", require_graph):
        bench_harness.main()
    rows = json.loads(args.output.read_text())["rows"]
    if len(rows) != 15 or not all(row.get("correct") is True and row.get("speedup") for row in rows):
        raise SystemExit("Expected output-checked timings for all 15 workloads")


if __name__ == "__main__":
    main()
