# Edge or Cloud?

An offline, event-driven scheduling experiment. Each arriving job can run on a slower local processor or on a faster remote processor reached over a shared, time-varying link. The demo compares the same four placement policies on the same workload with and without a bandwidth drop.

![Placement decisions before, during, and after a simulated WAN slowdown](examples/placements.svg)

## Run it

Requires Python 3.10+ and no third-party packages. On Windows, use `py -3` in place of `python` if needed.

```sh
python run_demo.py
python -m unittest -v
```

Open `results/report.html` in a browser. To skip execution and inspect the shipped experiment, open `examples/report.html`. The routing console works offline. Pick two policies, switch between the stable and degraded WAN, and drag the timeline (or press Play) to replay decisions in arrival order. The selected job shows its route, simulated latency, deadline, and the two finish estimates available at decision time. Faint marks are later arrivals. The p95 and misses above each plot always refer to the full run. Use the CSV exports for further analysis, or open the standalone SVG for a static view.

Re-run with different job arrivals, seed, or slowdown bandwidth:

```sh
python run_demo.py --seed 31 --jobs 160 --slow-mbps 1.5 --out results_alt
```

## Model

- Each run uses one deterministic synthetic workload of 120 jobs by default (seed 47). Jobs carry an arrival time, input size, amount of compute work, and an individual relative deadline. Some jobs arrive in a burst.
- Both processors are single-server FIFO queues. The cloud processor is four times as fast as the edge processor. The cloud also requires a serialized WAN upload plus fixed propagation in both directions. The edge has a fixed local round-trip overhead. Response data size is modeled as negligible; there is no download or local-link queue.
- The stable run has a 20 Mbps link throughout. In the degraded run it drops from 20 to 2.5 Mbps at 3.8 s and recovers at 7.6 s. An upload in flight uses the new rate immediately; no jobs are dropped.
- **Edge only** and **Cloud only** never switch sides. **Queue-aware** chooses the earlier predicted finish using the current queues but a fixed nominal WAN speed. **Link-aware** uses the same decision rule with the observed current WAN speed. No rule sees future rates, future jobs, or future arrivals at a placement decision; the simulator only integrates actual throughput as time advances. Ties go to the edge. Neither adaptive rule directly optimizes deadline misses.
- End-to-end latency is completion time minus submission time. p95 is the nearest-rank 95th percentile across jobs. A deadline is missed when latency exceeds that job’s own time budget; equality counts as on time. The phase breakdown uses arrival time, not completion time, so upload and compute backlogs can carry into recovery.

## Default run: degraded link

| Policy | p95 latency | Missed deadlines |
|---|---:|---:|
| Edge only | 2,662.0 ms | 83 / 120 |
| Cloud only | 3,142.4 ms | 90 / 120 |
| Queue-aware | 1,009.2 ms | 21 / 120 |
| Link-aware | 555.0 ms | 25 / 120 |

Link-aware placement cut the extreme tail versus queue-aware on this workload, but missed **four more** individual deadlines. A lower aggregate p95 does not imply a lower miss rate when deadlines differ, especially when placement changes future queue occupancy. The report includes both metrics and a stable-link control. The experiment is synthetic and is not evidence that any policy works better in production. A natural follow-up is to compare deadline-aware placement across multiple seeds and link traces.

## Files

- `simulator.py`: paired workload, event-driven upload/processor queues, policy decisions and metrics.
- `run_demo.py`: CLI and experiment export.
- `report.py` and `routing_console.html`: standalone SVG, and a template for an interactive HTML replay with embedded run data.
- `test_demo.py`: deterministic regression and CLI tests, including no-lookahead behavior, bandwidth changes during transfer, and queue correctness.
- `examples/`: default HTML, SVG, per-job workload and runs CSVs, and JSON summaries.
