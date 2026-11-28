"""
Log one Evidently drift run to the Lab 3 MLflow App, in the northstar-drift experiment.

CloudWatch answers "what is drift right now". MLflow keeps every drift run next to the
training run it is compared against, so a retrain decision can be traced back to data.

Reads the reports the processing job wrote to S3, so run it after the job completes:

    python monitoring/log_drift_mlflow.py --job nsc-evidently-<ts> \
        --bucket northstar-dev-data-<account> \
        --app-arn arn:aws:sagemaker:us-east-1:<account>:mlflow-app/<id>

Needs: pip install mlflow sagemaker-mlflow (without sagemaker-mlflow the error is confusing).
"""

import argparse
import json
import pathlib
import sys
import tempfile

import boto3
import mlflow

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORTS = ROOT / "monitoring" / "reports"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True, help="processing job name, e.g. nsc-evidently-1763...")
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--app-arn", required=True)
    ap.add_argument("--variant", default="champion")
    ap.add_argument("--experiment", default="northstar-drift")
    args = ap.parse_args()

    s3 = boto3.client("s3")
    prefix = f"monitoring/reports/{args.job}/"
    job_dir = REPORTS / args.job
    job_dir.mkdir(parents=True, exist_ok=True)
    for name in ("drift_violations.json", "drift_report.html"):
        s3.download_file(args.bucket, prefix + name, str(job_dir / name))

    s = json.loads((job_dir / "drift_violations.json").read_text())

    mlflow.set_tracking_uri(args.app_arn)
    mlflow.set_experiment(args.experiment)
    with mlflow.start_run(run_name=f"drift-{args.job}"):
        mlflow.log_params({
            "baseline_records": s["baseline_records"],
            "captured_records": s["captured_records"],
            "variant": args.variant,
            "processing_job": args.job,
        })
        for feat, d in s["per_feature"].items():
            mlflow.log_metric(f"{d['method']}_{feat}", d["value"])
        mlflow.log_metric("violation_count", s["violation_count"])
        mlflow.log_metric("underpowered_window", int(s["underpowered_window"]))
        mlflow.log_artifact(str(job_dir / "drift_report.html"))
    print(f"logged drift-{args.job} to experiment {args.experiment}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
