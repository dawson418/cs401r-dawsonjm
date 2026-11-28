# Alert architecture: NorthStar churn model and offer generation

Lab 6 Task 3. The live alarms are in `main.tf` in this folder. The rest of the alert set is specified here, with the same thresholds and escalation, so a reviewer can see the whole design.

## 1. Tiers and escalation

| Tier | Means | Route | Escalation path |
|---|---|---|---|
| **P1** | Customers are getting no scores, or wrong ones, right now | SNS `northstar-alert-p1-page`: pages on-call and the ML manager | Ack in 15 min. No ack: the manager takes over and escalates to the model owner. |
| **P2** | Service is degraded and someone must act today (rollback, or a quality problem) | SNS `northstar-alert-p2-oncall`: pages on-call | Ack in 30 min. No ack, or still firing after 2 h: escalate to P1. |
| **P3** | Action needed this week; customers are not affected yet | SNS `northstar-alert-p3-ticket`: Slack channel plus a ticket | Triaged next business day. Still open after 3 days: raise to P2. |
| **P4** | A trend or business signal for the weekly model review | Ticket only, no page | Reviewed in the weekly model meeting; no response clock. |

Roles, not people, receive each route. The on-call engineer is paged for P1 and P2. The ML manager is paged for P1 only.

## 2. Alert set

| # | Alarm | Layer | Tier | Signal and threshold | Built by |
|---|---|---|---|---|---|
| A1 | `northstar-p1-endpoint-5xx` | Application | P1 | `Invocation5XXErrors` >= 5 per minute in 2 of 3 minutes (champion) | Terraform |
| A2 | `northstar-p2-champion-latency-p95` | Application | P2 | champion `ModelLatency` p95 > 200000 µs in 2 of 3 minutes | Terraform |
| A3 | `northstar-churn-rollback-latency` | Application | P2 | canary `ModelLatency` p95 > 200000 µs for 2 periods. Action: `rollback-action.sh` sets canary weight to 0 | Created by `canary_deploy_realtime.py` |
| A4 | `northstar-p3-endpoint-cpu-high` | Infrastructure | P3 | champion `CPUUtilization` average > 80% for 3 of 3 five-minute periods | Terraform |
| A5 | `northstar-p3-model-drift-detected` | Model | P3 | `DriftDetected` >= 1 from the Evidently run (features flagged) | Terraform |
| A6 | `northstar-p3-glue-job-state-failed` | Pipeline | P3 | EventBridge `Glue Job State Change` with state FAILED, ERROR or TIMEOUT for the transform or feature-engineer job | Terraform (EventBridge rule) |
| A7 | `northstar-p3-glue-last-run-failed-*` | Pipeline | P3 | backup: `GlueJobRunSucceeded` = 0 for the last hour | Terraform |
| A8 | Churn alert volume drop | Business | P4 | `ChurnAlertVolume` drops more than 30% below the trailing 7-day average | Specification (see section 4) |
| A9 | Weekly recall below SLO | Prediction quality | P2 | Weekly recall@10% < 0.25 on the labelled sample (SLO 2 in `docs/lab6-runbook.md`) | Specification |

Nine alerts, three tiers with live alarms and one P4. Every alert has a named route and an escalation step above.

## 3. Threshold reasoning

- **Latency uses 200000 µs and two of three minutes.** The first request after a deploy runs about 6x slower (about 24,000 µs against a steady state near 4,150 µs). A single-period alarm would fire on our own deploy. The 200 ms line is the rollback line, and it sits well above normal and well below the 500 ms incident threshold.
- **CPU uses three of three five-minute periods.** A single spike is normal on a small instance and should not page.
- **Drift is P3, not P1.** Drift is a modelling question with a days-long response. Nobody is harmed in the next hour.
- **Glue failures use the job state event, not task metrics.** Glue task metrics can read zero failed tasks when the driver dies (an `AccessDenied` run did exactly this). The event is the reliable signal. A metric alarm stays as a backup.
- **Latency SLO is 20 ms, alert is 200 ms.** The SLO is a monthly budget. The alert is the point where a human is woken. They are different numbers on purpose.

## 4. Specified alerts (not yet live)

**A8, churn alert volume drop (P4).** The business proxy is the count of champion predictions per day at or above the alert score cutoff. Alarm on the daily value (`ChurnAlertVolume`, Sum, period 86400) against its trailing seven-day average: fire when the day falls below 70% of that average. Cutoff is 0.5 in this lab. The 7-day window is written here and not built, because this lab publishes only one point. Production needs seven daily points before the alarm means anything. A volume drop can mean the model stopped flagging customers, or that upstream data stopped arriving, so the P4 review checks the feature-freshness dashboard first.

**A9, weekly recall below SLO (P2).** Computed weekly from a labelled sample once churn outcomes arrive (90 days after snapshot). It cannot be measured in this lab, so it is specified only.

## 5. Suppression rules

**S1: suppress model-drift alerts during a scheduled retraining window.**
- Condition: the model owner has opened a retraining window in the change ticket. A window is at most 24 hours and has a start and end time.
- Suppresses: A5 (`northstar-p3-model-drift-detected`) and A8 (volume drop, P4). Drift is expected during a planned retrain, and these alerts would otherwise page the same people repeatedly.
- Does not suppress: A1, A2, A3, A6, A7. A failed retraining Glue job must still raise P3, and anything customer-facing still pages.
- How: `aws cloudwatch disable-alarm-actions --alarm-names northstar-p3-model-drift-detected` at window start, and `enable-alarm-actions` at window end. The alarm still changes state while disabled, so the evidence record is complete. A reminder in the change ticket forces the re-enable.

**S2: suppress symptom alerts during an endpoint outage.**
- Condition: A1 (`northstar-p1-endpoint-5xx`) is in ALARM.
- Suppresses: A2, A4 (latency and CPU are symptoms of the same outage). The P1 page carries them as context.
- Does not suppress: A5 and A6 (independent problems).
- How: a composite alarm over A1 with the symptom alarms as children would do this. Not built in this lab; the routing rule is the design.

## 6. Ownership

| Layer | Owner (role) | Runbook |
|---|---|---|
| Application and infrastructure (A1–A4) | On-call ML engineer | `docs/lab6-runbook.md`, Scenario B |
| Model (A5, A9) | Model owner | `docs/lab6-runbook.md`, Scenario A |
| Pipeline (A6, A7) | Data engineer on call | Glue job rerun, `docs/lab6-runbook.md` |
| Business (A8) | Offers team lead | Weekly review |
