import hashlib
import io
import json
import unittest

from ingest import normalize, prepare, transform
from run import metrics, reference
from simulate import generate

BASE = dict(id="O123456", revision=1, zone="Sisli", placed="2026-11-01T20:58:00Z",
            closed="2026-11-01T21:12:00Z", received="2026-11-01T21:13:00Z",
            outcome="delivered", quoted_seconds=840)


def batch(*rows):
    return b"\n".join(json.dumps(r).encode() for r in rows)


class FakeS3:
    def __init__(self, data):
        self.objects = {"raw/" + hashlib.sha256(data).hexdigest() + ".jsonl": data}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body


class Delivery(unittest.TestCase):
    def test_midnight_and_exact_promise(self):
        before, after = reference(prepare(batch(BASE))[0])
        self.assertEqual((before["business_day"], before["placed"], before["handovers"],
                          before["on_time"]), ("2026-11-01", 1, 0, 1))
        self.assertEqual((after["business_day"], after["placed"], after["handovers"]),
                         ("2026-11-02", 0, 1))

    def test_revision_order_and_replays(self):
        cancel = dict(BASE, revision=2, outcome="cancelled")
        a, audit = prepare(batch(cancel, BASE, cancel))
        self.assertEqual(a, prepare(batch(BASE, cancel))[0])
        self.assertEqual(audit["replays"], 1)
        rows = reference(a)
        self.assertEqual(rows[0]["cancelled"], 1)
        self.assertIsNone(metrics(rows, "2026-11-01", "2026-11-02")["on_time_pct"])

    def test_conflicts_stop_the_batch(self):
        with self.assertRaisesRegex(ValueError, "conflict"):
            prepare(batch(BASE, dict(BASE, zone="Kadikoy")))

    def test_bad_rows_trip_threshold(self):
        with self.assertRaisesRegex(ValueError, "1%"):
            prepare(batch(BASE, dict(BASE, revision=True)))
        _, audit = prepare(batch(*([BASE]*99), {}))
        self.assertEqual(audit["rejected_lines"], [100])

    def test_explicit_time_zone_required(self):
        with self.assertRaises(ValueError):
            normalize(dict(BASE, placed="2026-11-01T18:02:00"))

    def test_invalid_clock(self):
        with self.assertRaises(ValueError):
            normalize(dict(BASE, received=BASE["placed"]))

    def test_weighted_ratio(self):
        rows = [dict(BASE, id=f"O{i:06}", quoted_seconds=500 if i else 840,
                     zone="Sisli" if i else "Kadikoy") for i in range(10)]
        k = metrics(reference(prepare(batch(*rows))[0]), "2026-11-01", "2026-11-02")
        self.assertEqual(k["on_time_pct"], 10)
        self.assertEqual(k["within_20_pct"], 100)

    def test_lambda_retry(self):
        raw = batch(BASE)
        store = FakeS3(raw)
        event = {"sha256": hashlib.sha256(raw).hexdigest()}
        first = transform(event, store, "test")
        expected = store.objects.copy()
        self.assertEqual(transform(event, store, "test"), first)
        self.assertEqual(store.objects, expected)
        self.assertEqual(len(expected), 3)

    def test_checksum_before_publication(self):
        store = FakeS3(batch(BASE))
        key = next(iter(store.objects))
        store.objects[key] = b"corrupt"
        with self.assertRaisesRegex(ValueError, "checksum"):
            transform({"sha256": key[4:-6]}, store, "test")
        self.assertEqual(len(store.objects), 1)

    def test_full_scenario(self):
        csv_bytes, audit = prepare(generate())
        self.assertEqual((audit["orders"], audit["replays"], len(audit["rejected_lines"])),
                         (14000, 700, 12))
        rows = reference(csv_bytes)
        self.assertEqual(sum(r["overnight"] for r in rows), 253)
        a = metrics(rows, "2026-11-01", "2026-11-14")
        b = metrics(rows, "2026-11-15", "2026-11-28")
        self.assertEqual((a["on_time_pct"], b["on_time_pct"], b["within_20_pct"]),
                         (68.54, 76.67, 55.87))
        self.assertGreater(b["mean_minutes"], a["mean_minutes"])


class CloudBoundary(unittest.TestCase):
    def test_athena_and_redshift_share_contract(self):
        from cloud import statements
        ddl, batch_sql = statements("test-bucket", "curated/"+"a"*64+"/",
                                    "orders_bbbbbbbbbbbb", "arn:aws:iam::123456789012:role/lab")
        self.assertIn("skip.header.line.count", ddl)
        self.assertIn("IGNOREHEADER 1", batch_sql[1])
        self.assertIn("CREATE TEMP TABLE", batch_sql[0])
        self.assertEqual(batch_sql[-1].lower().count("with "), 1)
        self.assertNotIn("{{", batch_sql[-1])

    def test_changed_cell_fails_comparison(self):
        from cloud import compare
        with self.assertRaisesRegex(ValueError, "row 1"):
            compare([{"placed": 4}], [["5"]], "warehouse")

    def test_invalid_sql_identifiers(self):
        from cloud import statements
        with self.assertRaises(ValueError):
            statements("test-bucket", "other/", "not valid", "wrong")

    def test_redshift_pagination(self):
        from cloud import redshift_rows
        from unittest.mock import Mock
        client = Mock()
        client.batch_execute_statement.return_value = {"Id": "main"}
        client.describe_statement.return_value = {
            "Status": "FINISHED", "SubStatements": [{"Id": "main:3"}]}
        client.get_paginator.return_value.paginate.return_value = [
            {"Records": [[{"stringValue": "A"}, {"longValue": 1}]]},
            {"Records": [[{"stringValue": "B"}, {"longValue": 2}]]}]
        self.assertEqual(redshift_rows(client, "wg", "db", ["select"]),
                         [["A", "1"], ["B", "2"]])

    def test_athena_failure_drops_only_catalog_table(self):
        from cloud import athena_rows
        from unittest.mock import Mock
        client = Mock()
        client.start_query_execution.return_value = {"QueryExecutionId": "xyz"}
        client.get_query_execution.side_effect = [
            {"QueryExecution": {"Status": {"State": s}}}
            for s in ("SUCCEEDED", "FAILED", "SUCCEEDED")]
        with self.assertRaises(RuntimeError):
            athena_rows(client, "db", "work", "s3://bucket/", "orders_abc", "ddl", "sql")
        self.assertEqual(client.start_query_execution.call_args.kwargs["QueryString"],
                         "DROP TABLE orders_abc")
