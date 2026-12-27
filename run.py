"""Local reference run and metric service. Python 3.11+, no dependencies."""
import argparse
import csv
import io
import json
import sqlite3
from pathlib import Path

from ingest import COLUMNS, prepare
from simulate import generate

ROOT = Path(__file__).resolve().parent
CONTRACT = json.loads((ROOT / "metrics.json").read_text())


def render(model, source):
    template = (ROOT / "models" / (model + ".sql")).read_text()
    parent = "raw_orders" if model == "orders" else "orders"
    return template.replace("{{ ref('" + parent + "') }}", source).strip()


def query(source):
    # Redshift does not allow nested WITH. Use sibling CTEs for the cloud query.
    orders = render("orders", source)
    ranking, latest = orders.split(")\nselect ", 1)
    daily = render("daily", "latest").split("with facts as (", 1)[1]
    return (ranking + "), latest as (select " + latest + "), facts as (" +
            daily + " order by business_day, zone")


def reference(data):
    with sqlite3.connect(":memory:") as conn:
        types = ["text", "integer", "text", "text", "text", "text", "integer", "integer", "integer"]
        conn.execute("create table raw_orders (" + ",".join(f"{c} {t}" for c, t in zip(COLUMNS, types)) + ")")
        stream = csv.reader(io.StringIO(data.decode()))
        if tuple(next(stream)) != COLUMNS:
            raise ValueError("unexpected columns")
        conn.executemany("insert into raw_orders values (?,?,?,?,?,?,?,?,?)", stream)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(query("raw_orders"))]
        n = conn.execute("select count(distinct order_id) from raw_orders").fetchone()[0]
        if (sum(r["placed"] for r in rows) != n or
            sum(r["handovers"] - r["cohort_delivered"] for r in rows) or
            any(r["placed"] != r["cancelled"] + r["cohort_delivered"] or
                max(r["within_20"], r["on_time"]) > r["cohort_delivered"] for r in rows)):
            raise ValueError("daily reconciliation failed")
        return rows


def metrics(rows, start, end, zone=None):
    chosen = [r for r in rows if start <= r["business_day"] <= end and
              (zone is None or r["zone"] == zone)]
    if not chosen:
        raise ValueError("no matching days or zone")

    def total(field):
        return sum(r[field] for r in chosen)

    result = {}
    for metric, (_, _, num, den, scale) in CONTRACT["metrics"].items():
        divisor = total(den) if den else 1
        result[metric] = round(total(num)*scale/divisor, 2) if divisor else None
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--zone", choices=["Kadikoy", "Besiktas", "Sisli"])
    parser.add_argument("--seed", action="store_true", help="also write the dbt input")
    args = parser.parse_args()
    raw = generate()
    clean, audit = prepare(raw)
    rows = reference(clean)
    out = ROOT / "build"
    out.mkdir(exist_ok=True)
    if args.seed:
        (ROOT / "seeds").mkdir(exist_ok=True)
        (ROOT / "seeds/raw_orders.csv").write_bytes(clean)
    summary = {"version": CONTRACT["version"], "audit": audit,
               "overnight": sum(r["overnight"] for r in rows),
               "delayed_updates": sum(r["delayed_updates"] for r in rows),
               "zones": {}}
    for zone in [None, "Besiktas", "Kadikoy", "Sisli"]:
        summary["zones"][zone or "All"] = [
            metrics(rows, "2026-11-01", "2026-11-14", zone),
            metrics(rows, "2026-11-15", "2026-11-28", zone)]
    for name, data in [("daily", rows), ("summary", summary)]:
        tmp = out / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2)+"\n")
        tmp.replace(out / (name + ".json"))
    print(json.dumps(summary if not args.zone else summary["zones"][args.zone], indent=2))


if __name__ == "__main__":
    main()
