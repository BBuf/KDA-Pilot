"""Exercise the pre-timing correctness gate with CPU tensors."""

import json
from pathlib import Path
import sys

import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench_harness


@pytest.mark.parametrize("candidate,verdict", [
    ("OPS = {'example': lambda x, scale=1: x * scale}\n"
     "RECONSTRUCT = {'example': lambda kwargs: dict(kwargs, scale=2)}", False),
    ("OPS = {'example': lambda x: None}", None),
])
def test_only_time_a_checked_candidate(tmp_path, monkeypatch, candidate, verdict):
    for arm, source in (("baseline", "OPS = {'example': lambda x: x}"), ("solution", candidate)):
        directory = tmp_path / arm
        directory.mkdir()
        (directory / "entry.py").write_text(source)
    row = {"row_id": "row", "group": "cpu", "real_calls": 1, "args": {}}
    workloads = tmp_path / "workloads.json"
    workloads.write_text(json.dumps({"ops": [{"op": "example", "rows": [row]}]}))
    report = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["bench_harness", str(tmp_path), "--workloads",
                                     str(workloads), "--json", str(report)])
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda _: "CPU fixture")
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: None)
    monkeypatch.setattr(bench_harness, "build_inputs", lambda *_: {
        "kwargs": {"x": torch.ones(2)}, "source": {"x": "real"}, "payload": {}})
    monkeypatch.setattr(bench_harness, "interleaved", lambda *_a, **_k: pytest.fail("timed a bad result"))
    bench_harness.main()
    measured, = json.loads(report.read_text())["rows"]
    assert measured["correct"] is verdict
    assert "speedup" not in measured
