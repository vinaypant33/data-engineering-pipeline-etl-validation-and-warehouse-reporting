"""Run the pipeline stage by stage with checkpoints.

    extract -> validate -> transform -> load -> report

After each stage its output is written to ``runs/<run_id>/<stage>/`` as
Parquet, with a ``manifest.json`` of file hashes. If a later stage fails,
``run(..., resume=<run_id>)`` re-uses every checkpoint that is complete and
whose hashes still match, and continues from the stage that failed - a load
failure does not mean re-reading and re-validating every source.

Every run and stage is recorded in ``etl_run`` / ``etl_stage`` in the warehouse,
and the hash of every input file in ``file_manifest``. A new run whose input
files are byte-for-byte the ones the last successful run loaded is skipped
(``force=True`` overrides), so a scheduler can call this every hour.
"""
import datetime as dt
import hashlib
import json
import time
import uuid
from pathlib import Path

import pandas as pd

from . import extracts, report, warehouse
from .extract import SOURCES, Extracted, extract_all, sha256
from .rules import load_rules
from .transform import transform
from .validate import Validated, validate_all

STAGES = ["extract", "validate", "transform", "load", "report"]


class StageFailed(Exception):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Checkpoints:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _dir(self, stage: str) -> Path:
        return self.root / stage

    def save(self, stage: str, frames: dict, meta: dict = None) -> str:
        d = self._dir(stage)
        d.mkdir(parents=True, exist_ok=True)
        files = {}
        for name, df in frames.items():
            path = d / f"{name}.parquet"
            df.to_parquet(path, index=False)
            files[path.name] = _sha(path)
        manifest = {"stage": stage, "files": files, "meta": meta or {},
                    "written_at": dt.datetime.now().isoformat(timespec="seconds")}
        (d / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
        return str(d)

    def load(self, stage: str):
        """Frames and meta of a complete, untampered checkpoint, else None."""
        manifest_path = self._dir(stage) / "manifest.json"
        if not manifest_path.exists():
            return None
        manifest = json.loads(manifest_path.read_text())
        frames = {}
        for name, sha in manifest["files"].items():
            path = self._dir(stage) / name
            if not path.exists() or _sha(path) != sha:
                return None
            frames[name[: -len(".parquet")]] = pd.read_parquet(path)
        return frames, manifest["meta"]


# --- stage (de)serialisation -------------------------------------------------------

def _save_extract(cp: Checkpoints, extracted: dict) -> str:
    frames, meta = {}, {}
    for name, ex in extracted.items():
        frames[name] = ex.data
        frames[f"{name}__errors"] = ex.errors.astype({"_row": "int64"}) if len(ex.errors) else ex.errors
        meta[name] = {"sha256": ex.sha256, "bytes": ex.bytes}
    return cp.save("extract", frames, meta)


def _load_extract(cp: Checkpoints):
    got = cp.load("extract")
    if got is None:
        return None
    frames, meta = got
    by_name = {s.name: s for s in SOURCES}
    return {name: Extracted(by_name[name], frames[name], frames[f"{name}__errors"], m["sha256"], m["bytes"])
            for name, m in meta.items()}


def _save_validate(cp: Checkpoints, validated: dict) -> str:
    frames, meta = {}, {}
    for name, v in validated.items():
        frames[f"{name}__valid"] = v.valid
        frames[f"{name}__quarantine"] = v.quarantine
        frames[f"{name}__issues"] = v.issues
        frames[f"{name}__summary"] = v.rule_summary
        meta[name] = {"checks": v.checks}
    return cp.save("validate", frames, meta)


def _load_validate(cp: Checkpoints):
    got = cp.load("validate")
    if got is None:
        return None
    frames, meta = got
    return {name: Validated(name, frames[f"{name}__valid"], frames[f"{name}__quarantine"],
                            frames[f"{name}__issues"], frames[f"{name}__summary"], m["checks"])
            for name, m in meta.items()}


def _load_transform(cp: Checkpoints):
    got = cp.load("transform")
    if got is None:
        return None
    frames, meta = got
    return {**frames, "_stats": meta}


# --- the run -----------------------------------------------------------------

def input_files(incoming) -> list:
    out = []
    for s in SOURCES:
        path = Path(incoming) / s.path
        out.append({"path": s.path, "sha256": sha256(path), "bytes": path.stat().st_size})
    return out


def unchanged_since_last_success(conn, files: list) -> bool:
    last = conn.execute("SELECT run_id FROM etl_run WHERE status = 'success' "
                        "ORDER BY finished_at DESC, run_id DESC LIMIT 1").fetchone()
    if last is None:
        return False
    loaded = {(r["path"], r["sha256"]) for r in conn.execute(
        "SELECT path, sha256 FROM file_manifest WHERE run_id = ?", (last["run_id"],))}
    return loaded == {(f["path"], f["sha256"]) for f in files}


def new_run_id() -> str:
    return dt.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]


