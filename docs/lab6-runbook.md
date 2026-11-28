# Lab 6 runbook: NorthStar churn model

Covers Task 2 (drift detection plan), Task 4 (SLOs and error budgets), and Task 5 (runbooks A and B). Live alarm definitions are in `monitoring/alerts/main.tf`. The full alert set and suppression rules are in `monitoring/alerts/alerts.md`. Numbers below come from the evidence in `docs/lab6-monitoring-output.txt` and `monitoring/reports/`.

---

## Task 2: Drift detection plan

### 2.1 Drift types most likely for NorthStar churn

Ranked by likelihood for a retail churn model:

1. **Data drift (most likely).** The inputs move with the calendar. Holiday promotions and clearance events raise purchase frequency for a few weeks, then it falls back. A catalog refresh changes basket size and order value (`avg_basket_size_6m`, `avg_order_value`). Both shift the feature distribution without changing what churn means. Feature `purchase_frequency_30d` is the most exposed because it responds to a promotion within days.
2. **Concept drift (likely, slower).** The relationship between behaviour and churn changes. A loyalty-tier change or a shift to a discount-driven customer base means a customer who stopped buying no longer churns, or the reverse. Recency alone then predicts less well. This is the hardest to see because the label takes 90 days to arrive.
3. **Model degradation (the outcome we care about).** Recall@10% falls below the 0.25 gate. It is a result of 1 or 2, and it is only observable after labels arrive.

Economic shifts (rising prices, a recession) push data drift toward `total_spend_90d` and `avg_order_value`. That is the reason both are monitored.

### 2.2 Statistical tests and thresholds

Baseline: the 6,999 customers the model trained on (`monitoring/baseline/baseline.csv`, reproduced by `monitoring/export_baseline.py` with the training split). Comparison window: captured champion predictions, at least 500 records. Last run: 913 records after removing duplicate payloads, so the window is not underpowered.

| Feature | Test | Threshold | Why this test | Latest value | Drift? |
|---|---|---|---|---|---|
| `days_since_last_purchase` | PSI | > 0.2 | Top feature by gain (19.3). Recency shifts are the clearest sign of changed buying | 0.0291 | No |
| `purchase_frequency_180d` | PSI | > 0.2 | Second by gain (11.3). Long-window frequency moves slowly, so PSI on it catches seasonal change | 0.0128 | No |
| `purchase_frequency_30d` | PSI | > 0.2 | Third by gain (7.8). Responds fastest to promotions | 0.0037 | No |
| `avg_order_value` | KS (p-value) | < 0.05 | Continuous monetary value. KS detects a shift in shape, which PSI on this range can miss | p = 0.409 | No |
| `total_lifetime_value` | KS (p-value) | < 0.05 | Continuous and slow-moving. Catches a catalog or price change that changes what customers spend | p = 0.553 | No |

**Direction matters.** PSI is a distance, so drift is `value > threshold`. KS is a p-value, so drift is `value < threshold`. `drift_direction()` in `monitoring/evidently_drift.py` implements both. Using one comparison for both silently reports no drift on heavily drifted data.

PSI threshold 0.2 is the common rule of thumb for a meaningful shift. KS 0.05 is the conventional significance level. Both are set in `DRIFT_PLAN`, and the same values appear in the alarm's source.

### 2.3 Concept drift: proxy signal and lag

The label is "no purchase in the 90 days after the snapshot", so no ground truth exists for a prediction made today. Two proxies cover the gap:

- **Score distribution shift (lag: minutes).** Track the share of champion predictions at or above the alert cutoff (0.5) per day, against the trailing seven-day share. A change in the score distribution without a change in inputs means the input-to-churn mapping has moved. This is `ChurnAlertVolume` in the business layer. Last run: 76 of 1,091 champion predictions (7.0%) at the 0.5 cutoff.
- **Early return rate (lag: 30 days).** Among customers scored as churn-risk, the fraction who buy again within 30 days. It arrives at 30 days, a third of the 90-day label. It is the earliest outcome signal that does not need the full window, and a falling early-return rate in the flagged group is the first concept-drift signal we would act on.

The score-shift signal is fast but can also be caused by input drift, so it is read together with 2.2. Early return is slow but measures the outcome directly.

---

## Task 4: SLOs and error budgets

30-day window throughout (43,200 minutes). Budgets are stated in requests or weeks, because the per-minute form hides traffic.

