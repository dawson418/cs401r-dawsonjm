# Lab 7: Value scorecard, NorthStar churn platform

Measured figures come from this account's Lab 2–6 runs and from Cost Explorer (November 2026). Rates come from the AWS Price List API, pulled 2026-12-01 (`docs/lab7-rate-card.txt`). Every dollar figure is a row in `docs/lab7-cost-model.csv`. Case figures come from `northstar-scenario-overview.md`.

Key assumptions and where they are used:
- **Scale factor 211.2.** Derived from the case's transaction volume (34.48M orders a year) divided by the transactions in our 10,000-customer sample (163,255). Assumes the sample covers 12 months.
- **Recall 0.3212** is our v5 measurement, not the reference 0.3106. The lab says to use our own numbers.
- **Bedrock prices:** Claude Sonnet 4.6 at $3.30 input and $16.50 output per million tokens. This is the first-party $3/$15 rate from Anthropic's pricing doc plus the 10% regional-endpoint premium that the same doc states for Bedrock. The official Bedrock price table did not render in the browser, so the exact Bedrock row is still unconfirmed. See Section 2c.

---

## 1. Metric Pyramid

Two systems: **churn prediction** (deployed in Labs 2–6) and **offer generation, Track B** (RAG, designed and evaluated offline in Lab 3, not deployed to a live endpoint). Owners are roles from the NorthStar stakeholder table in the scenario overview.

### 1a. Churn prediction

| Layer | Metric | Calculation | Owner | Update frequency | Decision and action |
|---|---|---|---|---|---|
| Model / System | M1. Recall@10% on labelled holdout | Churners in the top 10% of scores ÷ all churners in the holdout (measured: 0.3212) | Maya Chen (CDO) | Each retrain; weekly sample once labels mature | Below 0.25 for any week: freeze deployments (Lab 6 SLO 3) |
| Model / System | M2. Champion p95 latency | 95th percentile of `ModelLatency`, microseconds (measured hourly p95 26,635 µs on ml.t2.medium) | James Wu (VP Technology) | Every minute; reviewed daily | Above 20 ms for more than 4% of requests this month: freeze deployments (SLO 2) |
| Model / System | M3. Endpoint availability | 1 − failed invocations ÷ all invocations (measured: 0 client errors in 1,201 invocations) | James Wu (VP Technology) | Daily | Below 99.5% over 30 days: freeze deployments (SLO 1) |
| Model Output | O1. Daily churn alert volume | Predictions at or above the 0.5 cutoff per day (measured: 76 of 1,091, 7.0%) | David Park (VP Marketing) | Daily | Drops more than 30% below the 7-day average: investigate the feed and the model (alert A8) |
| Model Output | O2. Input drift | Features flagged by the drift test (PSI > 0.2 or KS p < 0.05) per run (measured: 0 of 5) | Maya Chen (CDO) | Each run (daily in production) | Any feature flagged: open Runbook A |
| User Experience | U1. Offer acceptance rate | Customers who accept an offer ÷ customers contacted | David Park (VP Marketing) | Weekly | Below 10% for two weeks: review offer design (vendor benchmark 17%) |
| User Experience | U2. Opt-out and complaint rate | Customers who opt out or complain ÷ customers contacted | Priya Nair (VP Customer Experience) | Weekly | Above 0.5%: pause the campaign |
| Business Outcome | B1. Annual churn rate | Customers lost in the last 12 months ÷ active customers (baseline 18%, target 14%) | Maya Chen (CDO) | Monthly, rolling 12 months | Not on track by month 6 (see Section 3): redesign |
| Business Outcome | B2. Retained customer value | Incremental retained customers × $340 lifetime value, measured against a holdout (Section 4) | Robert Hess (CFO) | Monthly | Below platform cost of about $22.3K/month: redesign or decommission |

**Causal links**

