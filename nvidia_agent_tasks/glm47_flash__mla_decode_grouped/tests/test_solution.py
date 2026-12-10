"""Correctness gate for a candidate kernel in `glm47_flash__mla_decode_grouped`.

    python glm47_flash__mla_decode_grouped/tests/test_solution.py        # or: pytest glm47_flash__mla_decode_grouped/tests

Skips cleanly when `solution/entry.py` does not exist yet, so it is safe to run on a
fresh checkout. When a candidate is present it runs **every workload row** through the
gate this task declares in `config.json` (`tolerance`) and fails on the first row that
does not hold. No timing here - that is `tools/bench_harness.py`.
"""

import json
import os
import sys
from types import SimpleNamespace

TASK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TASK)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gates          # noqa: E402
import workload       # noqa: E402

MODE = json.load(open(os.path.join(TASK, "config.json")))["correctness"].get("mode", "tolerance")


def _entry(kind):
    import importlib.util
    p = os.path.join(TASK, kind, "entry.py")
    if not os.path.exists(p):
        return None
    spec = importlib.util.spec_from_file_location("%s_entry_%s" % (os.path.basename(TASK), kind), p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _inputs(mod, op, original, baseline):
    kwargs = workload.clone_kwargs(original)
    fix = getattr(mod, "RECONSTRUCT", {}).get(op)
    if fix is None:
        fix = getattr(baseline, "RECONSTRUCT", {}).get(op)
    return fix(kwargs) if fix else kwargs


def test_optional_reconstruction():
    baseline = SimpleNamespace(RECONSTRUCT={"mla": lambda kw: dict(kw, src="baseline")})
    candidate = SimpleNamespace(RECONSTRUCT={"mla": lambda kw: dict(kw, src="candidate")})
    assert _inputs(SimpleNamespace(), "mla", {}, baseline)["src"] == "baseline"
    assert _inputs(candidate, "mla", {}, baseline)["src"] == "candidate"


def _call(mod, op, kwargs):
    # The production call writes to o. Poisoning it detects a kernel which
    # skips a store even if the recorded output already contains the answer.
    kwargs["o"].fill_(float("nan"))
    mod.OPS[op](**kwargs)
    return kwargs["o"]


def test_candidate_matches_baseline():
    sol = _entry("solution")
    if sol is None:
        print("no solution/entry.py yet - nothing to check")
        return
    base = _entry("baseline")
    checked = 0
    for op, row in workload.iter_rows(TASK):
        kwargs = workload.build_inputs(TASK, row)["kwargs"]
        base_inputs = _inputs(base, op, kwargs, baseline=base)
        trust, detail = gates.reference_is_trustworthy(
            lambda **snapshot: _call(base, op, snapshot), base_inputs, op)
        assert trust, "%s: %s" % (row["row_id"], detail)
        baseline_output = _call(base, op, base_inputs)
        candidate_output = _call(sol, op, _inputs(sol, op, kwargs, baseline=base))
        ok, detail = gates.compare(MODE, baseline_output, candidate_output, op=op)
        assert ok is True, "%s (%s): %s" % (row["row_id"], row["group"], detail)
        checked += 1
    assert checked, "no grouped-MLA workloads were checked"
    print("rows checked:", checked)


def test_chained_state_gate():
    """The gate that per-row comparison cannot replace, where this task has a chain."""
    sol = _entry("solution")
    if sol is None:
        print("no solution/entry.py yet - nothing to check")
        return
    base = _entry("baseline")
    found = 0
    for chain_dir, steps, static in workload.chains(TASK):
        ops = [o for o in getattr(sol, "OPS", {})]
        if not ops:
            return
        op = ops[0]
        for cand in ops:
            if cand.split("__")[-1][:6] in os.path.basename(chain_dir):
                op = cand
        res = gates.replay_chain(chain_dir, steps, static,
                                 lambda **kw: _call(sol, op, _inputs(sol, op, kw, baseline=base)))
        ok, detail = gates.chained_verdict(res, op=op)
        found += 1
        print("%s -> %s" % (os.path.basename(chain_dir), detail))
        assert ok, "%s: %s" % (chain_dir, detail)
    if not found:
        print("this task ships no state chain")


if __name__ == "__main__":
    for fn in (test_candidate_matches_baseline, test_chained_state_gate):
        fn()
        print("ok:", fn.__name__)
