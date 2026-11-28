"""
Export the Lab 6 drift baseline and a held-out traffic pool from the Lab 2 feature set.

Reads the features/customers/ Parquet written by the feature-engineer Glue job,
reproduces the exact train/validation split the Lab 4 training job used
(models/churn/churn_model.py: test_size=0.30, random_state=42, stratify=churn_label),
and writes:

  monitoring/baseline/baseline.csv   the TRAINING customers, the 11 endpoint features,
                                     FEATURE_COLUMNS order, header row, no label
  <pool path>                        the VALIDATION customers (never trained on), same
                                     11 columns, used only as replay traffic by
                                     send_traffic.py. Kept out of git.

Usage:
    python monitoring/export_baseline.py --bucket northstar-dev-data-<account> \
        --traffic-pool /private/tmp/.../traffic_pool.csv
"""

import argparse
import os
import pathlib
import sys
import tempfile

import boto3
import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models.churn.churn_model import FEATURE_COLUMNS, LABEL, TIER_COLUMN  # noqa: E402

SEED = 42


def load_features(bucket: str, prefix: str, local: str) -> pd.DataFrame:
    s3 = boto3.client("s3")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".parquet"):
                keys.append(obj["Key"])
    if not keys:
        sys.exit(f"FATAL: no parquet under s3://{bucket}/{prefix}")
    frames = []
    for i, k in enumerate(keys):
        dst = os.path.join(local, f"part-{i}.parquet")
        s3.download_file(bucket, k, dst)
        frames.append(pd.read_parquet(dst))
    return pd.concat(frames, ignore_index=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--features-prefix", default="features/customers/")
    ap.add_argument("--traffic-pool", required=True,
                    help="Where to write the held-out replay pool (keep it out of git)")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        df = load_features(args.bucket, args.features_prefix, tmp)

    if TIER_COLUMN not in df.columns:
        df[TIER_COLUMN] = "unknown"
    X = df[FEATURE_COLUMNS].astype(float)
    y = df[LABEL].astype(int)
    tiers = df[TIER_COLUMN].astype(str)
    X_tr, X_val, _y_tr, _y_val, _t_tr, _t_val = train_test_split(
        X, y, tiers, test_size=0.30, random_state=SEED, stratify=y)

    base = ROOT / "monitoring" / "baseline" / "baseline.csv"
    base.parent.mkdir(parents=True, exist_ok=True)
    X_tr.to_csv(base, index=False)
    X_val.to_csv(args.traffic_pool, index=False, header=False)

    print(f"feature rows     : {len(df):,}")
    print(f"baseline (train) : {len(X_tr):,} rows x {X_tr.shape[1]} features -> {base}")
    print(f"traffic pool     : {len(X_val):,} rows (validation, unseen) -> {args.traffic_pool}")
    print(f"positive rate    : train {y.loc[X_tr.index].mean():.3f}  val {y.loc[X_val.index].mean():.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
