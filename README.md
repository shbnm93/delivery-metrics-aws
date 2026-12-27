# Delivery metrics · The promise gap

**Would you call this a service improvement?** Across 14,000 synthetic grocery orders, the share delivered on time rose by 8.13 percentage points. Meanwhile, the average customer waited 1.27 minutes longer.

![Two-period comparison of the on-time rate and delivery within 20 minutes](docs/promise.svg)

The question matters for a delivery marketplace. A longer checkout estimate can improve the headline KPI even when operations slow down. This controlled simulation is independent of any employer. It contains no company data.

## Decision

In Kadıköy I deliberately changed two things halfway through November: the quoted time increased from 20 to 28 minutes and the simulated mean delivery time increased by four minutes. The other two zones kept their original distributions.

| Zone | On time, Nov 1–14 → 15–28 | Within 20 min | Mean minutes |
|---|---:|---:|---:|
| Kadıköy | 70.29% → 93.61% | 70.29% → 30.47% | 17.93 → 21.98 |
| Beşiktaş | 77.20% → 77.63% | 77.20% → 77.63% | 17.00 → 17.02 |
| Şişli | 58.46% → 58.95% | 58.46% → 58.95% | 19.13 → 18.97 |

**Recommendation.** Keep the promise metric to monitor trust, but pair it with a fixed speed threshold and the average quote. Investigate the Kadıköy slowdown before expanding the new estimates. A real rollout would also need checkout conversion, availability and staffing data. Only placed orders appear here, so this exercise cannot tell us how many customers abandoned checkout.

## Reproduce in under a minute

Use Python 3.12 with the IANA time zone database (install tzdata if necessary). No account, containers or external data required for the default run.

```sh
python run.py --seed
python run.py --zone Kadikoy
python -m unittest -v
python report.py
python cloud.py
```

Inspect build/summary.json for the audit and comparisons, build/daily.json for the 87 date-zone rows, and [metrics.json](metrics.json) for the machine-readable contract. The final command only prints SQL. The [AWS runbook](aws/README.md) explains the optional billable integration.

## How the numbers stay comparable

```mermaid
flowchart LR
    A[Synthetic events] --> B[Python validator]
    B --> C[SQLite reference]
    B --> D[dbt on Postgres]
    A --> E[S3 raw]
    E --> F[Lambda]
    F --> G[S3 curated]
    G --> H[Athena]
    G --> I[Redshift COPY]
    H --> J{Parity check}
    I --> J
    C --> J
    J --> K[Verified KPI rows]
```

- **Source.** Full snapshots of terminal orders, shuffled and expressed in UTC. An order and revision identify an event. Identical retries collapse. Conflicting versions stop the batch. The highest valid revision wins even if it arrives first.
- **Audit.** 14,992 messages include 700 exact replays and 12 malformed records. The 14,280 valid versions resolve to 14,000 orders, including 13,305 deliveries and 695 cancellations. The validator records rejected line numbers and stops above 1% invalid. An invalid correction can leave a previous valid version in force. A real feed would quarantine the affected order and request a resend.
- **Clocks.** 554 final updates arrived more than one hour late. Business dates use Europe/Istanbul. For 253 overnight deliveries, demand belongs to the placement day and handover volume to the following day. November 29 has handovers from the last placement cohort. Arrival time never determines the KPI day.
- **Metrics.** A quote is met if delivery elapsed time is at most the quoted seconds. The speed measure holds the same orders to 1,200 seconds. Both exclude cancellations. Combine numerator and denominator totals before dividing. Zero denominators produce null. Each contract entry records owner, definition, numerator, denominator and scale. Rates are percentages. The difference between two displayed rates is in percentage points.
- **Controls.** Run the [unit tests](test_delivery.py) for retries, malformed data, conflicts, cancellation revisions, midnight delivery, weighted ratios and cloud adapter behavior. The [dbt tests](tests) separately check balance and coverage. Amazon service calls use test doubles locally. No live AWS benchmark is claimed.

## Run the warehouse

Use a dedicated, empty PostgreSQL 16 sandbox. Set PGHOST, PGPORT, PGUSER, PGPASSWORD and PGDATABASE. The profile builds the delivery_lab schema. The full refresh replaces demo models in that schema.

```sh
python -m pip install dbt-core==1.10.11 dbt-postgres==1.9.1
python run.py --seed
dbt build --profiles-dir . --full-refresh
```

The [CI workflow](.github/workflows/checks.yml) compares every PostgreSQL result with SQLite. Both read the same SQL models. The cloud runner flattens their CTEs to avoid nested WITH statements in Redshift. For manual orchestration, place [the DAG](dags/delivery.py) in Airflow 2.11, set DELIVERY_ROOT to the writable checkout and make Python and dbt available on the worker. Trigger delivery_snapshot manually. It tests, stages and builds the fixed snapshot. No scheduler or cloud access is required by default.

## Scope

This is a correctness exercise with a small in-memory snapshot. It does not measure distributed throughput. For continuous ingestion, partition the landing data by arrival time, rebuild both old and new business-date partitions for corrected orders and publish only after comparison with an independently reconciled order ledger. The shared SQL limits definition drift but cannot detect a business-rule mistake shared by all engines. The hand-calculated boundary tests cover that risk.