| SLO | Target | SLI (good / total) | Error budget | Deployment freeze trigger | Status at Window 1 |
|---|---|---|---|---|---|
| **Availability** | 99.5% | Successful predictions / total requests | 0.5% of requests fail: 50 failed per 10,000 predictions | Freeze deploys when failed requests so far this month exceed 50% of the budget (0.25% of requests) | Met on evidence: zero client errors in 1,201 invocations (`send_traffic.py` and the deploy split checks). The 5xx metric itself was not separately checked |
| **Latency (p95)** | 95% of requests complete in under 20 ms (ModelLatency ≤ 20000 µs) | Requests under 20 ms / total requests | 5% of requests may exceed 20 ms | Freeze deploys when more than 80% of this month's latency budget is spent (over 4% of requests over 20 ms) | **Not met.** Hourly p95 was 26,635 µs on `ml.t2.medium` |
| **Prediction quality** | Recall@10% ≥ 0.25 on each weekly labelled sample, in 90% of weeks | Weeks passing / total weeks, rolling 13 weeks | 10% of weeks (about 0.4 weeks per month) | Freeze deploys when any weekly sample falls below 0.25 recall@10% | Met offline: recall@10% = 0.3212 (v5) |
| **Fairness** | Recall gap across loyalty tiers ≤ 10 points, in 95% of weeks | Weeks within threshold / total weeks | 5% of weeks (about 0.2 weeks per month) | Freeze promotion beyond canary when any week's gap exceeds 10 points, until a fairness review signs off | **Not met at launch.** Gap is 32.2 points (bronze 0.438, gold 0.115) |

**Why 0.25 for quality.** The gate in Lab 4 is 0.25. Setting the SLO above the gate that let the model ship would breach it on day one. Recall@10% is capped by the 10% contact budget and the 22% positive rate.

**Why 20 ms, not 200 ms.** The 200 ms alert is the point where a person is woken. The 20 ms SLO is a monthly budget. Cold starts (about 24,000 µs for the first call after a deploy) spend the budget on purpose. That makes deployments visible in the budget and is why freezes are tied to it.

**What the measured numbers say.** Two SLOs are not met on the evidence we have, and the freeze triggers apply now:

- **Latency.** The `ml.t2.medium` endpoint's hourly p95 (26,635 µs) is well above the steady-state ~4,150 µs the handout reports for `ml.m5.large`, though the hour includes the deploy's cold start, so the comparison is not like-for-like. Options are to move the champion to `ml.m5.large` (quota L-614B09FD is 30, so it is available) or to accept a p95 near 27 ms and reset the SLO. We recommend the first. Promotion beyond the canary is frozen until the p95 is below 20 ms over a week.
- **Fairness.** The 32.2-point recall gap was accepted for the Lab 5 canary only. The same freeze applies to this model. Promoting it to 100% requires the fairness review, not just the metric gates.

---

## Task 5: Runbooks

### Runbook A: Data drift on `days_since_last_purchase`

#### Detection
- Alarm: `northstar-p3-model-drift-detected` (P3). Fires when `DriftDetected` ≥ 1 from the Evidently run.
- Trigger in the run: PSI on `days_since_last_purchase` > 0.2.
- Secondary signals:
  - The drift report (`drift_report.html`) shows the recency histogram shifted, not just a few outliers.
  - `ChurnAlertVolume` moved more than 30% against its seven-day average (alert A8 in `alerts.md`).
  - `captured_records` ≥ 500 and `underpowered_window: false`. If the window is underpowered, do not act on the drift result. Re-run after more traffic.

#### Triage (under 5 minutes)
1. Check `drift_violations.json`: `captured_records`, `underpowered_window`, and the PSI value. If the window is underpowered, stop and collect more traffic.
2. Check the pipeline widget on `NorthStar-AI-Platform`. If `northstar-dev-transform` or `northstar-dev-feature-engineer` failed recently, the drift may come from a stale or partial feature snapshot, not customers. Check the Glue job state event and rerun.
3. Check the calendar and business context: a promotion, a catalog refresh, or a holiday in the last 14 days would explain a recency shift.
4. Open the MLflow `northstar-drift` run and compare it with the prior run. A one-off spike and a sustained shift need different responses.

