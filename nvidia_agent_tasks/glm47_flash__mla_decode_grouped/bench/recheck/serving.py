"""Drive the same fixed token-ID requests against each running TP1 SGLang server."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import time
from urllib.request import Request, urlopen


def generate(base_url, token_ids, length):
    payload = {"input_ids": token_ids, "sampling_params": {
        "temperature": 0, "max_new_tokens": length, "ignore_eos": True}}
    req = Request(base_url + "/generate", data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=180) as response:
        result = json.load(response)
    ids = result["output_ids"]
    if len(ids) != length or result["meta_info"]["completion_tokens"] != length:
        raise ValueError(f"unexpected number of output tokens: {len(ids)}")
    return ids


def run(args):
    results = {"probes": [], "trials": []}
    # Sequential probes permit exact cross-arm comparison independent of continuous batching.
    for prompt in ([1064], [922, 1301, 474], [345, 111, 8871, 9231]):
        results["probes"].append(generate(args.base_url, prompt, 16))
    with ThreadPoolExecutor(max_workers=16) as pool:
        for input_length in (1, 1024):
            def batch(seed, count, output_length):
                rng = random.Random(seed)
                prompts = [[rng.randrange(1000, 30000) for _ in range(input_length)]
                           for _ in range(count)]
                start = time.perf_counter()
                futures = [pool.submit(generate, args.base_url, p, output_length) for p in prompts]
                outputs = [future.result() for future in futures]
                elapsed = time.perf_counter() - start
                digest = hashlib.sha256(json.dumps(outputs).encode()).hexdigest()
                return {"input_length": input_length, "output_length": output_length, "seed": seed,
                        "prompts": count, "concurrency": 16, "elapsed_s": elapsed,
                        "output_tok_s": sum(map(len, outputs)) / elapsed, "output_hash": digest}

            batch(1209, 32, 32)
            for seed in (1001, 1002, 1003):
                row = batch(seed, 64, 128)
                results["trials"].append(row)
                print(json.dumps(row), flush=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:30000")
    run(parser.parse_args())
