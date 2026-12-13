# Ticket F-eval

Scope dir: `eval/` (touch other dirs only if the ticket says so).
Contract: `docs/CONTRACT.md` — follow exactly; if it is wrong, note it in your PR, do not silently diverge.

## Task
Evaluation tooling per report: scenario runner `python -m eval.run --scenario rate|payload --duration 1800` that sets config via config/set, records all state/echo messages with receive timestamps (subscriber on same broker) to eval/runs/<id>/. Analysis `python -m eval.analyze <run>`: message loss/gaps from seq, RTT distribution (p50/p95/max, histogram), throughput, compare paired scenarios (1s vs 10s; compact QoS0 vs verbose QoS1), Influx write timing (query HA→Influx latency by comparing message receive time vs Influx _time/write time — document method and limits), occupancy accuracy vs ground-truth CSV (missed/false detections, entry/exit delay) from occupancy topic. Output PNG plots + markdown summary tables suitable for the LaTeX report. pytest tests with synthetic logs. Use matplotlib/pandas. Coordinate only via docs/CONTRACT.md.

## Done when
- Code + README in `eval/`, tests pass locally, commands documented.
- Branch `feat/f-eval` pushed, PR opened to `main` with summary, test evidence, and open questions.
- No secrets committed.
