"""
Replay held-out customers against the live endpoint, one CSV row per request.

Data capture records every request, so this builds the comparison window the
Evidently job reads. One row per request on purpose: a multi-row payload is
captured as a single string and collapses the window to one record.

Rows are sampled WITHOUT replacement from the validation pool, so the window holds
distinct customers. Byte-identical repeats are what make a clean window look drifted
(see evidently_drift.py load_capture).

Usage:
    python monitoring/send_traffic.py --pool /private/tmp/.../traffic_pool.csv \
        --n 1000 --endpoint northstar-churn-prod
"""

import argparse
import collections
import concurrent.futures as cf

import boto3
import pandas as pd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", required=True)
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--endpoint", default="northstar-churn-prod")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()

    pool = pd.read_csv(args.pool)
    if args.n > len(pool):
        raise SystemExit(f"pool has {len(pool)} rows, asked for {args.n}")
    rows = pool.sample(n=args.n, random_state=args.seed, replace=False)
    payloads = [",".join(repr(float(v)) for v in r) for r in rows.itertuples(index=False)]

    rt = boto3.client("sagemaker-runtime", region_name=args.region)

    def send(body: str) -> str:
        resp = rt.invoke_endpoint(EndpointName=args.endpoint, ContentType="text/csv",
                                  Body=body)
        resp["Body"].read()
        return resp["InvokedProductionVariant"]

    counts = collections.Counter()
    errors = 0
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for fut in cf.as_completed([ex.submit(send, p) for p in payloads]):
            try:
                counts[fut.result()] += 1
            except Exception as exc:  # keep going; report at the end
                errors += 1
                last = exc
    print(f"sent {len(payloads)} single-row requests to {args.endpoint}")
    print(f"served by variant: {dict(counts)}   errors: {errors}")
    if errors:
        print(f"last error: {last}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
