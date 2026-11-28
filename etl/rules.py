"""A declarative data quality rule engine.

Each dataset has a JSON file in ``rules/`` with three parts:

``schema``   how to clean and type each column. A value that cannot be cast
             becomes a row issue (rule id ``CAST``), not an exception.
             str:     strip, lower, upper, collapse (inner whitespace), title_if_upper
                      (an all-caps name becomes Title Case), map (lookup name)
             int / decimal (``"decimal": ","`` for decimal commas)
             date / datetime with ``format``
``rules``    row rules, each with an ``id``, a ``severity`` and a type:
             not_null, regex, range, allowed, unique, foreign_key, expression, date_range
``checks``   checks on the whole dataset: min_rows, max_error_rate. These are
             ``critical``: a failure stops the run before anything is loaded.

Severities: ``error`` sends the row to quarantine, ``warn`` keeps the row and
records the issue.
"""
import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
ISSUE_COLS = ["_idx", "rule_id", "severity", "column", "message"]


@dataclass
class RuleSet:
    dataset: str
    schema: dict
    rules: list
    dataset_rules: dict = field(default_factory=dict)
    lookups: dict = field(default_factory=dict)


def load_rules(rules_dir: Path = RULES_DIR) -> dict:
    out = {}
    for path in sorted(Path(rules_dir).glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        ids = [r["id"] for r in doc.get("rules", [])]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{path.name}: duplicate rule ids")
        for r in doc.get("rules", []):
            if r.get("severity", "error") not in ("error", "warn"):
                raise ValueError(f"{path.name}: rule {r['id']} has unknown severity {r.get('severity')!r}")
        out[doc["dataset"]] = RuleSet(doc["dataset"], doc.get("schema", {}), doc.get("rules", []),
                                      doc.get("checks") or {}, doc.get("lookups") or {})
    return out


def _issues(mask: pd.Series, rule_id: str, severity: str, column: str, message: str) -> pd.DataFrame:
    idx = mask[mask].index
    return pd.DataFrame({"_idx": idx, "rule_id": rule_id, "severity": severity, "column": column,
                         "message": message})


# --- cleaning and casting -------------------------------------------------------

def clean_and_cast(df: pd.DataFrame, rs: RuleSet):
    """Return (typed copy, cast issues)."""
    out, issues = df.copy(), []
    for col, spec in rs.schema.items():
        if col not in out.columns:
            out[col] = ""
        s = out[col].astype(str)
        if spec.get("strip", True):
            s = s.str.strip()
        if spec.get("collapse"):
            s = s.str.replace(r"\s+", " ", regex=True)
        if spec.get("lower"):
            s = s.str.lower()
        if spec.get("upper"):
            s = s.str.upper()
        if spec.get("title_if_upper"):
            caps = s.str.isupper() & s.str.len().gt(3)
            s = s.where(~caps, s.str.title())
        if spec.get("map"):
            table = {k.lower(): v for k, v in rs.lookups[spec["map"]].items()}
            mapped = s.str.lower().map(table)
            unknown = s.ne("") & mapped.isna()
            issues.append(_issues(unknown, "CAST", "error", col, f"unknown value for {spec['map']}"))
            s = mapped.where(mapped.notna(), s)
        empty = s.eq("")
        kind = spec.get("type", "str")
        if kind == "str":
            out[col] = s.mask(empty, None)
            continue
        if kind == "int":
            typed = pd.to_numeric(s.mask(empty), errors="coerce")
            bad = ~empty & (typed.isna() | (typed % 1 != 0))
            typed = typed.where(~bad).round().astype("Int64")
        elif kind == "decimal":
            raw = s.str.replace(spec["decimal"], ".", regex=False) if spec.get("decimal") else s
            typed = pd.to_numeric(raw.mask(empty), errors="coerce")
            bad = ~empty & typed.isna()
        elif kind in ("date", "datetime"):
            typed = pd.to_datetime(s.mask(empty), format=spec.get("format"), errors="coerce", utc=kind == "datetime")
            if kind == "datetime":
                typed = typed.dt.tz_convert(None)
            else:
                typed = typed.dt.normalize()
            bad = ~empty & typed.isna()
        else:
            raise ValueError(f"{rs.dataset}.{col}: unknown type {kind!r}")
        issues.append(_issues(bad, "CAST", "error", col, f"not a valid {kind}"))
        out[col] = typed
    issues = [i for i in issues if len(i)]
    return out, (pd.concat(issues, ignore_index=True) if issues else pd.DataFrame(columns=ISSUE_COLS))


# --- row rules -------------------------------------------------------------------

def _resolve_date(value, run_date: dt.date):
    if value == "run_date":
        return pd.Timestamp(run_date)
    m = re.fullmatch(r"run_date([+-]\d+)d", str(value))
    if m:
        return pd.Timestamp(run_date + dt.timedelta(days=int(m.group(1))))
    return pd.Timestamp(value)


def evaluate_rule(df: pd.DataFrame, rule: dict, refs: dict, run_date: dt.date) -> pd.DataFrame:
    kind, rid, sev = rule["type"], rule["id"], rule.get("severity", "error")
    col = rule.get("column")
    desc = rule.get("description", kind)
    if kind == "not_null":
        parts = [_issues(df[c].isna(), rid, sev, c, f"{c} is missing") for c in rule["columns"]]
        return pd.concat(parts, ignore_index=True)
    if kind == "regex":
        s = df[col]
        bad = s.notna() & ~s.astype(str).str.fullmatch(rule["pattern"])
        return _issues(bad, rid, sev, col, desc)
    if kind in ("range", "date_range"):
        s, bad = df[col], pd.Series(False, index=df.index)
        resolve = (lambda v: _resolve_date(v, run_date)) if kind == "date_range" else (lambda v: v)
        if "min" in rule:
            bad |= (s < resolve(rule["min"])).fillna(False).astype(bool)
        if "max" in rule:
            bad |= (s > resolve(rule["max"])).fillna(False).astype(bool)
        return _issues(bad & s.notna(), rid, sev, col, desc)
    if kind == "allowed":
        bad = df[col].notna() & ~df[col].isin(rule["values"])
        return _issues(bad, rid, sev, col, desc)
    if kind == "unique":
        # NULLs are not values: two customers without an e-mail are not duplicates
        dup = df.duplicated(subset=rule["columns"], keep=rule.get("keep", "first")) \
            & df[rule["columns"]].notna().all(axis=1)
        return _issues(dup, rid, sev, ",".join(rule["columns"]), desc)
    if kind == "foreign_key":
        ref_ds, ref_col = rule["ref"].split(".")
        allowed = set(refs[ref_ds][ref_col].dropna())
        bad = df[col].notna() & ~df[col].isin(allowed)
        return _issues(bad, rid, sev, col, desc)
    if kind == "expression":
        ok = df.eval(rule["expr"], engine="python")
        return _issues(~ok.fillna(False).astype(bool), rid, sev, rule.get("column", ""), desc)
    raise ValueError(f"unknown rule type {kind!r} ({rid})")


def evaluate(df: pd.DataFrame, rs: RuleSet, refs: dict = None, run_date: dt.date = None) -> pd.DataFrame:
    run_date = run_date or dt.date.today()
    parts = [evaluate_rule(df, r, refs or {}, run_date) for r in rs.rules]
    parts = [p for p in parts if len(p)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=ISSUE_COLS)


def catalogue_markdown(rules: dict = None) -> str:
    """The rule files rendered as a Markdown catalogue (docs/rule_catalogue.md)."""
    rules = rules or load_rules()
    lines = ["# Data quality rule catalogue", "", "Generated from `rules/*.json` with `python -m etl rules`.", ""]
    for name, rs in rules.items():
        lines += [f"## {name}", "", "| id | type | column(s) | severity | description |", "|---|---|---|---|---|"]
        for r in rs.rules:
            cols = r.get("column") or ", ".join(r.get("columns", []))
            detail = r.get("description") or r["type"]
            lines.append(f"| {r['id']} | {r['type']} | {cols} | {r.get('severity', 'error')} | {detail} |")
        checks = ", ".join(f"{k} = {v}" for k, v in rs.dataset_rules.items())
        lines += ["", f"Dataset checks (critical): {checks or 'none'}", ""]
    return "\n".join(lines)