| Link | Label | Reason | Experiment that would validate it |
|---|---|---|---|
| M3 availability → O1 alert volume | Validated | Both measured on the same endpoint and the same capture window by existing pipelines | None needed |
| M1 recall → O1 alert volume | Assumed | Recall is measured on the labelled holdout, alert volume on live captures. Different population and window | Score the holdout and the live window at the same cutoff, compare the top-decile rate |
| O1 alert volume → U1 offer acceptance | Assumed | Acceptance is measured on the campaign population, not the alerted population | Log alerted customers and the offers they receive, compare against acceptance |
| U1 acceptance → B1 churn | Assumed | Accepting an offer is self-selected. Customers who accept may stay anyway | Randomized holdout, described in Section 4 |

### 1b. Offer generation (Track B)

| Layer | Metric | Calculation | Owner | Update frequency | Decision and action |
|---|---|---|---|---|---|
| Model / System | T1. Claim faithfulness | Offers whose stated benefits all appear in the retrieved policy text ÷ offers checked (offline evaluation; Lab 3 found unfaithful claims in development) | Maya Chen (CDO) | Each change to the prompt or policy corpus | Any unverified claim in a sampled batch: block release |
| Model / System | T2. Generation latency | p95 time from request to offer text | James Wu (VP Technology) | Daily | Above 2 s: investigate the retriever |
| Model Output | T3. Offers generated and passing the claim check | Offers that pass the checker ÷ offers generated, weekly | David Park (VP Marketing) | Weekly | Below 99%: hold the batch for review |
| Model Output | T4. Generic-fallback rate | Offers that fell back to generic wording ÷ offers generated | David Park (VP Marketing) | Weekly | Above 20%: the tier data is stale, check the system of record |
| User Experience | T5. Redemption rate | Offers redeemed ÷ offers sent (case baseline 6%) | David Park (VP Marketing) | Weekly | Below 6% for two weeks: revert to generic offers |
| User Experience | T6. Opt-out rate | As U2 | Priya Nair (VP Customer Experience) | Weekly | As U2 |
| Business Outcome | T7. Incremental revenue per offer | Revenue from redeemed offers minus control-group revenue, per offer sent | Robert Hess (CFO) | Monthly | Below the discount cost per offer: redesign |
| Business Outcome | T8. Discount cost | Discount value granted ÷ offers sent (case: 20% discount) | Robert Hess (CFO) | Monthly | Above 2% of revenue from the offer population: review depth |

---

## 2. Unit Economics

### 2a. Rate card (5 points)

Pulled 2026-12-01 with `aws pricing get-products --region us-east-1` and the `regionCode` filter. The full commands and descriptions are in `docs/lab7-rate-card.txt`.

| Resource | Usagetype | Rate | Description field (verbatim) |
|---|---|---|---|
| SageMaker hosting ml.t2.medium | USE1-Host:ml.t2.medium | $0.056 / hr | "$0.056 per Hosting ml.t2.medium hour in US East (N. Virginia)" |
| SageMaker processing ml.t3.medium | USE1-Processing:ml.t3.medium | $0.05 / hr | "$0.05 per Processing ml.t3.medium hour in US East (N. Virginia)" |
| Glue ETL | USE1-ETL-DPU-Hour | $0.44 / DPU-hr | "$0.44 per Data Processing Unit-Hour for AWS Glue ETL job" |
| CloudWatch custom metric, first 10,000 | CW:MetricMonitorUsage | $0.30 / metric-month | "$0.30 per metric-month for the first 10,000 metrics" |

The unfiltered API answer for custom metrics is $0.02. That is the "over 1,000,000 metrics" tier, which this platform does not reach. The description field is what distinguishes the tiers.

### 2b. Cost per 1,000 predictions, churn model (8 points)

Scoring is daily at 2.1M customers, as the handout specifies. (The case says weekly scores by Monday 6 AM. That conflict is noted in Section 5.)

**Monthly volume:** 2,100,000 × 30 = 63,000,000 predictions.

**Pipeline scale factor:** transactions per year at production = 0.72 × $3.2B ÷ $87 + 0.28 × $3.2B ÷ $112 = 26.48M + 8.00M = 34.48M orders. Measured sample = 163,255 transactions. Scale = 34.48M ÷ 163,255 = **211.2**.

**Four components (monthly churn cost, then per 1,000):**

