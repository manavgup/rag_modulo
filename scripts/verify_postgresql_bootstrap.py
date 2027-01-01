"""Verify fresh and repeated schema bootstrap against a disposable CI PostgreSQL server."""

import os
from uuid import uuid4

from sqlalchemy import URL, create_engine, inspect, select

from main import Base
from rag_solution.models.collection import Collection
from rag_solution.schemas.collection_schema import CollectionStatus


def main() -> None:
    """Use only the loopback port allocated by the CI-owned Docker container."""
    engine = create_engine(
        URL.create(
            "postgresql+psycopg2",
            username="bootstrap_test",
            password=os.environ["BOOTSTRAP_TEST_PASSWORD"],
            host="127.0.0.1",
            port=int(os.environ["BOOTSTRAP_TEST_PORT"]),
            database="bootstrap_test",
        )
    )
    try:
        assert not inspect(engine).get_table_names(), "Expected an empty disposable PostgreSQL database"
        Base.metadata.create_all(bind=engine)
        enum_names = {item["name"] for item in inspect(engine).get_enums()}
        required = {"collectionstatus", "prompttemplatetype", "configscope", "configcategory"}
        assert required <= enum_names, required - enum_names
        print(f"Created all four native enum types: {sorted(required)}")
        table = Collection.__table__
        collection_id = uuid4()
        with engine.begin() as connection:
            connection.execute(
                table.insert().values(
                    id=collection_id,
                    name="Bootstrap sentinel",
                    vector_db_name="bootstrap_sentinel",
                    status=CollectionStatus.CREATED,
                    is_private=True,
                )
            )
        Base.metadata.create_all(bind=engine)
        with engine.connect() as connection:
            value = connection.execute(select(table.c.status).where(table.c.id == collection_id)).scalar_one()
        assert value == CollectionStatus.CREATED
        print("Repeated bootstrap succeeded; sentinel collection and enum value preserved")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
