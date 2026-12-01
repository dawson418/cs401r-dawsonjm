import csv, math
# --- case inputs (northstar-scenario-overview.md)
customers=2.1e6; churn_annual=0.18; ltv=340
rev=3.2e9; store_share=0.72; online_share=0.28; aov_store=87; aov_online=112
orders_yr = store_share*rev/aov_store + online_share*rev/aov_online
# --- measured (our account, Cost Explorer Nov 2026 + our Glue run)
dataset_customers=9999; txn_sample=163255            # rows in northstar-raw-sample.csv minus header
scale = orders_yr/txn_sample                          # pipeline scale factor (assumes sample = 12 months)
etl_dpu_hr_pass = 0.166111                            # CE USE1-ETL-DPU-Hour, one pass = our run (123s+176s, 2 workers)
crawl_dpu_hr = 0.038277
rate_glue=0.44; rate_t2=0.056; rate_m5=0.115
fs_write_rate=1.25/1e6; fs_read_rate=0.25/1e6
preds_mo = customers*30                              # handout: scored daily
# --- rows
rows=[]
def row(item,cat,usage,unit,rate,cost,source,assump): rows.append([item,cat,f"{usage:.6g}",unit,f"{rate:.6g}" if isinstance(rate,(int,float)) else rate,f"{cost:.2f}",source,assump])
row("churn_training_spot_ml_m5_large","Compute (training)",0.01277778,"hr per run (CE TrSpt)",rate_m5,0.01277778*rate_m5/3,"CE usage + handout rate (on-demand upper bound)","One retrain per 90 days, so cost is spread over 3 months")
row("churn_endpoint_2x_ml_t2_medium","Compute (inference)",2*730,"instance-hr/mo",rate_t2,2*730*rate_t2,"AWS Price List API, USE1-Host:ml.t2.medium, pulled 2026-12-01","Two instances (champion + canary), always on, per Labs 5-6 architecture")
row("track_b_c_hosting","Compute (inference)",0,"-","-",0,"not deployed","Bedrock-hosted; vector store and agent hosting not priced (see scorecard open questions)")
etl_mo = etl_dpu_hr_pass*scale*30
row("glue_etl_transform_plus_feature_daily","Data pipeline, storage and transfer",etl_mo,"DPU-hr/mo",rate_glue,etl_mo*rate_glue,"CE USE1-ETL-DPU-Hour (one pass) x scale factor x 30 runs","Daily run at 2.1M customers, linear scaling by transactions (scale = %.1f)"%scale)
crawl_mo=crawl_dpu_hr*30
row("glue_crawler_daily","Data pipeline, storage and transfer",crawl_mo,"DPU-hr/mo",rate_glue,crawl_mo*rate_glue,"CE USE1-Crawler-DPU-Hour","Crawler not scaled by data volume")
fsw=preds_mo
row("feature_store_writes_daily","Data pipeline, storage and transfer",fsw,"WRU/mo",fs_write_rate,fsw*fs_write_rate,"CE USE1-FeatureStore:WriteRequestUnits (1 WRU per record, 9,999 for 9,999 records)","One write per customer per daily run")
row("feature_store_online_reads","Data pipeline, storage and transfer",preds_mo,"RRU/mo",fs_read_rate,preds_mo*fs_read_rate,"case + handout rate (1 read per prediction)","1 RRU per read; churn only")
s3_gb=3.8
row("s3_storage","Data pipeline, storage and transfer",s3_gb,"GB-mo",0.023,s3_gb*0.023,"S3 standard $0.023/GB-mo (handout)","Raw + processed + features scaled from 10k sample, 24-month retention")
row("nat_gateway","Data pipeline, storage and transfer",730,"hr",0.045,730*0.045,"handout rate, not verified via API","One NAT gateway always on")
offers_mo = 0.10*customers*(52/12)
tb_in=offers_mo*2000; tb_out=offers_mo*300
row("bedrock_track_b_offer_generation","Third-party APIs and services (Bedrock)",offers_mo,"offers/mo (top 10% weekly)",3.30/1e6,tb_in*3.30/1e6+tb_out*16.50/1e6,"Claude Sonnet 4.6 first-party $3/$15 per 1M tokens (platform.claude.com pricing doc) + 10% Bedrock regional-endpoint premium stated in the same doc = $3.30/$16.50","2,000 input + 300 output tokens per offer (assumed)")
conv_mo = 14000*0.62*30
tc_in=conv_mo*3000; tc_out=conv_mo*500
row("bedrock_track_c_service_agent","Third-party APIs and services (Bedrock)",conv_mo,"automated conversations/mo (62% of 14,000/day)",3.30/1e6,tc_in*3.30/1e6+tc_out*16.50/1e6,"Claude Sonnet 4.6 first-party $3/$15 per 1M tokens + 10% regional premium = $3.30/$16.50","3,000 input + 500 output tokens per conversation (assumed)")
row("ml_platform_ops_labor","Human labor (estimate at $80/hr)",40,"hr/mo",80,40*80,"estimate","Retraining, drift review, on-call (assumed)")
row("offers_analytics_labor","Human labor (estimate at $80/hr)",20,"hr/mo",80,20*80,"estimate","Campaign measurement, holdout reporting (assumed)")
row("agent_qa_review_labor","Human labor (estimate at $80/hr)",20,"hr/mo",80,20*80,"estimate","Transcript sampling for the automated service agent (assumed)")
row("cloudwatch_alarms","Platform and tooling",8,"alarms",0.10,8*0.10,"AWS Price List CW:AlarmMonitorUsage $0.10","Eight alarms as in Lab 6")
row("cloudwatch_custom_metrics","Platform and tooling",5,"metrics",0.30,5*0.30,"AWS Price List CW:MetricMonitorUsage first 10,000 tier $0.30 (NOT the $0.02 over-1M tier)","Five custom metrics published")
row("mlflow_app","Platform and tooling",1,"app",0,0,"handout: serverless MLflow App, no additional charge","Tracking server ($0.60/hr) deliberately not used")
total=sum(float(r[5]) for r in rows)
cats={}
for r in rows: cats[r[1]]=cats.get(r[1],0)+float(r[5])
with open('docs/lab7-cost-model.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(["line_item","category","usage_quantity","unit","rate_usd","monthly_cost_usd","source","assumption"]); w.writerows(rows)
print("TOTAL monthly", round(total,2))
for k,v in cats.items(): print(f"{v:>12.2f}  {k}")
print("share of 85k budget", round(total/85000*100,1),"%")
print("scale factor", round(scale,1), "orders/yr", round(orders_yr/1e6,2),"M")
# churn per 1000
churn_pipe = sum(float(r[5]) for r in rows if r[0] in ("glue_etl_transform_plus_feature_daily","glue_crawler_daily","feature_store_writes_daily","s3_storage","nat_gateway"))*0.5
endpoint=2*730*rate_t2; reads=preds_mo*fs_read_rate; train=0.01277778*rate_m5/3
churn_total = endpoint+reads+churn_pipe+train
per1000 = lambda c: c/preds_mo*1000
print("churn monthly", round(churn_total,2), "per 1000:", round(per1000(churn_total),2))
print("  inference per1000", round(per1000(endpoint),3), "reads", round(per1000(reads),3), "pipeline share", round(per1000(churn_pipe),3), "training", round(per1000(train),6))
# batch optimization: weekly batch on ml.m5.large
p50_us=8268.55; hours=p50_us/1e6*customers/3600
batch_run=hours*rate_m5; batch_mo=batch_run*52/12
print("batch hours/run", round(hours,2), "cost/run", round(batch_run,3), "cost/mo", round(batch_mo,2), "saving vs endpoint", round(endpoint-batch_mo,2), round((endpoint-batch_mo)/endpoint*100,1),"%")
opt_total = churn_total - endpoint - reads + batch_mo
print("optimized churn monthly", round(opt_total,2), "per1000", round(per1000(opt_total),2), "change %", round((opt_total-churn_total)/churn_total*100,1))
print("platform total after optimization", round(total - endpoint + batch_mo - reads,2))
# feasibility
base=churn_annual*customers; retained_needed=0.04*customers
recall=0.3212
flagged = recall*base
print("annual churners", base, "retain needed", retained_needed, "flagged at recall", round(flagged), "required save", round(retained_needed/flagged*100,1),"%")
ceiling=0.10/0.22
print("ceiling recall", round(ceiling,4), "max flagged", round(ceiling*base), "required save at ceiling", round(retained_needed/(ceiling*base)*100,1),"%")
for s in (0.17,0.21):
    kept=s*flagged; print("benchmark save",s,"retained",round(kept),"pp reduction",round(kept/customers*100,2),"new churn", round((churn_annual - kept/customers)*100,2))
