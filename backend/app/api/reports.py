"""Metrics, audit trail and evaluation results."""

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.security import CurrentUser
from app.db import transaction

router = APIRouter(prefix="/api", tags=["reports"])

EVAL_REPORT = Path(__file__).resolve().parents[2] / "evals" / "results" / "latest.json"
# USD per million tokens for the default model, and an approximate exchange rate.
INPUT_PRICE, OUTPUT_PRICE, INR_PER_USD = 0.30, 2.50, 90


@router.get("/metrics")
def metrics(user: CurrentUser) -> dict[str, Any]:
    with transaction() as db:
        totals = db.execute(
            """
            select count(*) as claims,
                count(*) filter (where status = 'decided') as decided,
                count(*) filter (where status = 'ready') as waiting,
                count(*) filter (where status in ('queued', 'processing')) as processing,
                count(*) filter (where status = 'failed') as failed,
                percentile_cont(0.5) within group (
                    order by extract(epoch from ready_at - started_at))::float as machine_seconds,
                percentile_cont(0.9) within group (
                    order by extract(epoch from ready_at - started_at))::float
                    as machine_seconds_p90,
                percentile_cont(0.5) within group (
                    order by extract(epoch from decided_at - ready_at))::float as officer_seconds,
                percentile_cont(0.5) within group (
                    order by extract(epoch from decided_at - received_at))::float as total_seconds
            from claims
            """
        ).fetchone()
        decisions = db.execute(
            "select count(*) as total, count(*) filter (where is_override) as overrides"
            " from decisions"
        ).fetchone()
        mix = db.execute(
            "select decision, claim_type, ruleset_version, count(*) as claims,"
            " sum(payable_amount)::bigint as payable, sum(total_billed)::float as billed"
            " from adjudications where is_current group by 1, 2, 3 order by 1, 2, 3"
        ).fetchall()
        flags = db.execute(
            "select s ->> 'flag' as flag, count(distinct claim_id) as claims"
            " from adjudications, jsonb_array_elements(signals) s where is_current"
            " group by 1 order by 2 desc"
        ).fetchall()
        steps = db.execute(
            "select step, count(*) as runs,"
            " percentile_cont(0.5) within group (order by duration_ms)::int as median_ms,"
            " percentile_cont(0.9) within group (order by duration_ms)::int as p90_ms"
            " from step_timings group by step order by step"
        ).fetchall()
        core = db.execute(
            "select status, count(*) as decisions from core_outbox group by status order by status"
        ).fetchall()
        tokens = db.execute(
            "select coalesce(sum(input_tokens), 0)::bigint as input,"
            " coalesce(sum(output_tokens), 0)::bigint as output,"
            " count(distinct claim_id) as claims from llm_calls where succeeded"
        ).fetchone()
    cost = (
        (tokens["input"] * INPUT_PRICE + tokens["output"] * OUTPUT_PRICE) / 1_000_000 * INR_PER_USD
    )
    return {
        "totals": totals,
        "decisions": decisions,
        "mix": mix,
        "fraud_flags": flags,
        "steps": steps,
        "core": core,
        "model_cost_inr_per_claim": round(cost / tokens["claims"], 3) if tokens["claims"] else 0,
    }


@router.get("/audit")
def audit_trail(
    user: CurrentUser,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    with transaction() as db:
        total = db.execute("select count(*) as n from audit_log").fetchone()["n"]
        items = db.execute(
            "select id, claim_id, claim_ref, actor, action, detail, created_at from audit_log"
            " order by id desc limit %s offset %s",
            (size, (page - 1) * size),
        ).fetchall()
    return {"items": items, "total": total}


@router.get("/evals")
def evals(user: CurrentUser) -> dict[str, Any] | None:
    if not EVAL_REPORT.exists():
        return None
    return json.loads(EVAL_REPORT.read_text(encoding="utf-8"))
