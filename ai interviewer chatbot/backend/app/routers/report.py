from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from io import BytesIO

from app.database import get_db
from app.deps import get_current_user
from app.models_interview import InterviewResult
from app.models_session import InterviewSession
from app.reporting import build_session_report_pdf
from app.services.pdf_generator import generate_interview_report

router = APIRouter(
    prefix="/report",
    tags=["Report"],
)


@router.get("/download/{result_id}")
def download_report(
    result_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    interview = (
        db.query(InterviewResult)
        .filter(
            InterviewResult.id == result_id,
            InterviewResult.user_id == current_user.id,
        )
        .first()
    )

    if not interview:
        raise HTTPException(
            status_code=404,
            detail="Interview not found",
        )

    pdf = generate_interview_report(
        current_user,
        interview,
    )

    return StreamingResponse(
        BytesIO(pdf),
        media_type="application/pdf",
        headers={
            "Content-Disposition":
            f"attachment; filename=Interview_Report_{result_id}.pdf"
        },
    )


@router.get("/session/{session_id}")
def download_session_report(
    session_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    session = (
        db.query(InterviewSession)
        .filter(
            InterviewSession.id == session_id,
            InterviewSession.user_id == current_user.id,
        )
        .first()
    )

    if not session:
        raise HTTPException(
            status_code=404,
            detail="Interview session not found",
        )

    results = (
        db.query(InterviewResult)
        .filter(
            InterviewResult.session_id == session.id,
            InterviewResult.user_id == current_user.id,
        )
        .order_by(InterviewResult.id.asc())
        .all()
    )

    session_payload = {
        "id": session.id,
        "candidate": current_user.name or current_user.email,
        "role": session.role,
        "date": (
            session.created_at.strftime("%Y-%m-%d")
            if getattr(session, "created_at", None)
            else "N/A"
        ),
    }

    responses = [
        {
            "question": r.question,
            "answer": r.answer,
            "technical_score": r.technical_score,
            "communication_score": r.communication_score,
            "confidence_score": r.confidence_score,
            "relevance_score": r.relevance_score,
            "grammar_score": r.grammar_score,
            "overall_score": r.overall_score,
            "feedback_text": r.feedback_text,
        }
        for r in results
    ]

    pdf = build_session_report_pdf(session_payload, responses)

    return StreamingResponse(
        BytesIO(pdf),
        media_type="application/pdf",
        headers={
            "Content-Disposition":
            f"attachment; filename=Session_Report_{session_id}.pdf"
        },
    )