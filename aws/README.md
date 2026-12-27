# AWS runbook

The default run is **offline**. No account or cloud spend is necessary. The cloud path uses real boto3 clients on explicit opt-in. It has been exercised locally with test doubles. A successful live run requires both comparison messages and a new verified object. This repository provides no evidence of a live deployment.

## 1. Sandbox prerequisites

Use a dedicated, authorized AWS sandbox in one region. Storage, scans, logging and Redshift compute may cost money. Set a budget and a scan limit on a dedicated Athena workgroup first. Use temporary credentials with the CLI. Do not put keys in this project.

Provide an existing packaging bucket, Glue sandbox database, Athena workgroup (engine 3, S3 query results), and Redshift Serverless workgroup/database with temporary table access. The stack only creates a private lifecycle-managed S3 bucket, an execution role and the Lambda function. It deliberately does not provision a warehouse. For this small batch the Lambda is called synchronously to keep completion and retry behavior observable.

## 2. Prepare and review

From the repository root, using AWS CLI v2, Python 3.12 and boto3:

```sh
python -m pip install boto3
mkdir -p build
python -m zipfile -c build/ingest.zip ingest.py
aws cloudformation package --template-file aws/stack.yml --s3-bucket "$PACKAGING_BUCKET" --output-template-file build/packaged.yml
aws cloudformation validate-template --template-body file://build/packaged.yml
aws cloudformation deploy --template-file build/packaged.yml --stack-name delivery-lab --capabilities CAPABILITY_IAM
aws cloudformation describe-stacks --stack-name delivery-lab --query 'Stacks[0].Outputs'
```

Set BUCKET and FUNCTION to the returned Bucket and FunctionName values. Use a dedicated Redshift COPY role attached to the namespace with bucket listing and read access to curated objects in this bucket. Set COPY_ROLE to that role ARN. The CLI caller requires upload to raw/ and verified/, Lambda invocation, Athena query and results access, Glue create/read/drop table on the sandbox database, S3 access for Athena inputs and results, Redshift Data API batch/describe/read permissions and Redshift Serverless GetCredentials. Do not reuse production credentials.

## 3. Validate parity

Set GLUE_DB, ATHENA_GROUP, RS_WORKGROUP and RS_DB to the provisioned names. Choose the region using AWS_DEFAULT_REGION. The workgroup must allow output to the dedicated results prefix or have its own accessible results bucket.

```sh
python cloud.py                 # inspect generated SQL, no AWS calls
python cloud.py --execute       # opt-in, billable
```

A content-addressed JSONL object goes into raw/. Lambda verifies the checksum, validates terminal events and writes a single sorted CSV to a hash-specific directory. Its audit is written last, outside that directory. CSV fields are constrained to codes, ISO dates and integers, so this example needs no quoted fields. For unbounded data use partitioned Parquet and a manifest rather than this in-memory 16 MiB microbatch.

Athena reads the CSV through a temporary-use external catalog table, then drops just that table. Redshift performs CREATE TEMP, COPY and SELECT in one Data API batch. Both queries use identical SQL and both must agree cell by cell with SQLite before verified/ receives a result. The serving artifact is the verified JSON, not a persistent Redshift table. The temporary table uses automatic distribution and order/revision sort keys. Measure query plans and scan bytes before adopting those choices at scale.

## 4. Failure and cleanup

Inspect query IDs printed by the runner. An interrupted DDL request may leave an orders_ catalog table. Remove only the exact table for that run. On a timeout inspect and cancel active jobs before retrying. A failed comparison never writes a success marker. Retrying may add query results, logs and a new verified artifact but does not multiply orders.

After the experiment, empty only the dedicated demo bucket or wait for lifecycle expiry, then delete the delivery-lab stack. Remove only the associated packaging object, Lambda log group and scratch outputs. Review any COPY grants you added and release separately provisioned resources. The stack cannot stop or remove an existing Redshift workgroup.
