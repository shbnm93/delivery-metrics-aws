"""One bounded batch, shared by the local runner and AWS Lambda."""
import csv
import hashlib
import io
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Europe/Istanbul")
COLUMNS = ("order_id", "revision", "zone", "placed_day", "closed_day",
           "outcome", "elapsed_s", "quote_s", "late_flag")
MAX_BYTES = 16 * 1024 * 1024


def stamp(value):
    ts = datetime.fromisoformat(value)
    if ts.tzinfo is None or ts.microsecond:
        raise ValueError("need whole seconds and an offset")
    return ts


def normalize(row):
    oid, rev, zone = row["id"], row["revision"], row["zone"]
    quote, state = row["quoted_seconds"], row["outcome"]
    if not isinstance(oid, str) or not re.fullmatch(r"O[0-9]{6}", oid):
        raise ValueError("order id")
    if type(rev) is not int or not 1 <= rev <= 100:
        raise ValueError("revision")
    if type(quote) is not int or not 0 < quote <= 86400:
        raise ValueError("quote")
    if zone not in ("Kadikoy", "Besiktas", "Sisli") or state not in ("delivered", "cancelled"):
        raise ValueError("dimension")
    start, end, arrival = [stamp(row[k]) for k in ("placed", "closed", "received")]
    seconds = int((end - start).total_seconds())
    if not 0 <= seconds <= 86400 or arrival < end:
        raise ValueError("chronology")
    return (oid, rev, zone, start.astimezone(IST).date().isoformat(),
            end.astimezone(IST).date().isoformat(), state, seconds, quote,
            int((arrival - end).total_seconds() > 3600))


def prepare(raw):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("empty or oversized snapshot")
    seen, bad, counts = {}, [], {"input": 0, "replays": 0}
    for i, line in enumerate(raw.splitlines(), 1):
        counts["input"] += 1
        try:
            row = json.loads(line)
            record = normalize(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            bad.append(i)
            continue
        key = record[:2]
        if key in seen:
            if seen[key] != row:
                raise ValueError(f"conflicting revision {key}")
            counts["replays"] += 1
        else:
            seen[key] = row
    if not seen or len(bad) * 100 > counts["input"]:
        raise ValueError("rejected batch: invalid rows exceed 1%")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(COLUMNS)
    for k in sorted(seen):
        writer.writerow(normalize(seen[k]))
    counts.update(rejected_lines=bad, valid_versions=len(seen),
                  orders=len({k[0] for k in seen}))
    return buf.getvalue().encode(), counts


def transform(event, s3, bucket):
    digest = event["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("invalid snapshot identifier")
    obj = s3.get_object(Bucket=bucket, Key=f"raw/{digest}.jsonl")
    raw = obj["Body"].read(MAX_BYTES + 1)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("snapshot checksum mismatch")
    data, audit = prepare(raw)
    out = hashlib.sha256(data).hexdigest()
    prefix = f"curated/{out}/"
    # The data object is immutable by content. An audit outside the scan
    # prefix is the completion marker. No append on retries.
    s3.put_object(Bucket=bucket, Key=prefix+"orders.csv", Body=data, ContentType="text/csv")
    audit.update(prefix=prefix, sha256=digest, clean_sha256=out)
    s3.put_object(Bucket=bucket, Key=f"audit/{digest}/{out}.json",
                  Body=json.dumps(audit).encode(), ContentType="application/json")
    return audit


def handler(event, context):
    import boto3
    return transform(event, boto3.client("s3"), os.environ["BUCKET"])
