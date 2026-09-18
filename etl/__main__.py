"""Command line.

    python -m etl generate                      # write synthetic source files to data/incoming
    python -m etl run                           # extract -> validate -> transform -> load -> report
    python -m etl run --resume <run_id>         # continue a failed run from its checkpoints
    python -m etl runs                          # run history
    python -m etl trace INV-EU000031            # where every line of a document came from / why it was rejected
"""
import argparse
import datetime as dt
import sys

import pandas as pd

from . import warehouse
from .generate import generate
from .runner import run

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 20)


def cmd_generate(args):
    stats = generate(args.out, seed=args.seed)
    print(f"wrote source files to {args.out}: {stats}")


def cmd_run(args):
    result = run(args.incoming, args.warehouse, args.runs, dt.date.fromisoformat(args.run_date), resume=args.resume,
                 force=args.force, fail_at=args.fail_at, reports_dir=args.out)
    if result["status"] == "success":
        print(f"\nreports and extracts in {args.out}/{result['run_id']}/")
    sys.exit(0 if result["status"] in ("success", "skipped") else 1)


def cmd_runs(args):
    conn = warehouse.connect(args.warehouse)
    print(pd.read_sql_query("""SELECT r.run_id, r.status, r.started_at, r.finished_at,
                                      GROUP_CONCAT(s.stage || ':' || s.status, ' ') AS stages, r.message
                               FROM etl_run r LEFT JOIN etl_stage s USING (run_id)
                               GROUP BY r.run_id ORDER BY r.started_at""", conn).to_string(index=False))


def cmd_trace(args):
    conn = warehouse.connect(args.warehouse)
    loaded = pd.read_sql_query("""SELECT document_no, line_no, status, quantity, unit_price, currency, amount_usd,
                                         _file, _row, _file_sha, _run_id
                                  FROM fact_sales WHERE document_no = ? ORDER BY line_no""", conn,
                               params=(args.document,))
    rejected = pd.read_sql_query("""SELECT run_id, _file, _row, rule_ids, reasons, raw FROM quarantine
                                    WHERE raw LIKE ? ORDER BY run_id DESC, _row""", conn,
                                 params=(args.document + "|%",))
    print(f"loaded lines of {args.document}:")
    print(loaded.to_string(index=False) if len(loaded) else "  none")
    print("\nquarantined lines:")
    print(rejected.to_string(index=False) if len(rejected) else "  none")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="etl", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--warehouse", default="data/warehouse.db")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("generate", help="write synthetic source files")
    p.add_argument("--out", default="data/incoming")
    p.add_argument("--seed", type=int, default=11)
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("run", help="run the pipeline")
    p.add_argument("--incoming", default="data/incoming")
    p.add_argument("--runs", default="runs", help="checkpoint folder")
    p.add_argument("--out", default="out", help="reports and extracts folder")
    p.add_argument("--run-date", default=dt.date.today().isoformat(), help="'today' for date rules")
    p.add_argument("--resume", help="run id to resume")
    p.add_argument("--force", action="store_true", help="run even if inputs are unchanged")
    p.add_argument("--fail-at", choices=["extract", "validate", "transform", "load"], help="inject a failure (demo)")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("runs", help="list runs and stage results")
    p.set_defaults(func=cmd_runs)

    p = sub.add_parser("trace", help="lineage of a document: loaded and quarantined lines")
    p.add_argument("document")
    p.set_defaults(func=cmd_trace)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
