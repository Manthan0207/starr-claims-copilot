"""Measures accuracy on the client's gold set and on our change request cases.

Run from the backend folder: uv run python -m evals.run
"""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

os.environ.setdefault("DATABASE_URL", "unused")
os.environ.setdefault("APP_SECRET", "unused-by-the-evaluation-report-0000")
# The report measures OCR and rules only, so it gives the same result on every run.
os.environ["GEMINI_API_KEY"] = ""

from app.extraction import ocr
from app.extraction.assemble import PageReading, assemble, bill_key, content_key
from app.extraction.parse import problems
from app.fraud.signals import Signal, find_signals
from app.rules.models import Policy
from app.rules.rulesets import RULESETS, RuleSet
from app.services.pipeline import READER_VERSION, evaluate, flags_of, read_image
from app.services.serialise import page_from_json, page_to_json, plain, policy_from_json
from evals.change_cases import CASES, render
from evals.pack import DATA, pack_claims

HERE = Path(__file__).parent
CACHE = DATA / "eval_cache"
FIELDS = ("patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed")


@dataclass
class Outcome:
    claim_id: str
    group: str
    expected: dict[str, Any]
    actual: dict[str, Any]
    before: dict[str, Any]
    read_ms: int
    rules_ms: float


def read_file(content: bytes) -> list[dict[str, Any]]:
    """Read one file, reusing an earlier result for the same content and reader."""
    digest = hashlib.sha256(content).hexdigest()
    cached = CACHE / f"{READER_VERSION}-{digest}.json"
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    pages = []
    for image in ocr.load_pages(content):
        started = time.perf_counter()
        data, reader = read_image(image, b"", None)
        elapsed = int((time.perf_counter() - started) * 1000)
        pages.append(
            {"data": page_to_json(data), "reader": reader, "ms": elapsed, "issues": problems(data)}
        )
    CACHE.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(pages), encoding="utf-8")
    return pages


def decide(
    files: list[list[dict]],
    policy: Policy,
    network: bool | None,
    seen: dict[str, str],
    claim_id: str,
    rules: RuleSet | None = None,
) -> tuple[Any, list[Signal], dict[str, Any]]:
    readings = [
        PageReading(f"{index}-{number}", page_from_json(page["data"]))
        for index, pages in enumerate(files)
        for number, page in enumerate(pages)
    ]
    claim = assemble(readings, policy)
    duplicates = {}
    for bill in claim.bills:
        for key in filter(None, (bill_key(bill), content_key(bill))):
            if seen.setdefault(key, claim_id) != claim_id:
                duplicates[bill.page_id] = seen[key]
    signals = find_signals(claim, policy, duplicates)
    return claim, signals, evaluate(claim, policy, network, signals, [], rules)


def as_hook(claim, signals: list[Signal], result: dict[str, Any]) -> dict[str, Any]:
    return {
        "decision": result["decision"],
        "payable_amount": result["payable_amount"],
        "claim_type": result["claim_type"],
        "clauses": result["clauses"],
        "fraud_flags": flags_of([{"flag": signal.flag.value} for signal in signals]),
        **{name: claim.get(name) for name in FIELDS[:-1]},
        "total_billed": result["total_billed"],
    }


def gold_outcomes(files: dict[str, list[list[dict]]]) -> list[Outcome]:
    policies = json.loads((HERE / "policies.json").read_text(encoding="utf-8"))
    gold = {g["claim_id"]: g for g in json.loads((HERE / "gold_set_20.json").read_text("utf-8"))}
    expected_flags = {"CLM008": ["total_mismatch"], "CLM016": ["impossible_dates"]}
    seen: dict[str, str] = {}
    outcomes = []
    for claim in pack_claims():
        claim_id = claim["claim_id"]
        if claim_id not in gold:
            continue
        want = gold[claim_id]
        policy = policy_from_json(policies[claim["policy_number"]])
        started = time.perf_counter()
        actual = as_hook(*decide(files[claim_id], policy, None, seen, claim_id))
        elapsed = (time.perf_counter() - started) * 1000
        expected = {
            "decision": want["decision"],
            "payable_amount": want["payable_amount"],
            "claim_type": "inpatient",
            "clauses": want["policy_clauses"],
            "fraud_flags": expected_flags.get(claim_id, []),
            **{name: want[name] for name in FIELDS},
        }
        before = as_hook(*decide(files[claim_id], policy, None, {}, claim_id, RULESETS[0]))
        read = sum(page["ms"] for pages in files[claim_id] for page in pages)
        outcomes.append(Outcome(claim_id, "gold", expected, actual, before, read, elapsed))
    return outcomes


