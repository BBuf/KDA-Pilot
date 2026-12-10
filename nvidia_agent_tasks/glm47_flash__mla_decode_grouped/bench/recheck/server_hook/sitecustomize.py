"""Optional hook for the pinned serving experiment; enabled only by KDA_MLA_ARM."""

import importlib.abc
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import sys

MODULE = "sglang.kernels.ops.attention.decode_attention"


def wrap(module):
    from hashlib import sha256

    arm = os.environ["KDA_MLA_ARM"]
    path = Path(__file__).resolve().parents[3] / "solution/entry.py"
    if sha256(path.read_bytes()).hexdigest() != "f53af3db40661613040a76e73a4600935e4c968d7b860c2cd4d8902fffc9952b":
        raise RuntimeError("unexpected candidate source")
    spec = importlib.util.spec_from_file_location("kda_grouped_mla_submission", path)
    candidate = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = candidate
    spec.loader.exec_module(candidate)
    original = module.decode_attention_fwd_grouped
    seen = set()

    def measured(*args, **kwargs):
        # Pinned SGLang passes 12 positional tensors/scalars and keyword-only options.
        # The GPU's uneven_batch hint only rotates the native grid on HIP.
        supported = (len(args) == 12 and kwargs.get("aux_tensors") is None
                     and kwargs.get("lse_out") is None and kwargs.get("gate_sink") is None
                     and not kwargs.get("stop_at_request_splits")
                     and candidate._fast_path_ok(args[0], args[1], args[2], args[3],
                                                 args[6], args[7], kwargs))
        key = (supported, tuple(args[0].shape))
        if key not in seen:
            seen.add(key)
            print(f"KDA_MLA arm={arm} eligible={supported} q={key[1]}", file=sys.stderr, flush=True)
        if arm == "candidate" and supported:
            # Production supplies no candidate-only launch hints. RECONSTRUCT
            # repairs offline payloads and must never touch live KV metadata.
            return candidate._run(*args, **kwargs)
        return original(*args, **kwargs)

    module.decode_attention_fwd_grouped = measured


class GroupedMLAImport(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname != MODULE:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        original_exec = spec.loader.exec_module

        def exec_module(module):
            original_exec(module)
            wrap(module)

        spec.loader.exec_module = exec_module
        return spec


if os.environ.get("KDA_MLA_ARM") in {"baseline", "candidate"}:
    sys.meta_path.insert(0, GroupedMLAImport())