def run(incoming, warehouse_path: str, runs_dir="runs", run_date: dt.date = None, resume: str = None,
        fail_at: str = None, force: bool = False, reports_dir=None, log=print) -> dict:
    """Run (or resume) the pipeline. ``fail_at`` injects a failure for demos/tests."""
    run_date = run_date or dt.date.today()
    run_id = resume or new_run_id()
    cp = Checkpoints(Path(runs_dir) / run_id)
    conn = warehouse.connect(warehouse_path)
    files = input_files(incoming)
    if not resume and not force and unchanged_since_last_success(conn, files):
        conn.execute("INSERT INTO etl_run VALUES (?, ?, ?, 'skipped', 'input files unchanged since last success')",
                     (run_id, warehouse.now(), warehouse.now()))
        log(f"[{run_id}] skipped: input files unchanged since the last successful run")
        return {"run_id": run_id, "status": "skipped", "stages": {}}
    conn.execute("INSERT OR REPLACE INTO etl_run (run_id, started_at, status) VALUES (?, ?, 'running')",
                 (run_id, warehouse.now()))
    result = {"run_id": run_id, "stages": {}}
    state = {}

    def stage(name, compute, restore, save, rows):
        started = time.perf_counter()
        restored = restore(cp) if resume else None
        if restored is not None:
            state[name], status, where = restored, "reused", str(cp.root / name)
        else:
            if fail_at == name:
                raise StageFailed(f"injected failure in {name}")
            state[name] = compute()
            where, status = save(cp, state[name]) if save else None, "success"
        seconds = round(time.perf_counter() - started, 3)
        n = rows(state[name])
        conn.execute("INSERT OR REPLACE INTO etl_stage VALUES (?, ?, ?, ?, ?, ?)",
                     (run_id, name, status, n, seconds, where))
        result["stages"][name] = {"status": status, "rows": n, "seconds": seconds}
        log(f"[{run_id}] {name:<9} {status:<8} {n:>7,} rows  {seconds:.2f}s")

    try:
        stage("extract", lambda: extract_all(incoming), _load_extract, _save_extract,
              lambda d: sum(len(e.data) for e in d.values()))
        stage("validate", lambda: validate_all(state["extract"], load_rules(), run_date), _load_validate,
              _save_validate, lambda d: sum(len(v.valid) for v in d.values()))
        stage("transform", lambda: transform({k: v.valid for k, v in state["validate"].items()}), _load_transform,
              lambda c, t: c.save("transform", {k: v for k, v in t.items() if not k.startswith("_")}, t["_stats"]),
              lambda t: len(t["fact_sales"]))

        def do_load():
            counts = warehouse.load(conn, state["transform"], run_id)
            warehouse.record_quality(conn, run_id, state["validate"])
            return counts

        stage("load", do_load, lambda c: None, None, lambda counts: sum(counts.values()))
        if reports_dir is not None:
            out = Path(reports_dir) / run_id
            stage("report", lambda: report.write_reports(conn, run_id, out) + extracts.write_extracts(conn, run_id, out),
                  lambda c: None, None, len)
    except Exception as e:
        conn.execute("UPDATE etl_run SET status = 'failed', finished_at = ?, message = ? WHERE run_id = ?",
                     (warehouse.now(), f"{type(e).__name__}: {e}", run_id))
        log(f"[{run_id}] FAILED: {type(e).__name__}: {e}  (resume with --resume {run_id})")
        result["status"], result["error"] = "failed", str(e)
        return result
    conn.executemany("INSERT OR REPLACE INTO file_manifest VALUES (?, ?, ?, ?)",
                     [(run_id, f["path"], f["sha256"], f["bytes"]) for f in files])
    conn.execute("UPDATE etl_run SET status = 'success', finished_at = ? WHERE run_id = ?",
                 (warehouse.now(), run_id))
    result["status"] = "success"
    result["validated"] = state["validate"]
    return result