def change_outcomes(files: dict[str, list[list[dict]]]) -> list[Outcome]:
    outcomes = []
    for case in CASES:
        policy = policy_from_json(case.policy)
        started = time.perf_counter()
        actual = as_hook(*decide(files[case.id], policy, case.network, {}, case.id))
        elapsed = (time.perf_counter() - started) * 1000
        expected = {
            "decision": case.decision,
            "payable_amount": case.payable,
            "claim_type": case.claim_type,
            "clauses": None,
            "fraud_flags": list(case.fraud),
            "patient_name": case.policy["member_name"],
            "admission_date": case.admitted,
            "discharge_date": case.discharged,
            "diagnosis": case.diagnosis.split(" (")[0],
            "total_billed": case.total,
        }
        before = as_hook(*decide(files[case.id], policy, case.network, {}, case.id, RULESETS[0]))
        read = sum(page["ms"] for pages in files[case.id] for page in pages)
        outcomes.append(Outcome(case.id, case.group, expected, actual, before, read, elapsed))
    return outcomes


def f1(outcomes: list[Outcome], name: str) -> float:
    right = sum(o.actual[name] == o.expected[name] for o in outcomes)
    given = sum(o.actual[name] is not None for o in outcomes)
    precision, recall = right / given if given else 0, right / len(outcomes)
    return round(2 * precision * recall / (precision + recall), 3) if right else 0.0


def score(outcomes: list[Outcome], results: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [(result, o.expected) for result, o in zip(results, outcomes, strict=True)]
    errors = [abs(got["payable_amount"] - want["payable_amount"]) for got, want in pairs]

    def share(name: str) -> float:
        return round(sum(got[name] == want[name] for got, want in pairs) / len(pairs), 3)

    return {
        "claims": len(pairs),
        "decision_accuracy": share("decision"),
        "payable_exact": share("payable_amount"),
        "payable_mean_error_inr": round(statistics.mean(errors), 2),
        "claim_type_accuracy": share("claim_type"),
    }


def summarise(outcomes: list[Outcome]) -> dict[str, Any]:
    found = {(o.claim_id, flag) for o in outcomes for flag in o.actual["fraud_flags"]}
    planted = {(o.claim_id, flag) for o in outcomes for flag in o.expected["fraud_flags"]}
    cited = [o for o in outcomes if o.expected["clauses"] is not None]
    reads = sorted(o.read_ms for o in outcomes)
    return {
        **score(outcomes, [o.actual for o in outcomes]),
        "field_f1": {name: f1(outcomes, name) for name in FIELDS},
        "clause_match": round(
            sum(o.actual["clauses"] == sorted(o.expected["clauses"]) for o in cited) / len(cited), 3
        )
        if cited
        else None,
        "fraud": {
            "planted": len(planted),
            "caught": len(planted & found),
            "false_alarms": len(found - planted),
        },
        "latency_ms": {
            "read_documents_median": int(statistics.median(reads)),
            "read_documents_max": reads[-1],
            "rules_and_fraud_median": round(statistics.median(o.rules_ms for o in outcomes), 1),
        },
    }


def _version() -> str:
    command = ["git", "rev-parse", "--short", "HEAD"]
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--fresh", action="store_true", help="read every page again")
    options = parser.parse_args()
    if options.fresh:
        for old in CACHE.glob("*.json"):
            old.unlink()

    gold_ids = {g["claim_id"] for g in json.loads((HERE / "gold_set_20.json").read_text("utf-8"))}
    contents = {
        claim["claim_id"]: [path.read_bytes() for path in claim["paths"]]
        for claim in pack_claims()
        if claim["claim_id"] in gold_ids
    }
    contents |= {case.id: render(case) for case in CASES}
    flat = [(claim_id, content) for claim_id, group in contents.items() for content in group]
    files: dict[str, list[list[dict]]] = {claim_id: [] for claim_id in contents}
    with ProcessPoolExecutor(options.workers) as pool:
        for (claim_id, _), pages in zip(
            flat, pool.map(read_file, [content for _, content in flat]), strict=True
        ):
            files[claim_id].append(pages)

    gold, change = gold_outcomes(files), change_outcomes(files)
    affected = [o for o in change if o.group != "cut-off"]
    report = {
        "date": date.today().isoformat(),
        "code_version": _version(),
        "gold_set": summarise(gold),
        "change_request": {
            "before": score(change, [o.before for o in change]),
            "after": summarise(change),
            "gold_set_unchanged": all(o.before == o.actual for o in gold),
            "claims_that_should_change": len(affected),
        },
        "cost_inr_per_claim": {"reading": 0, "note": "OCR runs on our own server"},
        "cases": [
            {
                "claim_id": o.claim_id,
                "group": o.group,
                "passed": all(
                    o.actual[name] == want
                    for name, want in o.expected.items()
                    if want is not None and name != "clauses"
                ),
                "expected": {k: v for k, v in o.expected.items() if v is not None},
                "actual": o.actual,
                "before_payable": o.before["payable_amount"],
                "before_decision": o.before["decision"],
            }
            for o in [*gold, *change]
        ],
    }
    target = HERE / "results" / "latest.json"
    target.write_text(json.dumps(plain(report), indent=2) + "\n", encoding="utf-8")
    shown = {key: value for key, value in report.items() if key != "cases"}
    print(json.dumps(shown, indent=2))
    for case in report["cases"]:
        if not case["passed"]:
            wrong = {
                name: (case["actual"][name], want)
                for name, want in case["expected"].items()
                if case["actual"][name] != want
            }
            print("FAILED", case["claim_id"], wrong)


if __name__ == "__main__":
    main()
