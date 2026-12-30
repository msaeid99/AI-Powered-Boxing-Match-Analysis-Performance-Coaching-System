"""S15: checks all results against the contracts, then saves them in one step.

Either everything is saved or nothing. Running it again replaces, never doubles.
"""

from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from contracts import Results, RingMap
from models import EventRow, MatchRow, ResultRow, RingMapRow, RoundAssessmentRow
from worker.errors import StageError


def save_ring_map(session: Session, match_id: UUID, ring_map: RingMap) -> None:
    """Replaces the older map of this match. An analysis without one keeps it."""
    session.execute(delete(RingMapRow).where(RingMapRow.match_id == match_id))
    match = session.get_one(MatchRow, match_id)
    session.add(
        RingMapRow(
            match_id=match_id, corners=match.ring_corners, **ring_map.model_dump()
        )
    )


def save_results(ctx) -> dict:
    s10 = ctx.output_of("S10")
    try:
        results = Results(
            events=s10["events"],
            combinations=s10["combinations"],
            analytics=ctx.output_of("S11")["analytics"],
            ai_round_assessments=ctx.output_of("S12")["ai_round_assessments"],
            coach_reports=ctx.output_of("S13")["coach_reports"],
            # Optional: S9 may also return "ring_map" (see contracts.RingMap).
            ring_map=ctx.output_of("S9").get("ring_map"),
        )
    except (ValidationError, KeyError) as exc:
        problem = exc.errors()[0] if isinstance(exc, ValidationError) else exc
        where = problem["loc"] if isinstance(problem, dict) else problem
        raise StageError(
            "CONTRACT_VIOLATION", f"The results have a wrong format at {where}"[:300]
        ) from exc

    document = results.model_dump(mode="json")
    with ctx.my_job() as (session, job):
        for table in (EventRow, RoundAssessmentRow, ResultRow):
            session.execute(delete(table).where(table.job_id == job.id))
        if document["events"]:
            session.execute(
                insert(EventRow),
                [
                    {
                        "event_id": e.event_id,
                        "job_id": job.id,
                        "event_type": e.event_type,
                        "player_id": e.player_id,
                        "round_number": e.round_number,
                        "peak_ms": e.peak_time_ms,
                        "punch_type": e.punch_type,
                        "outcome": e.outcome,
                        "document": d,
                    }
                    for e, d in zip(results.events, document["events"], strict=True)
                ],
            )
        for a in document["ai_round_assessments"]:
            session.add(
                RoundAssessmentRow(
                    job_id=job.id,
                    round_number=a["round_number"],
                    disclaimer_code=a["disclaimer_code"],
                    document=a,
                )
            )
        session.add(
            ResultRow(
                job_id=job.id,
                combinations=document["combinations"],
                analytics=document["analytics"],
                coach_reports=document["coach_reports"],
            )
        )
        if results.ring_map:
            save_ring_map(session, job.match_id, results.ring_map)
    return {"events": len(results.events)}
