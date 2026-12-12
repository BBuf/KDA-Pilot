# GLM-4.7-Flash grouped MLA on one B300

[PR #197](https://github.com/BBuf/KDA-Pilot/pull/197) and [PR #201](https://github.com/BBuf/KDA-Pilot/pull/201) submit the same `solution/entry.py` for this task. At heads `86dce47de4820e652948d503d0a313d880a2cb25` and `4668c4c460bd9be71e388d71281a9a91c371b522`, the file has Git blob `53b6a190b85ae477182c22b466e2793912165737`. A single A/B measures both submissions.

On one B300 the submitted operator was **1.6291× faster** than the frozen baseline across 15 shapes. With real weights and the current-at-test SGLang server, the candidate **reduced output throughput in all twelve paired trials**. On this configuration the native serving path is preferable.

## Recompute the comparison on a CPU

Run `python3 audit.py` in this directory with Python 3.9 or newer. [The audit](audit.py) reads all 15 operator rows and 24 serving trials from the checked-in JSON. It verifies the per-arm medians and the geometric mean, checks greedy probes and pairs serving requests by launch order, input length and random seed. Changing the file order or shuffling trial rows preserves the comparison. A duplicate or missing seed fails the audit.

For example, seed 1001 in the native-first, short-input run returned `64 × 128 = 8,192` tokens per arm. Dividing by each client wall time gives 1,581.29 and 1,539.36 output tokens/s. The paired change is −2.65%. Across both orders we divide the mean of the six candidate rates by the mean of the six native rates, then subtract one.

| Input tokens | Native mean | Candidate mean | Range of paired changes | Equal batch digests across arms |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 1,569.18 | 1,526.29 | −2.89% to −2.54% | 6/6 |
| 1,024 | 1,009.87 | 895.74 | −11.75% to −10.81% | 0/6 |

The ranges show the observed minimum and maximum. For 1,024-token inputs the within-arm digest repeatability was also 0/3 in each arm. A batch digest identifies a mismatch anywhere in 8,192 tokens. Locating it would require per-request outputs.

## Frozen operator

The reference loads the [captured grouped-MLA source](../../baseline/kernels/ops/attention/decode_attention.py) from [SGLang 43226af](https://github.com/sgl-project/sglang/commit/43226af8121f20de0e217bc5c344fe04e746397f) using the dependencies listed below. The two arms share the starting inputs. The submitted reconstruction derives three additional scalars (`_s1_launch_splits`, `_max_blocks`, `_max_chunk_blocks`) before timing. The output check now uses each arm's own reconstructed inputs and compares the tensor written to `o` at `rtol=0.01`, `atol=0.001`.

All 15 rows passed the destination check, including the separate replay with NaN-initialized output. The geometric mean speedup was **1.6291×** (1.2897–1.9955× across rows). Both arms captured successfully.

Each trial alternates which implementation goes first. The harness times 200 calls per arm/trial, clears L2 before each call and reports the median of seven per-trial medians. The task ships seven payload directories. Shape-compatible matching supplies at least one captured tensor to 12 of 15 rows, with 67 of 105 qualifying arguments recovered. On all 15 rows, both full KV pools (`k_buffer` and `v_buffer`) were allocated by the replay. Their floating values are synthetic; the harness does not reconstruct the complete pools from the captured row excerpts. Real serving below uses the model-generated KV cache. [Raw operator trials](results/micro.json)

## Real model serving

The TP1 server runs [GLM-4.7-Flash at 7dd2089](https://huggingface.co/zai-org/GLM-4.7-Flash/tree/7dd20894a642a0aa287e9827cb1a1f7f91386b67) with BF16 weights, Triton attention, radix caching disabled and decode graph sizes 1, 2, 4, 8 and 16. The baseline uses the grouped operator in the installed SGLang checkout. The candidate receives the live production arguments. Its offline reconstruction would modify live KV metadata, so the serving adapter does not call it. The two servers use the same eligibility check and fall back to native SGLang for unsupported inputs. [Test-only adapter](server_hook/sitecustomize.py)

The first pair starts the native server then the candidate; the second pair reverses that order. Each server runs three sequential greedy probes, then one warm-up batch per workload (32 prompts × 32 output tokens) followed by three trials with paired seeds. Each trial issues 64 requests at concurrency 16 and checks that every response returns 128 output tokens. Throughput is completed output tokens divided by client wall time, including prefill, scheduling, serialization and transport over loopback. The inputs are random token IDs, with no shared-prefix cache. This small performance workload does not measure model quality. [Request generator](serving.py)

| Input → output tokens | Native first / candidate second (output tok/s) | Candidate first / native second (output tok/s) | Candidate change, both orders |
|---|---:|---:|---:|
| 1 → 128 | 1566.82 / 1525.84 | 1526.74 / 1571.54 | −2.73% |
| 1024 → 128 | 1007.08 / 895.13 | 896.34 / 1012.66 | −11.30% |

Each entry is the arithmetic mean over three seeds. All four launches produced the same three greedy probe sequences. In the 1-token input workload, complete output-ID digests also matched across launches at each seed. In the 1024-token input workload, even two launches of the same implementation produced different full-batch digests at every seed. Those digests establish neither token equality nor the source of the differences. [Native first](results/baseline.json) · [Candidate second](results/candidate.json) · [Candidate first](results/candidate-reverse.json) · [Native second](results/baseline-reverse.json)

Dispatch logs confirm that both arms reached eligible grouped-MLA calls with Q shapes `[B, 20, 576]` at B = 1, 2, 4, 8 and 16. They also record decode batches using CUDA graphs. The frozen comparison and the serving runs use different baselines and different launch metadata. Their measurements do not isolate what fraction of the serving delta comes from either difference. [Forward-order dispatch](results/dispatch.txt) · [Reverse-order dispatch](results/dispatch-reverse.txt)

## Environment and reproduction

- 2026-12-10, one NVIDIA B300 SXM6 AC, compute capability 10.3, 275040 MiB as reported by the driver, power limit 1100 W, driver 595.112.07.
- The `lmsysorg/sglang:dev-cu13` image contained [SGLang 3079fec](https://github.com/sgl-project/sglang/commit/3079fec2148f0d1c867066f50ec2b6f61c894a6a), Python 3.12.16, PyTorch 2.14.1+cu130, Triton 3.8.0, Transformers 5.19.0, FlashInfer 0.7.6.post1 and sglang-kernel 0.4.11. Check the revision and package versions when using the floating tag.
- The earlier [GB300 validation](https://github.com/BBuf/KDA-Pilot/pull/197#issuecomment-5469529888) used a different machine and SGLang revision.

From a fresh checkout of this repository in the pinned GPU environment, use the two Git objects to verify the shared submission, then run the replay and both servers.

```bash
task=nvidia_agent_tasks/glm47_flash__mla_decode_grouped
file=$task/solution/entry.py
git fetch origin refs/pull/197/head refs/pull/201/head
git diff --exit-code 86dce47de4820e652948d503d0a313d880a2cb25 \
    4668c4c460bd9be71e388d71281a9a91c371b522 -- "$file"
git show "4668c4c460bd9be71e388d71281a9a91c371b522:$file" > "$file"
mkdir -p results
python "$task/bench/recheck/micro.py" results/micro.json
hf download zai-org/GLM-4.7-Flash \
    --revision 7dd20894a642a0aa287e9827cb1a1f7f91386b67 --local-dir ./glm
bash "$task/bench/recheck/serving_ab.sh" ./glm results/forward baseline candidate
bash "$task/bench/recheck/serving_ab.sh" ./glm results/reverse candidate baseline
python "$task/bench/recheck/audit.py" results
```
