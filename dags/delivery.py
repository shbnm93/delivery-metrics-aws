"""Optional Airflow 2.11 manual replay. Place this file in the DAG folder."""
import os
from datetime import datetime, timezone

from airflow import DAG
from airflow.operators.bash import BashOperator

root = os.environ.get("DELIVERY_ROOT", "/opt/delivery")
with DAG("delivery_snapshot", start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
         schedule=None, catchup=False, max_active_runs=1, default_args={"retries": 1}) as dag:
    checks = BashOperator(task_id="contract_checks", cwd=root, bash_command="python -m unittest -q")
    stage = BashOperator(task_id="build_snapshot", cwd=root, bash_command="python run.py --seed")
    build = BashOperator(task_id="warehouse", cwd=root,
                         bash_command="dbt build --profiles-dir . --full-refresh")
    checks >> stage >> build