| Component | Arithmetic | Monthly | Per 1,000 |
|---|---|---|---|
| Inference compute | 2 instances × 730 hr × $0.056 | $81.76 | $0.0013 |
| Feature Store online reads | 63,000,000 reads × $0.25 / 1M | $15.75 | $0.00025 |
| Data pipeline allocated to churn | Glue ETL $463.10 + crawler $0.51 + Feature Store writes $78.75 + S3 $0.09 + NAT $32.85 = $575.30, × 50% share | $287.65 | $0.0046 |
| Amortized training | $0.00147 per run ÷ 189M predictions per 90 days | ~$0 | ~$0 |
| **Total** | | **$385.17** | **$0.0061** |

**Glue derivation.** One measured pass (our own run, 123 s + 176 s on 2 workers) is 0.1661 DPU-hr. At scale: 0.1661 × 211.2 = 35.08 DPU-hr per daily run × $0.44 = $15.43 per run, × 30 runs = $463.10.

**Pipeline allocation.** The feature table is read by two systems, churn and offer generation, so the pipeline is split 50/50. The customer service agent does not use it.

**The zero component.** Amortized training is effectively zero. One retrain costs $0.00147 and is spread across 189M predictions per 90-day cycle. Training moved into the SageMaker training job rather than onto a laptop, so the cost is recorded, just tiny.

**Sensitivity to the weekly requirement.** If scoring is weekly (the case requirement), predictions fall to about 9.1M a month. The endpoint cost stays the same, so its per-1,000 cost rises to about $0.0090.

### 2c. Total platform cost (7 points)

Monthly, all three AI systems, from `docs/lab7-cost-model.csv` (17 rows, sum $22,311.91).

