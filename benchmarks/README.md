# Evidence and limitations

The [40-row results table](RESULTS.csv) contains selected numerical fields from 18 Math100 runs, 12 full-game runs and 10 records for a selected movement comparison. Other examples below use different builds and measurement units. Raw code, prompts, personal paths and model weights are excluded. You can recompute the summaries from the exported rows for these three studies. This is not a full model-run reproduction kit.

## Original vs + VCPN

In these studies **Original** means a controlled ordinary-retry path inside the same harness. **+ VCPN** uses navigation or diagnostic assistance. The CSV labels the latter `VCPN`. None of these results estimates a universal effect against other coding products.

The three CSV studies used Qwen4-35B-A3B, Basalt-Ada on one RTX 4070 with host RAM, a 32,768-token context, seed 42, temperature 0 and disposable Hyper-V verification. The budget was one first attempt and at most two retries per target. The builds and comparison designs differ. Timings can depend on run order, service state and verification overhead.

### Math100 · 0.1.0a6.dev19

The same 100 short inverse-transform problems were run three times per model. Three development checks drove each attempt. Ten held-out checks per problem scored retained code. An unapplied solution gets zero. The two arms share the first answer within each pair. The control runs first. Each arm is charged for the shared first generation once. A problem counts as solved only at 10/10.

| Model | Original checks | + VCPN checks | Mean solved per 100 | Mean seconds per solved problem |
|---|---:|---:|---:|---:|
| Q8 | 1,035/3,000 | 1,474/3,000 | 33.0 → 47.3 | 71.77 → 53.37 |
| Q4 | 953/3,000 | 1,387/3,000 | 31.3 → 46.0 | 70.45 → 49.22 |
| Q3 | 924/3,000 | 1,536/3,000 | 30.0 → 51.0 | 65.46 → 43.03 |

For Q3, 51.2% − 30.8% = **+20.4 percentage points**. For each run, divide total work seconds by problems solved. Pair the two arms within each repeat, compute one minus the ratio of their seconds per solved problem, then average the three reductions. The result is **34.1%**. By the same paired method Q3 total work grew by 12.0% and tokens by 40.6%. Total work and tokens increased in all nine comparisons. Work includes failed attempts and development verification. It excludes startup, independent scoring and operator downtime. One Q8 timing in repeat two was reconstructed from timestamps following an isolation interruption.

### Cargo Relay 3D · 0.1.0a6.dev19

This game had already been used during development. Both arms generated **separate first drafts** for a 24-function Python project. The assisted arm used initial navigation and failure guidance. Each arm ran twice per model with fresh server processes. Completion required all 55 development, 120 independent and three play checks.

| Model | Original independent /120 | + VCPN independent /120 | Mean change | Original vs + VCPN full completions |
|---|---:|---:|---:|---:|
| Q8 | 91, 99 | 117, 103 | +12.50 pp | 0/2 vs 0/2 |
| Q4 | 106, 106 | 104, 104 | −1.67 pp | 0/2 vs 0/2 |
| Q3 | 96, 96 | 106, 99 | +5.42 pp | 0/2 vs 0/2 |

Only one run reached a playable loop. It passed two play scenarios and failed delivery. Q4 gained three independent checks and lost five per repeat. Its two response sequences were identical within each arm. Neither repeated trials nor many checks on one project make the projects independent.

### Selected movement repairs · 0.1.0a6.dev19 vs 0.1.0a6.dev22

Both columns use **+ VCPN**. Five previously failed first drafts from the game represent four distinct starting points. Both versions used the same initial response for each case. Only movement was changed. Downstream code stayed fixed. These cases informed development. This study cannot measure first-draft navigation or generalize to new tasks.

| Metric | dev19 | dev22 |
|---|---:|---:|
| Movement accepted | 1/5 | 4/5 |
| Same 120 checks per case | 527/600 | 539/600 |
| Repair calls | 9 | 6 |
| Repair tokens | 81,598 | 56,852 |
| Repair plus development checks | 163.16 s | 128.02 s |
| Deliveries completed | 0/5 | 0/5 |

The retained code gained 12 checks across four behaviors and lost none. The Q3 case remained unresolved. The cost comparison excludes generation of the archived first draft, startup and final independent grading.

## Other historical observations

| Build | Scope | Observation |
|---|---|---|
| 0.1.0a4 | Mini Shop, Ollama 8K, two processes, Hyper-V | Qwen2.5-Coder 7B finished step one. Gemma 4 26B rechecked and retained that code, then finished step two. Zero manual recap characters, 4/4 independent checks. One handoff. |
| 0.1.0a3.dev1 | TicketDesk, Q4, Ollama 8K, Hyper-V | Accumulated-history Original vs + VCPN. 9→15 of 15 steps, 54→90 of 90 development checks, 35→59 of 60 independent checks. 29,248→32,394 tokens and 282.1 s to stop vs 289.7 s to finish including load and scoring. One seed. Peak control input 3,311/8,192. |
| 0.1.0a6.dev25 | Yeoul Island, Q4, Basalt-Ada 32K, Hyper-V | One shared draft at 18/21, two retries each. Both ended at 19/21 development checks. Two previous regressions remained. 16,921→20,987 tokens. Warm repair including checks 130.34→121.94 s. No separate acceptance or browser-play score. |

## a13 Python plugin comparisons

Both experiments used Codex, Qwen4-35B-A3B Q4 on Basalt, one RTX 4070 and independent Hyper-V scoring. The projects began with an approved revision and a damaged working copy. Model-visible instructions and independent scoring were separate.

| Build | Comparison | Independent result | Cost and limits |
|---|---|---|---|
| 0.1.0a13.dev7 | Original vs VCPN, nine Python projects already used during development, two saves | 78/108 → 103/108 (+23.15 percentage points), with 0/59 initially passing checks lost by VCPN | 203,192 → 192,836 total tokens. The same nine projects informed development. |
| 0.1.0a13.dev9 | Original with Git diff on the first request vs VCPN, two unseen Python projects, one run per arm | 28/28 in each arm, including 7/7 recoveries in each. VCPN lost 0/21 initially passing checks and 0/3 intended changes. | 54,767 → 45,192 total tokens (−17.5%), 37.85 → 44.72 seconds including verification. |

The a13 examples above are aggregate summaries outside the 40-row CSV. They measure repair in Python after an approved baseline. The current candidate has no measured effect on real-model accuracy, latency or token use for JS/TS or Claude Code.

## Reading the CSV

Blank cells mean unavailable or inapplicable. `percent` is the independent pass fraction times 100. Math100 development counts represent problems clearing the development checks. The game uses individual development checks. `work_s` excludes startup in all rows. It includes final scoring only for full-game rows. `load_s` and `ready_s` overlap. Do not add them. `decode_s` is model generation time. `tok_s` is the reported decoding rate. `ram_delta_GiB` records the change in available host RAM, which may include other processes. Resource measurements are machine-specific.

To check the software rather than rerun historical models, follow the [offline verification instructions](../docs/USER_GUIDE_EN.md).