#### Containment options
- **Option A: retrain and promote.** Choose when the shift is sustained (two or more consecutive drift runs) and has a known business cause. Open a retraining window (suppression S1 in `alerts.md`), run the Lab 4 pipeline on the new features, pass the CI gates, and approve through the same registry approval as v5. The new model goes through canary, not straight to 100%.
- **Option B: graceful degradation fallback.** Choose when the cause is unknown or the model may be wrong for the shifted population. Keep the champion serving, but tag offers based on a rule that does not use the model: `days_since_last_purchase` above 90 days triggers a retention offer, and nothing else. This is a simple recency rule that the business accepts as a baseline. It keeps retention outreach running with a known, documented behaviour while the model is investigated.

#### Escalation
- Escalate beyond on-call when: drift persists for three consecutive runs (about one day at the lab cadence), or `ChurnAlertVolume` moves more than 30% and stays there for one day.
- Paged: the model owner (role: model owner) and the offers team lead.
- SLA for response: 60 minutes to acknowledge, one business day to decide between A and B.

#### Resolution verification
- `DriftDetected` = 0 on two consecutive Evidently runs, each with `captured_records` ≥ 500, and `northstar-p3-model-drift-detected` back to `OK`.
- If Option A was used: the new package is Approved and `northstar-churn-rollback-latency` is `OK` through the canary.
- If Option B was used, drift is not resolved. Resolution means the model owner has decided A or has accepted the fallback in writing.

#### Post-incident actions
- Within 24 hours: log the drift run and the decision in the MLflow `northstar-drift` experiment, with the chosen containment option.
- Within 24 hours: confirm `DRIFT_PLAN` still matches the feature set and gain ranking. Retrain if the top feature changed.
- Postmortem required: yes, if the containment was Option A (a retrain) or Option B was used for more than 24 hours.

---

### Runbook B: Inference latency spike (champion p95 above 500 ms for more than 5 minutes)

#### Detection
- Alarm: `northstar-p1-champion-latency-p95-500ms` (P1). Fires when champion p95 `ModelLatency` is above 500000 µs for 5 consecutive minutes.
- Earlier warning: `northstar-p2-champion-latency-p95` (P2) at 200000 µs for 2 of 3 minutes.
- Secondary signals:
  - `CPUUtilization` on the champion above 80% (`northstar-p3-endpoint-cpu-high`).
  - Invocation errors (`northstar-p1-endpoint-5xx`) appearing with the latency.
  - A deployment in the last 15 minutes. A single cold start is about 24,000 µs and does not on its own mean a spike.

#### Triage (under 5 minutes)
1. Check whether a deployment or weight change happened in the last 15 minutes. If so, check the canary's latency first.
2. Check `ModelLatency` p50, p95, and p99 on the champion in the dashboard. A high p99 with a normal p50 points to a few slow instances. A high p50 means every request is slow.
3. Check CPU and memory on the champion. CPU near 100% on the single instance means capacity, not code.
4. Check the invocation count. A traffic spike with the latency is capacity. Latency with normal traffic is an instance or container problem.

#### Containment options
- **Option A: shift traffic or add capacity.** If the canary is part of the problem, run `bash deployment/configs/rollback-action.sh` to set canary weight to 0. If the champion is saturated, raise its instance count with `update-endpoint-weights-and-capacities` (`DesiredInstanceCount: 2`). Burstable instances cannot use auto-scaling, so this is a manual change.
- **Option B: graceful degradation fallback.** Choose when latency stays above 500 ms after Option A. Stop calling the endpoint from the offers system and use the recency rule from Runbook A (`days_since_last_purchase` above 90 days). The fallback needs no endpoint, so it cannot add latency. Offers keep going at reduced precision, and the rule is documented for the business.

#### Escalation
- Escalate beyond on-call when: p95 is above 500 ms for 15 minutes after Option A, or any invocation errors appear with the latency.
- Paged: the ML manager (role) and the on-call engineer.
- SLA for response: 15 minutes to acknowledge.

#### Resolution verification
- `ModelLatency` p95 on the champion below 200000 µs for 15 consecutive minutes, and `northstar-p1-champion-latency-p95-500ms` back to `OK`.
- `northstar-p2-champion-latency-p95` back to `OK`.
- If Option B was used, the endpoint is not the cause, so resolution means the offers system is back on the model and the 15-minute p95 check passes.

#### Post-incident actions
- Within 24 hours: record start and end times, p95 during the incident, and the containment option in `docs/lab6-runbook.md`.
- Within 24 hours: check the latency SLO budget. Every minute above 20 ms at p95 counts against the monthly budget and may trigger the freeze.
- Postmortem required: yes, if the incident lasted more than 15 minutes, any customer-facing errors occurred, or Option B was used.
