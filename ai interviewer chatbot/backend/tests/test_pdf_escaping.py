import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reporting import build_session_report_pdf
from app.services.pdf_generator import generate_interview_report


def test_generate_interview_report_escapes_xml_markup():
    user = SimpleNamespace(
        name="Alice <script>&\"Bob\"",
        email="alice<tag>&test@example.com",
    )
    interview = SimpleNamespace(
        id="42<tag>&",
        question="Compare a < b && c > d and <font color='red'>tags</font>",
        answer="if (x < 10 && y > 0) { return '<b>ok</b>'; }",
        feedback_text="Use <T> generics & avoid raw <para><img></para> tags.",
        technical_score=8.0,
        communication_score=7.5,
        confidence_score=7.0,
        relevance_score=8.5,
        grammar_score=8.0,
        overall_score=7.8,
    )

    pdf_bytes = generate_interview_report(user, interview)

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF")


def test_build_session_report_pdf_escapes_xml_markup():
    session = {"id": "7<id>&", "role": "Backend <Engineer>", "date": "2026-07-05"}
    responses = [
        {
            "question": "What does a < b && c > d mean?",
            "answer": "<para>unclosed & broken <font>",
            "feedback_text": "Watch out for <b>unclosed tags & symbols.",
            "overall_score": 7.6,
        }
    ]
    weak_topics = [{"type": "DSA <Trees> & Graphs", "avg_score": "5.5<x>&"}]

    pdf_bytes = build_session_report_pdf(session, responses, weak_topics=weak_topics)

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF")


def test_create_kpi_card_escapes_once():
    from reportlab.lib.styles import getSampleStyleSheet
    from app.services.pdf_generator import create_kpi_card

    styles = getSampleStyleSheet()
    table = create_kpi_card("Score <A> & B", "10<b>", "#2563EB", styles["BodyText"])
    paragraph = table._cellvalues[0][0]
    assert "&lt;A&gt; &amp; B" in paragraph.text
    assert "10&lt;b&gt;" in paragraph.text
    assert "&amp;lt;" not in paragraph.text
    assert "&amp;amp;" not in paragraph.text
