"""create interview_sessions, interview_results, and resumes tables

Revision ID: 0002_create_core_tables
Revises: 0001_create_users
Create Date: 2026-12-25 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_create_core_tables"
down_revision = "0001_create_users"
branch_labels = None
depends_on = None

# Expected schema specification matching models_session.py, models_interview.py,
# and models_resume.py.
# Column tuple format: (type_family, nullable, require_timezone)
EXPECTED_SCHEMA = {
    "interview_sessions": {
        "pk": ["id"],
        "fks": [
            (("user_id",), "users", ("id",)),
        ],
        "columns": {
            "id": ("integer", False, False),
            "user_id": ("integer", False, False),
            "role": ("string", False, False),
            "company": ("string", True, False),
            "difficulty": ("string", True, False),
            "total_questions": ("integer", True, False),
            "answered_questions": ("integer", True, False),
            "average_score": ("float", True, False),
            "status": ("string", True, False),
            "created_at": ("datetime", True, True),
            "completed_at": ("datetime", True, True),
        },
    },
    "interview_results": {
        "pk": ["id"],
        "fks": [
            (("user_id",), "users", ("id",)),
            (("session_id",), "interview_sessions", ("id",)),
        ],
        "columns": {
            "id": ("integer", False, False),
            "user_id": ("integer", False, False),
            "session_id": ("integer", True, False),
            "question": ("string", False, False),
            "answer": ("string", False, False),
            "technical_score": ("float", False, False),
            "communication_score": ("float", False, False),
            "confidence_score": ("float", False, False),
            "relevance_score": ("float", False, False),
            "grammar_score": ("float", False, False),
            "overall_score": ("float", False, False),
            "feedback_text": ("string", False, False),
        },
    },
    "resumes": {
        "pk": ["id"],
        "fks": [
            (("user_id",), "users", ("id",)),
        ],
        "columns": {
            "id": ("integer", False, False),
            "user_id": ("integer", True, False),
            "filename": ("string", False, False),
            "content": ("string", True, False),
            "skills": ("string", True, False),
            "projects": ("string", True, False),
            "education": ("string", True, False),
        },
    },
}


def _classify_type(col_type) -> str:
    """Normalize a reflected SQLAlchemy column type into a coarse family name."""
    type_name = type(col_type).__name__.upper()
    type_str = str(col_type).upper()
    combined = f"{type_name} {type_str}"

    if any(tok in combined for tok in ("BIGINT", "SMALLINT", "INTEGER", "INT")):
        return "integer"
    if any(tok in combined for tok in ("DOUBLE", "FLOAT", "REAL", "NUMERIC", "DECIMAL")):
        return "float"
    if any(tok in combined for tok in ("TIMESTAMP", "DATETIME")):
        return "datetime"
    if any(tok in combined for tok in ("VARCHAR", "CHAR", "TEXT", "STRING", "CLOB")):
        return "string"
    if "BOOL" in combined:
        return "boolean"
    return type_name.lower()


def validate_existing_table(inspector, table_name: str, expected: dict) -> list[str]:
    """Return a list of schema incompatibility errors for an existing table."""
    errors: list[str] = []

    actual_columns = {col["name"]: col for col in inspector.get_columns(table_name)}
    for col_name, (expected_family, expected_nullable, require_tz) in expected["columns"].items():
        if col_name not in actual_columns:
            errors.append(f"missing column '{col_name}'")
            continue

        col = actual_columns[col_name]
        actual_family = _classify_type(col["type"])
        if actual_family != expected_family:
            errors.append(
                f"column '{col_name}' type mismatch: expected {expected_family}, found {actual_family} ({col['type']})"
            )

        actual_nullable = bool(col.get("nullable", True))
        if actual_nullable != expected_nullable:
            errors.append(
                f"column '{col_name}' nullability mismatch: expected nullable={expected_nullable}, found nullable={actual_nullable}"
            )

        if require_tz and getattr(col["type"], "timezone", None) is False:
            errors.append(
                f"column '{col_name}' timezone mismatch: expected timezone-aware timestamp"
            )

    pk = inspector.get_pk_constraint(table_name) or {}
    actual_pk = list(pk.get("constrained_columns") or [])
    if actual_pk != expected["pk"]:
        errors.append(
            f"primary key mismatch: expected {expected['pk']}, found {actual_pk}"
        )

    actual_fks = {
        (
            tuple(fk.get("constrained_columns") or ()),
            fk.get("referred_table"),
            tuple(fk.get("referred_columns") or ()),
        )
        for fk in (inspector.get_foreign_keys(table_name) or [])
    }
    for expected_fk in expected["fks"]:
        if expected_fk not in actual_fks:
            cols, ref_table, ref_cols = expected_fk
            errors.append(
                f"missing foreign key {list(cols)} -> {ref_table}({list(ref_cols)})"
            )

    return errors


def _check_or_skip(inspector, existing_tables: set[str], table_name: str) -> bool:
    """Return True if table should be created, False if existing table is valid.

    Raises RuntimeError if the table exists with an incomplete/incompatible schema.
    """
    if table_name not in existing_tables:
        return True

    errors = validate_existing_table(inspector, table_name, EXPECTED_SCHEMA[table_name])
    if errors:
        raise RuntimeError(
            f"Migration 0002_create_core_tables aborted: existing table '{table_name}' "
            f"is incomplete or incompatible with expected schema: {'; '.join(errors)}"
        )
    return False


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    # Validate ALL existing tables before creating any new table so a mismatch
    # aborts cleanly even on dialects without transactional DDL.
    to_create = {
        name: _check_or_skip(inspector, existing_tables, name)
        for name in ("interview_sessions", "interview_results", "resumes")
    }

    if to_create["interview_sessions"]:
        op.create_table(
            "interview_sessions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("role", sa.String(), nullable=False),
            sa.Column("company", sa.String(), nullable=True),
            sa.Column("difficulty", sa.String(), server_default=sa.text("'Medium'")),
            sa.Column("total_questions", sa.Integer(), server_default=sa.text("5")),
            sa.Column("answered_questions", sa.Integer(), server_default=sa.text("0")),
            sa.Column("average_score", sa.Float(), server_default=sa.text("0.0")),
            sa.Column("status", sa.String(), server_default=sa.text("'In Progress'")),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
            ),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )

    if to_create["interview_results"]:
        op.create_table(
            "interview_results",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column(
                "session_id",
                sa.Integer(),
                sa.ForeignKey("interview_sessions.id"),
                nullable=True,
            ),
            sa.Column("question", sa.String(), nullable=False),
            sa.Column("answer", sa.String(), nullable=False),
            sa.Column("technical_score", sa.Float(), nullable=False),
            sa.Column("communication_score", sa.Float(), nullable=False),
            sa.Column("confidence_score", sa.Float(), nullable=False),
            sa.Column("relevance_score", sa.Float(), nullable=False),
            sa.Column("grammar_score", sa.Float(), nullable=False),
            sa.Column("overall_score", sa.Float(), nullable=False),
            sa.Column("feedback_text", sa.String(), nullable=False),
        )

    if to_create["resumes"]:
        op.create_table(
            "resumes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("filename", sa.String(), nullable=False),
            sa.Column("content", sa.Text(), nullable=True),
            sa.Column("skills", sa.Text(), nullable=True),
            sa.Column("projects", sa.Text(), nullable=True),
            sa.Column("education", sa.Text(), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())

    if "resumes" in existing_tables:
        op.drop_table("resumes")
    if "interview_results" in existing_tables:
        op.drop_table("interview_results")
    if "interview_sessions" in existing_tables:
        op.drop_table("interview_sessions")
