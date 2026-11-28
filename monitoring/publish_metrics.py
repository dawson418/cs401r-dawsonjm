"""
Publish the Lab 6 custom CloudWatch metrics from the laptop.

Runs AFTER a drift job completes. The processing container pins an older urllib3
after the Evidently install, so put-metric-data from inside the job fails. Publishing
from here avoids that and keeps the job's IAM role write-limited to monitoring/.

Publishes to namespace NorthStar/ChurnModel:

  DriftDetected                  Count. Number of features flagged by the run in
                                 drift_violations.json (dimension: EndpointName).
  ChurnAlertVolume               Count. Champion predictions in the last --window-hours
                                 with score >= --alert-cutoff. Business proxy for daily
                                 churn alert volume (dimension: EndpointName).
  GlueJobRunSucceeded            1 if the job's most recent run SUCCEEDED, else 0
                                 (dimension: JobName). Pipeline layer backup.

Usage:
    python monitoring/publish_metrics.py --bucket northstar-dev-data-<account> \
        --job nsc-evidently-<ts> --endpoint northstar-churn-prod
"""

import argparse
import datetime as dt
import json
import sys

import boto3

NS = "NorthStar/ChurnModel"
GLUE_JOBS = ["northstar-dev-transform", "northstar-dev-feature-engineer"]


def read_violations(s3, bucket: str, job: str) -> dict:
    key = f"monitoring/reports/{job}/drift_violations.json"
    return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())


def churn_alert_volume(s3, bucket: str, endpoint: str, variant: str,
                       hours: int, cutoff: float) -> tuple[int, int]:
    """Count captured predictions in the window at or above the cutoff.

    Returns (alerts, scored). Capture lands asynchronously, so this sees only what
    has already been written.
    """
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    prefix = f"datacapture/{endpoint}/{variant}/"
    alerts = scored = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["LastModified"] < since or not obj["Key"].endswith(".jsonl"):
                continue
            body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read().decode()
            for line in body.splitlines():
                if not line.strip():
                    continue
                try:
                    score = float(json.loads(line)["captureData"]["endpointOutput"]["data"])
                except (KeyError, ValueError, json.JSONDecodeError):
                    continue
                scored += 1
                alerts += score >= cutoff
    return alerts, scored


def last_run_succeeded(glue, job: str) -> int:
    runs = glue.get_job_runs(JobName=job, MaxResults=1).get("JobRuns", [])
    return 1 if runs and runs[0]["JobRunState"] == "SUCCEEDED" else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--job", required=True, help="drift processing job name")
    ap.add_argument("--endpoint", default="northstar-churn-prod")
    ap.add_argument("--variant", default="champion")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--window-hours", type=int, default=24)
    ap.add_argument("--alert-cutoff", type=float, default=0.5,
                    help="Churn score at or above which a prediction raises an alert")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    s3 = boto3.client("s3", region_name=args.region)
    glue = boto3.client("glue", region_name=args.region)
    cw = boto3.client("cloudwatch", region_name=args.region)

    v = read_violations(s3, args.bucket, args.job)
    alerts, scored = churn_alert_volume(s3, args.bucket, args.endpoint, args.variant,
                                        args.window_hours, args.alert_cutoff)
    data = [
        {"MetricName": "DriftDetected", "Unit": "Count",
         "Value": float(v["violation_count"]),
         "Dimensions": [{"Name": "EndpointName", "Value": args.endpoint}]},
        {"MetricName": "ChurnAlertVolume", "Unit": "Count",
         "Value": float(alerts),
         "Dimensions": [{"Name": "EndpointName", "Value": args.endpoint}]},
    ]
    for job in GLUE_JOBS:
        data.append({"MetricName": "GlueJobRunSucceeded", "Unit": "Count",
                     "Value": float(last_run_succeeded(glue, job)),
                     "Dimensions": [{"Name": "JobName", "Value": job}]})

    print(f"drift run {args.job}: violations={v['violation_count']} "
          f"captured={v['captured_records']} underpowered={v['underpowered_window']}")
    print(f"churn alerts: {alerts} of {scored} {args.variant} predictions "
          f"in the last {args.window_hours} h (cutoff {args.alert_cutoff})")
    for d in data:
        print(f"  {d['MetricName']:<22} {d['Value']:>6.1f}  "
              f"{','.join(x['Value'] for x in d['Dimensions'])}")
    if args.dry_run:
        print("dry run: nothing published")
        return 0
    cw.put_metric_data(Namespace=NS, MetricData=data)
    print(f"published {len(data)} datapoints to {NS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