| Category | Monthly cost | Stated assumption |
|---|---|---|
| Compute (training) | $0.00 | One churn retrain per 90 days on spot ml.m5.large, about $0.0005 a month |
| Compute (inference) | $81.76 | Churn endpoint, 2 × ml.t2.medium. Track B and C hosting not priced (see below) |
| Data pipeline, storage and transfer | $591.09 | Glue daily run at 211× scale, Feature Store writes and reads, S3 at 3.8 GB, one NAT gateway |
| Third-party APIs and services (Bedrock) | $15,236.76 | Track B: 909,000 offers a month (top 10%, weekly), 2,000 in + 300 out tokens. Track C: 260,400 conversations a month (62% of 14,000 contacts a day), 3,000 in + 500 out. Sonnet 4.6 at $3.30 / $16.50 per million tokens (Bedrock regional: first-party $3/$15 plus the 10% premium stated in Anthropic's pricing doc) |
| Human labor, $80/hr | $6,400.00 | 40 hr ML platform operations, 20 hr offers analytics, 20 hr agent QA review (estimates) |
| Platform and tooling | $2.30 | 8 alarms at $0.10, 5 custom metrics at $0.30, MLflow App at $0 (serverless) |
| **Total** | **$22,311.91** | |

**Against the $85,000/month budget:** the platform uses 26.2% of it. That is a finding, not an error. The budget is not the constraint. Bedrock tokens (68% of the total) and human labor (29%) dominate, and the infrastructure lines are small. Decisions about how many offers to send and how much staff time to spend matter far more than the churn endpoint's hourly rate.

**Not priced:** a vector store for Track B's retrieval, and hosting for Track C's agent. Both would add to the total. I did not price them, because I could not verify a rate from the sources I checked.

### 2d. One cost optimization (5 points)

**Optimization:** replace the always-on real-time endpoint with a weekly batch job on one ml.m5.large. The case only requires weekly scores by Monday 6 AM.

**Before:** 2 × ml.t2.medium always on = $81.76 a month, plus $15.75 of online Feature Store reads.

**After:** the measured p50 latency (8,269 µs) × 2.1M customers = 4.82 hours per weekly run, serial upper bound. × $0.115/hr = $0.555 per run, × 4.33 runs a month = $2.40. Batch reads the offline store, so online reads go to zero.

**Saving:** $81.76 + $15.75 − $2.40 = **$95.11 a month**. That is 25% of the churn model's cost ($385.17 → $290.06) and 0.43% of the platform total ($22,311.91 → $22,216.80).

**Tradeoff checked against the Lab 6 SLOs:**
- **Availability SLO (99.5%):** no longer measured per request. It becomes "the weekly job completes before Monday 06:00 ET", measured by the job-state event. The 99.5% target does not survive as written.
- **Latency SLO (95% under 20 ms):** retires, because there are no real-time requests. Runbook B retires with it.
- **Prediction quality SLO and fairness SLO:** unchanged. They depend on the model, not the serving path.
- **Operational cost:** a customer whose behaviour changes mid-week gets no new score until the next run. The Lab 5 rationale for real-time scoring assumed same-day needs. The case answers that question: weekly is enough, so the rationale no longer holds.

**The real lesson.** Even a 97% cut to the endpoint changes the platform total by under half a percent. The large levers are the Bedrock token budget and staff time.

---

## 3. Executive Value Scorecard

### NorthStar AI Platform — Q4 2026 Value Scorecard

**Platform Summary.** The AI platform predicts which customers are likely to stop buying and sends them targeted retention offers. It was built to reduce the $128.5M a year lost to customers who leave, which is about 378,000 customers a year at roughly $340 each.

### Systems in Production

| System | Business Metric | Current Performance | vs. Target | Status |
|---|---|---|---|---|
| Churn Prediction | Customers lost per year (baseline 18%) | Not yet measured. Offline, the list would reach about 17% at the vendor-benchmark offer acceptance rate | Target 14% | **Action Required** |
| Churn Prediction | Predictions that stay fast and reliable | Measured: no failures in 1,201 test requests; typical response 8 ms, busiest hour 27 ms | Target: 95% of responses under 20 ms | **Watch** |
| Offer generation (second system, designed) | Offers redeemed (case baseline 6%) | Not deployed. Not measured | Not yet tested | **Watch** |

### Can We Hit the Stated Target?

**No, not with the current design.** The goal is to cut yearly churn from 18% to 14%. That means keeping 84,000 more customers a year.

- The list the model builds covers the top 10% of customers. Among the customers lost each year (378,000), the model's list captures about 31%, roughly 121,000 customers.
- To save 84,000 of those 121,000, the offer would have to win back **69% of the people it reaches**.
- Even if the model caught every customer it is allowed to contact, the offer would still need to win back 49%.
- Vendor benchmarks put discount offer acceptance at 17–21% (Chargebee benchmark data, a vendor source). At 17%, the program keeps about 20,600 customers a year. That moves the yearly rate to about **17%**, not 14%.

**What would close the gap:** a larger contact list (for example, the top 20%) would reach more of the people about to leave. That needs its own measurement before we can predict the result. Better offers would raise the win-back rate, but no measurement of that exists yet. The 14% target needs both changes, or a different goal.

**What is still good news.** Even at 17%, the program keeps about 20,600 customers a year, worth roughly $7M a year at the $340 value. The platform costs about $268K a year. The gross value is well above cost. The catch is that these customers would partly have stayed anyway, so the real figure depends on the attribution test below.

### Attribution

**Method:** a randomized holdout. Among the top 10% of customers each week, a random 20% receive no personalized offer, and the other 80% receive it. The holdout is assigned at scoring time and logged.

**Counterfactual:** the program the holdout receives is the current generic 20% discount, so the measured difference is the value of personalization. The model's list is compared against the retention team's current targeting in a second arm.

**Sample size:** about 3,700 customers per arm, to detect a 3-point difference in 90-day retention at 80% power (assumes a 30% base retention rate).

**Confidence: Low.** No holdout has been run. The 17% figure is a vendor benchmark, and the 0.32 recall is measured on a 10,000-customer lab sample.

### Investment Recommendation

| System | Recommendation | Rationale |
|---|---|---|
| Churn Prediction | **Redesign** | The 14% target is not reachable with a top-10% list. Keep the model, change the reach and offer design, and measure both before expanding spend. The platform costs about $22K a month, 26% of budget. |
| Offer generation (Track B) | **Hold** | Not deployed. Its redemption and faithfulness are unmeasured, and its Bedrock costs are the largest line in the platform. Deploy only after the holdout shows personalization beats the generic offer. |

### Open Questions

1. **Real-time or weekly scoring?** The handout asks for daily, the case for weekly. Weekly cuts the endpoint to about $2 a month. Confirm the requirement with the offers team.
2. **What share of lost customers does a top-20% list reach?** That number decides whether the 14% target is reachable. It needs a recall measurement at that cutoff.
3. **Bedrock token counts and exact Bedrock rate.** The rate is confirmed from Anthropic's doc with a stated 10% regional premium, but the official Bedrock row did not render. The total is sensitive to token counts, so measure real counts in a pilot.
4. **Retention offer effectiveness.** The 17% figure is a vendor benchmark. A randomized holdout in the first campaign replaces it with NorthStar's own number.

---

## 4. Value Methodology Note: Churn Prediction Retention Program

| Field | Value |
|---|---|
| 1. System name | Churn prediction and retention offers (Track A) |
| 2. Business objective | Reduce annual churn from 18% to 14% by contacting at-risk customers before they leave |
| 3. Value dimension | Revenue (retained customers × $340 lifetime value), with a cost side |
| 4. Primary metric | Incremental retained customers per month, measured against a randomized holdout |
| 5. Guardrail metrics | (a) Opt-out and complaint rate of contacted customers, owner Priya Nair; (b) Platform cost per 1,000 predictions, owner Robert Hess |
| 6. Attribution method | Randomized holdout: a random 20% of the top 10% each week receive no personalized offer |
| 7. Counterfactual | Today, a generic 20% discount goes to at-risk customers. Those customers redeem at 6% (case baseline). The holdout continues to receive that generic offer, so the difference is the value of personalization |
| 8. Measurement window | Rolling 90 days per cohort, reported monthly |
| 9. Time to observe outcome | 90 days, the label window. Reconciled with field 8: monthly reports show early return (purchase in the next 30 days) as a leading indicator, and the 90-day value is the decision number |
| 10. Confidence level | Low. No holdout has run. The 17% acceptance is a vendor benchmark |
| 11. Known confounders | Self-selection (customers who accept may stay anyway); seasonality (holiday promotions); the generic discount already retains some customers; tier mix (the model is weak on Gold and Platinum) |
| 12. Financial conversion | Value = (incremental retained customers × $340) − (discount cost per offer × offers sent) − platform cost (about $22.3K a month). Only the incremental part counts |
| 13. Metric owner and review cadence | David Park (VP Marketing) owns the metric. Reviewed monthly with Robert Hess (CFO), and quarterly with Maya Chen (CDO) |

---

## 5. Measurement Reflection

**Weakest assumption 1: flagged customers to annual churn.** The link from the model's top-10% recall to the count of annual churners is assumed. Recall is measured on a 90-day label over a 10,000-customer lab sample, and the case's 18% is an annual figure from 2.1M customers. Those are different populations and windows. The assumption is falsifiable: score three holdout cutoffs and check whether the recall at each stays in the 0.25–0.35 band. Each cutoff needs about 3,000 labelled customers for a useful estimate. Success is recall at or above 0.25 at every cutoff. This is an estimate, since the recall standard error at this sample size is roughly ±0.03.

**Weakest assumption 2: offer acceptance to churn reduction.** Accepting an offer is self-selected, so the link from acceptance to saved customers is assumed. The validating experiment is the randomized holdout in Section 3. Population: all top-10% customers each week. Duration: one full 90-day cycle. Sample size: about 3,700 per arm, detecting a 3-point difference at 80% power. Success: the offered group retains at least 3 points more than the holdout, with a 95% interval that excludes zero.

**Least observed layer: business outcome.** No holdout exists, so the platform cannot yet say whether a retained customer was caused by an offer. Missing data: an assignment log written at scoring time, and a monthly job that joins 90-day outcomes to it. My estimate is two to three weeks of engineering to build both, which I have not verified.

**Open conflict.** The handout's cost model assumes daily scoring; the case requires weekly scoring. The two give very different Glue and endpoint costs, and that should be settled with the offers team before the cost model is used for a budget decision.
