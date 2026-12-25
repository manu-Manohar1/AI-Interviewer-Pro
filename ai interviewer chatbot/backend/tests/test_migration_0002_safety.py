import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "0002_create_core_tables.py"
)


class _FakeType:
    def __init__(self, name: str, timezone: bool | None = None):
        self._name = name
        self.timezone = timezone

    def __str__(self):
        return self._name


class _FakeInspector:
    def __init__(self, tables: dict):
        self._tables = tables

    def get_table_names(self):
        return list(self._tables.keys())

    def get_columns(self, table_name):
        return self._tables[table_name]["columns"]

    def get_pk_constraint(self, table_name):
        return {"constrained_columns": self._tables[table_name]["pk"]}

    def get_foreign_keys(self, table_name):
        return self._tables[table_name]["fks"]


def _matching_tables():
    return {
        "interview_sessions": {
            "pk": ["id"],
            "fks": [
                {"constrained_columns": ["user_id"], "referred_table": "users", "referred_columns": ["id"]},
            ],
            "columns": [
                {"name": "id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "user_id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "role", "type": _FakeType("VARCHAR"), "nullable": False},
                {"name": "company", "type": _FakeType("VARCHAR"), "nullable": True},
                {"name": "difficulty", "type": _FakeType("VARCHAR"), "nullable": True},
                {"name": "total_questions", "type": _FakeType("INTEGER"), "nullable": True},
                {"name": "answered_questions", "type": _FakeType("INTEGER"), "nullable": True},
                {"name": "average_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": True},
                {"name": "status", "type": _FakeType("VARCHAR"), "nullable": True},
                {"name": "created_at", "type": _FakeType("TIMESTAMP WITH TIME ZONE", timezone=True), "nullable": True},
                {"name": "completed_at", "type": _FakeType("TIMESTAMP WITH TIME ZONE", timezone=True), "nullable": True},
            ],
        },
        "interview_results": {
            "pk": ["id"],
            "fks": [
                {"constrained_columns": ["user_id"], "referred_table": "users", "referred_columns": ["id"]},
                {"constrained_columns": ["session_id"], "referred_table": "interview_sessions", "referred_columns": ["id"]},
            ],
            "columns": [
                {"name": "id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "user_id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "session_id", "type": _FakeType("INTEGER"), "nullable": True},
                {"name": "question", "type": _FakeType("VARCHAR"), "nullable": False},
                {"name": "answer", "type": _FakeType("VARCHAR"), "nullable": False},
                {"name": "technical_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "communication_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "confidence_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "relevance_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "grammar_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "overall_score", "type": _FakeType("DOUBLE PRECISION"), "nullable": False},
                {"name": "feedback_text", "type": _FakeType("VARCHAR"), "nullable": False},
            ],
        },
        "resumes": {
            "pk": ["id"],
            "fks": [
                {"constrained_columns": ["user_id"], "referred_table": "users", "referred_columns": ["id"]},
            ],
            "columns": [
                {"name": "id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "user_id", "type": _FakeType("INTEGER"), "nullable": True},
                {"name": "filename", "type": _FakeType("VARCHAR"), "nullable": False},
                {"name": "content", "type": _FakeType("TEXT"), "nullable": True},
                {"name": "skills", "type": _FakeType("TEXT"), "nullable": True},
                {"name": "projects", "type": _FakeType("TEXT"), "nullable": True},
                {"name": "education", "type": _FakeType("TEXT"), "nullable": True},
            ],
        },
    }


def _load_migration(inspector: _FakeInspector, created: list[str]):
    fake_alembic = ModuleType("alembic")
    fake_op = ModuleType("op")
    fake_op.get_bind = lambda: object()
    fake_op.create_table = lambda name, *args, **kwargs: created.append(name)
    fake_op.drop_table = lambda name: (_ for _ in ()).throw(AssertionError(f"Unexpected drop_table({name})"))
    fake_alembic.op = fake_op

    fake_sa = ModuleType("sqlalchemy")
    fake_sa.inspect = lambda _bind: inspector
    fake_sa.Column = lambda *args, **kwargs: (args, kwargs)
    fake_sa.Integer = lambda: "INTEGER"
    fake_sa.String = lambda: "VARCHAR"
    fake_sa.Float = lambda: "FLOAT"
    fake_sa.Text = lambda: "TEXT"
    fake_sa.DateTime = lambda **kwargs: f"DATETIME({kwargs})"
    fake_sa.ForeignKey = lambda *args, **kwargs: ("FK", args, kwargs)
    fake_sa.text = lambda s: s
    fake_sa.func = type("_Func", (), {"now": staticmethod(lambda: "NOW()")})()

    spec = importlib.util.spec_from_file_location("migration_0002", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"alembic": fake_alembic, "sqlalchemy": fake_sa}):
        spec.loader.exec_module(module)
    return module


def test_fresh_database_creates_all_three_tables():
    created = []
    mod = _load_migration(_FakeInspector({}), created)
    mod.upgrade()
    assert created == ["interview_sessions", "interview_results", "resumes"]


def test_matching_existing_tables_are_skipped_safely():
    created = []
    mod = _load_migration(_FakeInspector(_matching_tables()), created)
    mod.upgrade()
    assert created == []


def test_missing_column_aborts_with_clear_error():
    tables = _matching_tables()
    tables["interview_sessions"]["columns"] = [
        c for c in tables["interview_sessions"]["columns"] if c["name"] != "completed_at"
    ]
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="missing column 'completed_at'"):
        mod.upgrade()
    assert created == []


def test_wrong_type_aborts_with_clear_error():
    tables = _matching_tables()
    for c in tables["interview_results"]["columns"]:
        if c["name"] == "overall_score":
            c["type"] = _FakeType("VARCHAR")
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="column 'overall_score' type mismatch"):
        mod.upgrade()


def test_wrong_nullability_aborts_with_clear_error():
    tables = _matching_tables()
    for c in tables["resumes"]["columns"]:
        if c["name"] == "filename":
            c["nullable"] = True
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="column 'filename' nullability mismatch"):
        mod.upgrade()


def test_missing_foreign_key_aborts_with_clear_error():
    tables = _matching_tables()
    tables["interview_results"]["fks"] = [
        fk for fk in tables["interview_results"]["fks"] if fk["referred_table"] != "interview_sessions"
    ]
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="missing foreign key"):
        mod.upgrade()


def test_wrong_primary_key_aborts_with_clear_error():
    tables = _matching_tables()
    tables["resumes"]["pk"] = ["filename"]
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="primary key mismatch"):
        mod.upgrade()


def test_timezone_naive_timestamp_aborts_with_clear_error():
    tables = _matching_tables()
    for c in tables["interview_sessions"]["columns"]:
        if c["name"] == "created_at":
            c["type"] = _FakeType("TIMESTAMP WITHOUT TIME ZONE", timezone=False)
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="timezone mismatch"):
        mod.upgrade()


def test_partial_existing_mismatch_creates_nothing():
    # interview_sessions does NOT exist yet, while resumes EXISTS with a bad PK
    tables = {"resumes": _matching_tables()["resumes"]}
    tables["resumes"]["pk"] = ["filename"]
    created = []
    mod = _load_migration(_FakeInspector(tables), created)
    with pytest.raises(RuntimeError, match="existing table 'resumes'"):
        mod.upgrade()
    assert created == []
