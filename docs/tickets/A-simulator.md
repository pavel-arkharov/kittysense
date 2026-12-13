# Ticket A-simulator

Scope dir: `simulator/` (touch other dirs only if the ticket says so).
Contract: `docs/CONTRACT.md` — follow exactly; if it is wrong, note it in your PR, do not silently diverge.

## Task
Python Pico simulator (paho-mqtt). CLI `python -m simulator --scenario <name> --rate 1|10 --mode compact|verbose --duration S`. Scenarios: empty_bed (room baseline ~22C + noise), cat_arrives (rise to ~30C over ~3 min, stays), cat_leaves (exponential cooldown), visits (random arrivals/departures with ground-truth log written to CSV), noisy (spikes), dropout (disconnect/reconnect, LWT). Implements full contract: seq, moving avg, availability+LWT, subscribes led/set (logs + publishes led/state), config/set (live rate/mode/test), records publish timestamps and echo RTT to CSV. Unit tests with pytest for curve generation and payload format. Ground-truth CSV is crucial for eval of occupancy detection.

## Done when
- Code + README in `simulator/`, tests pass locally, commands documented.
- Branch `feat/a-simulator` pushed, PR opened to `main` with summary, test evidence, and open questions.
- No secrets committed.
