# PBBS non-greediness benchmark

Measures how non-greedy parlay's work-stealing scheduler is on every parallel
PBBS benchmark, and compares each one against the sandbox `reduce_max`
(`sandbox/delaunay_scheduler_testing.cpp`) run on the same input size.

The two metrics come from the scheduler tracing in `include/parlay/scheduler.h`.
Every 400 ns sample, let S be the number of workers that are stealing:
- `min_steal_ready` = Σ min(S, ready tasks)
- `steal_while_ready` = Σ S·[ready tasks > 0]

Each sum is divided by the number of samples, which gives the average number
of non-greedy workers (between 0 and P).

## Files

| file | purpose |
|---|---|
| `setup_pbbs.sh [DEST]` | Clones pbbsbench (pinned) into `DEST`, which defaults to `../pbbsbench` next to this repo. It then links pbbsbench's `parlaylib` to this fork, applies the patches, and builds the data generators. Safe to re-run. |
| `pbbs_tracing.patch` | PBBS changes. `common/time_loop.h` traces each timed round. `common/runTests.py` labels the input and adds `PBBS_INPUT_FILTER`. `common/parallelDefs` drops `-mcx16` off x86. `sampleSort` is updated for the newer parlay `uninitialized_relocate_n` API. |
| `pam_clang_fix.patch` | One-line fix in the PAM submodule, so that `rangeQuery2d` compiles with clang. |
| `run_nongreedy.py` | Builds, runs, sizes the inputs, runs the reduce baseline, and plots. |
| `plot_pbbs_vs_reduce.py RESULTS_DIR` | Recomputes `summary.csv` and `plots/` for an existing results directory. |

## Running

```sh
sandbox/pbbs/setup_pbbs.sh                          # once per machine
sandbox/pbbs/run_nongreedy.py -small -scale 8,16,32,64
```

Useful flags:
- `-rounds R`: traced rounds per input; default 5.
- `-only comparisonSort/sampleSort maximalIndependentSet`: run only these benchmarks.
- `-ext`: add runall's extended implementations.
- `-allgraphs`: run every graph input, not just `randLocalGraph`.
- `-nobuild`: reuse existing binaries.
- `-noreduce`: skip the reduce baseline.
- `-pbbs DIR`: use a pbbsbench checkout somewhere else.
- `-out DIR`: write results somewhere other than the default.
- `-timeout S`: seconds allowed per (benchmark, P); default 3600.
- `-retries N`: how many times to re-run a (benchmark, P) that crashed or timed out; default 3. Partial rows are dropped first.
- `-resume -out DIR`: continue an interrupted run, using its `meta.json` settings and benchmark list. A (benchmark, P) pair is skipped if its run log shows runTests finished every input. A pair that was cut short has its partial rows dropped and is run again.
- `-analyze-only -out DIR`: for an existing results directory, recompute the input sizes, run any missing reduce baselines, and re-plot. PBBS is not re-run. Add `-noreduce` to plot the PBBS results alone, for example when `cmake` isn't available. The reduce baseline needs `cmake`; if it is missing, the runner records a failure and still plots.

Results go to `sandbox/trace_results/pbbs/<timestamp>/`, which is gitignored:

| output | contents |
|---|---|
| `pbbs_runs.csv` | one row per (bench, input, p, round): `columns`, `elapsed_ns`, both sums, `time_s` |
| `inputs.csv` | the input size n used for reduce, and how it was derived |
| `reduce/runs.csv` | the reduce baseline, in the sandbox driver's format |
| `summary.csv` | per-input means and standard deviations, reduce at the same (n, P), and the ratio |
| `plots/grid_*.png` | one panel per benchmark: non-greediness vs P, PBBS against reduce |
| `plots/ratio_bars_*.png` | PBBS / reduce, as bars |
| `plots/ratio_heatmap_*.png` | PBBS / reduce, as a heatmap |
| `meta.json` | machine, CPU count, compiler, and git revisions of both repos |
| `logs/` | build and run logs |
| `failures.txt` | problems that were not recovered; empty if everything ran |
| `warnings.txt` | problems that were recovered: a crash that a retry got past, or a checker failure that was re-run without the checker. Failed attempts keep their logs as `logs/*.attemptN.log`. |

## How it measures

- **One scheduler per round.** With `PBBS_TRACE_CSV` set, each timed round of `time_loop` runs in a fresh scheduler of P workers (`parlay::execute_with_scheduler`), the same way the sandbox reduce runs.
  - P is `PARLAY_NUM_THREADS`, which runTests sets from `-p`.
  - A single untraced round replaces PBBS's 1–2 s warm-up loop.
  - Before each round the loop sleeps 20 ms, so the idle workers of the default scheduler are asleep while the round runs.
  - Without `PBBS_TRACE_CSV`, `time_loop` behaves exactly like upstream.
- **Every fork is counted.** With `PARLAY_TRACE_ALL_FORKS` (default on), plain `par_do`, `parallel_for` and every parlay primitive record ready tasks, not only `par_do_jc`. Build with `-DPARLAY_TRACE_ALL_FORKS=0` to go back to counting `_jc` forks only. That changes the sandbox Delaunay numbers too.
- **Input size n:**
  - **Graph benchmarks** use only their `randLocalGraph` small input, and n is the edge count m from the file. For `_J_` (symmetric adjacency) graphs, m counts each undirected edge twice: MIS's `randLocalGraph_J_5_4000000` has m = 39.3M. Edge lists (`_E_`, `_WE_`) list each edge once.
  - **Other benchmarks** use the size in the input name.
  - **Real-world files** use bytes for text, rows for covtype, and triangles for rayCast.
- **Checkers** run only at the first P in `-scale`, like runall's `-scale`.
- **Tracing scope.** Only the timed binary receives `PBBS_TRACE_CSV`. Data generators and checkers never do: delaunayRefine's inputs are generated by running the delaunay benchmark, and would otherwise write rows of their own.

## Known PBBS problems (macOS arm64, Apple clang 14)

Both problems also happen with PBBS's own pinned parlaylib (`f8e38c7`), with tracing compiled out entirely, so they are not caused by this fork or the tracing.

- **`breadthFirstSearch/backForwardBFS` segfaults at P=8 in roughly half of all runs.** P=1 is fine. The crash is an out-of-bounds read in `parlay::delayed::filter_map` over `delayed::flatten`, inside `ligra::edge_map_sparse` (`common/ligraLight.h`). Every run that completed passed the checker (4 of 4 at P=8). **It is excluded by default** because of the memory-safety bug; run it anyway with `-only breadthFirstSearch/backForwardBFS`, and the runner's retries get past the crash.
- **`convexHull/quickHull` gives a wrong hull for `2DinSphere_10000000` and `2DonSphere_10000000`.** The checker reports "unexpected points in hull", at every P; `2Dkuzmin` passes. This is probably floating-point robustness, since arm64 clang fuses multiply-adds by default. **It is excluded by default** (`EXCLUDED` in `run_nongreedy.py`). To run it anyway, name it in full: `-only convexHull/quickHull`. In that case the runner records a warning and measures without the checker.

## On a Linux server

- **Requirements:** g++ with C++17, make, cmake, Python 3 with matplotlib, and optionally `numactl`.
- **Steps:** clone this branch, then run the same two commands.
  - `numactl -i all` is added automatically when P > 1; pass `-nonuma` to turn it off.
  - On x86, `-mcx16` is kept.
- **Oversubscription:** P values above the machine's hardware threads are marked `*` and shaded in the plots. On an oversubscribed machine, "stealing" time largely reflects OS time-slicing rather than the scheduler.
