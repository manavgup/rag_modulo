"""Regression for native PostgreSQL enum creation during empty-database bootstrap."""

import pytest
from sqlalchemy import create_mock_engine

from rag_solution.models.collection import Collection
from rag_solution.models.prompt_template import PromptTemplate
from rag_solution.models.runtime_config import RuntimeConfig

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("table", "enum_name"),
    [
        (Collection.__table__, "collectionstatus"),
        (PromptTemplate.__table__, "prompttemplatetype"),
        (RuntimeConfig.__table__, "configscope"),
        (RuntimeConfig.__table__, "configcategory"),
    ],
)
def test_postgresql_enum_is_created_before_owning_table(table, enum_name: str) -> None:
    """Use actual mapped tables and the real PostgreSQL dialect DDL emitter."""
    statements: list[str] = []

    def capture(sql, *args, **kwargs) -> None:
        statements.append(str(sql.compile(dialect=engine.dialect)).strip())

    engine = create_mock_engine("postgresql+psycopg2://", capture)
    table.create(engine, checkfirst=False)

    enum_ddl = next((i for i, sql in enumerate(statements) if sql.startswith(f"CREATE TYPE {enum_name} AS ENUM")), None)
    table_ddl = next(i for i, sql in enumerate(statements) if sql.startswith(f"CREATE TABLE {table.name}"))
    assert enum_ddl is not None, f"Missing native enum DDL for {enum_name}: {statements}"
    assert enum_ddl < table_ddl, f"Enum {enum_name} must exist before {table.name}"
