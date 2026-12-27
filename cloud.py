"""Optional AWS end-to-end comparison, explicitly invoked with --execute."""
import argparse
import hashlib
import json
import os
import re
import time
from uuid import uuid4

from ingest import prepare
from run import query, reference
from simulate import generate


def statements(bucket, prefix, table, role):
    if not (re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
            and re.fullmatch(r"curated/[a-f0-9]{64}/", prefix)
            and re.fullmatch(r"orders_[a-f0-9]{12}", table)
            and re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+", role)):
        raise ValueError("invalid SQL parameters")
    uri = f"s3://{bucket}/{prefix}"
    columns = ("order_id varchar(7), revision int, zone varchar(16), "
               "placed_day varchar(10), closed_day varchar(10), outcome varchar(10), "
               "elapsed_s int, quote_s int, late_flag int")
    athena = (f"CREATE EXTERNAL TABLE {table} ({columns}) "
              f"ROW FORMAT DELIMITED FIELDS TERMINATED BY ',' STORED AS TEXTFILE "
              f"LOCATION '{uri}' TBLPROPERTIES ('skip.header.line.count'='1')")
    redshift = [
        f"CREATE TEMP TABLE {table} ({columns}) DISTSTYLE AUTO SORTKEY (order_id, revision)",
        f"COPY {table} FROM '{uri}orders.csv' IAM_ROLE '{role}' CSV IGNOREHEADER 1",
        query(table)]
    return athena, redshift


def wait_for(fetch, status, success):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        info = fetch()
        state = status(info)
        if state == success:
            return info
        if state in ("FAILED", "CANCELLED", "ABORTED"):
            raise RuntimeError(str(info.get("Error") or info.get("Status")))
        time.sleep(1)
    raise TimeoutError("Check query history and cancel running queries before retrying")


def athena_rows(client, database, workgroup, output, table, ddl, sql):
    def run(statement):
        qid = client.start_query_execution(
            QueryString=statement, QueryExecutionContext={"Database": database},
            WorkGroup=workgroup, ResultConfiguration={"OutputLocation": output}
        )["QueryExecutionId"]
        print("Athena query", qid)
        wait_for(lambda: client.get_query_execution(QueryExecutionId=qid)["QueryExecution"],
                 lambda result: result["Status"]["State"], "SUCCEEDED")
        return qid
    run(ddl)
    try:
        rid = run(sql)
        pages = client.get_paginator("get_query_results").paginate(QueryExecutionId=rid)
        records = [[cell.get("VarCharValue") for cell in row["Data"]]
                   for page in pages for row in page["ResultSet"]["Rows"]]
        return records[1:]  # Athena sends a header row once.
    finally:
        run(f"DROP TABLE {table}")


def redshift_rows(client, workgroup, database, sql):
    batch = client.batch_execute_statement(
        WorkgroupName=workgroup, Database=database, Sqls=sql)["Id"]
    print("Redshift batch", batch)
    detail = wait_for(lambda: client.describe_statement(Id=batch),
                      lambda result: result["Status"], "FINISHED")
    select_id = detail["SubStatements"][-1]["Id"]
    pages = client.get_paginator("get_statement_result").paginate(Id=select_id)
    return [[str(next(iter(field.values()))) for field in record]
            for page in pages for record in page["Records"]]


def compare(expected, actual, label):
    if len(actual) != len(expected):
        raise ValueError(f"{label}: unexpected row count")
    for i, (want, got) in enumerate(zip(expected, actual)):
        if [str(v) for v in want.values()] != got:
            raise ValueError(f"{label}: mismatch at row {i + 1}")
    print(f"{label}: {len(actual)} rows agree with the reference")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="use provisioned AWS resources")
    args = parser.parse_args()
    raw = generate()
    clean, local = prepare(raw)
    expected = reference(clean)
    digest = hashlib.sha256(raw).hexdigest()
    out = hashlib.sha256(clean).hexdigest()
    table = "orders_" + uuid4().hex[:12]
    if not args.execute:
        ddl, batch = statements("example-bucket", f"curated/{out}/", table,
                                "arn:aws:iam::000000000000:role/demo")
        print("OFFLINE. No AWS requests.\n", ddl, *batch, sep="\n")
        return
    import boto3
    bucket, fn, glue, wg, rs, db, role = [os.environ[k] for k in
        ("BUCKET", "FUNCTION", "GLUE_DB", "ATHENA_GROUP", "RS_WORKGROUP", "RS_DB", "COPY_ROLE")]
    ddl, batch = statements(bucket, f"curated/{out}/", table, role)
    s3 = boto3.client("s3")
    s3.put_object(Bucket=bucket, Key=f"raw/{digest}.jsonl", Body=raw)
    response = boto3.client("lambda").invoke(
        FunctionName=fn, InvocationType="RequestResponse",
        Payload=json.dumps({"sha256": digest}).encode())
    if response.get("FunctionError"):
        raise RuntimeError("Lambda failed. Inspect its CloudWatch logs.")
    audit = json.load(response["Payload"])
    if (audit.get("clean_sha256") != out or audit.get("sha256") != digest
            or any(audit.get(k) != v for k, v in local.items())):
        raise ValueError("Lambda/local audit mismatch")
    athena = athena_rows(boto3.client("athena"), glue, wg,
                         f"s3://{bucket}/results/", table, ddl, batch[-1])
    compare(expected, athena, "Athena")
    warehouse = redshift_rows(boto3.client("redshift-data"), rs, db, batch)
    compare(expected, warehouse, "Redshift")
    s3.put_object(Bucket=bucket, Key=f"verified/{out}/{table}.json",
                  Body=json.dumps({"audit": audit, "daily": expected}).encode(),
                  ContentType="application/json")


if __name__ == "__main__":
    main()
