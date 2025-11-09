"""Validate: clean and type every dataset, apply its rules, split valid rows
from quarantined ones.

* Rows with an ``error`` issue go to quarantine with the original text values,
  every rule they broke and their lineage, so they can be fixed at the source
  and re-sent. Rows that could not be parsed at all (truncated JSON) join them.
* ``warn`` issues are recorded but the row stays.
* Dataset checks (``min_rows``, ``max_error_rate``) are critical: if one
  fails the run stops before loading anything.

Reference datasets are validated first, so foreign-key rules check against
*valid* products and customers only.
"""
import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

from .extract import LINEAGE, Extracted
from .rules import RuleSet, clean_and_cast, evaluate

ORDER = ["products", "fx_rates", "customers", "invoices_us", "invoices_eu", "web_order_lines"]


class CriticalCheckFailed(Exception):
    pass


@dataclass
class Validated:
    dataset: str
    valid: pd.DataFrame
    quarantine: pd.DataFrame
    issues: pd.DataFrame
    rule_summary: pd.DataFrame
    checks: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.valid) + len(self.quarantine)


def _rule_summary(rs: RuleSet, issues: pd.DataFrame, checked: int) -> pd.DataFrame:
    rows = []
    described = {r["id"]: r for r in rs.rules}
    ids = ["CAST"] + [r["id"] for r in rs.rules]
    for rid in ids:
        hit = issues[issues["rule_id"] == rid]
        rule = described.get(rid, {"type": "cast", "severity": "error", "description": "value has the wrong type"})
        failed = hit["_idx"].nunique()
        rows.append({"dataset": rs.dataset, "rule_id": rid, "type": rule["type"], "severity": rule.get("severity", "error"),
                     "description": rule.get("description", rule["type"]), "checked": checked, "failed": failed,
                     "pass_rate": round(1 - failed / checked, 4) if checked else 1.0})
    return pd.DataFrame(rows)


def validate_dataset(ex: Extracted, rs: RuleSet, refs: dict, run_date: dt.date) -> Validated:
    raw = ex.data.reset_index(drop=True)
    typed, cast_issues = clean_and_cast(raw, rs)
    issues = pd.concat([cast_issues, evaluate(typed, rs, refs, run_date)], ignore_index=True)
    issues["_idx"] = issues["_idx"].astype(int)
    issues = issues.join(raw[["_file", "_row"]], on="_idx")
    issues.insert(0, "dataset", rs.dataset)

    errors = issues[issues["severity"] == "error"]
    bad_idx = sorted(set(errors["_idx"]))
    reasons = errors.groupby("_idx").agg(rule_ids=("rule_id", lambda s: ",".join(sorted(set(s)))),
                                         reasons=("message", lambda s: "; ".join(dict.fromkeys(s))))
    data_cols = [c for c in raw.columns if c not in LINEAGE]
    quarantine = raw.loc[bad_idx].join(reasons)
    quarantine["raw"] = ["|".join(map(str, r)) for r in quarantine[data_cols].itertuples(index=False)]
    quarantine = quarantine[LINEAGE + ["rule_ids", "reasons", "raw"]]
    if len(ex.errors):
        parse = ex.errors.rename(columns={"error": "reasons"}).assign(rule_ids="PARSE")
        for col, value in (("_source", ex.source.system), ("_file", ex.source.path), ("_file_sha", ex.sha256[:12])):
            parse[col] = value
        quarantine = pd.concat([quarantine, parse[LINEAGE + ["rule_ids", "reasons", "raw"]]], ignore_index=True)

    valid = typed.drop(index=bad_idx).reset_index(drop=True)
    summary = _rule_summary(rs, issues, len(typed))
    v = Validated(rs.dataset, valid, quarantine.reset_index(drop=True), issues, summary)

    total = v.total
    error_rate = len(quarantine) / total if total else 0.0
    if "min_rows" in rs.dataset_rules:
        v.checks.append({"dataset": rs.dataset, "check": "min_rows", "limit": rs.dataset_rules["min_rows"],
                         "value": len(valid), "passed": len(valid) >= rs.dataset_rules["min_rows"]})
    if "max_error_rate" in rs.dataset_rules:
        v.checks.append({"dataset": rs.dataset, "check": "max_error_rate", "limit": rs.dataset_rules["max_error_rate"],
                         "value": round(error_rate, 4), "passed": error_rate <= rs.dataset_rules["max_error_rate"]})
    return v


def validate_all(extracted: dict, rules: dict, run_date: dt.date, raise_on_critical: bool = True) -> dict:
    out, refs = {}, {}
    for name in ORDER:
        v = validate_dataset(extracted[name], rules[name], refs, run_date)
        out[name] = v
        refs[name] = v.valid
    failed = [c for v in out.values() for c in v.checks if not c["passed"]]
    if failed and raise_on_critical:
        raise CriticalCheckFailed("; ".join(f"{c['dataset']}.{c['check']}: {c['value']} (limit {c['limit']})"
                                            for c in failed))
    return out
