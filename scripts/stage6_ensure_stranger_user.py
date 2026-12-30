#!/usr/bin/env python3
"""Ensure stranger user row exists (no collection membership) for evidence curl deny."""

from __future__ import annotations

import os
import uuid

from sqlalchemy import create_engine, text

STRANGER = os.environ.get("STAGE6_STRANGER_UUID", "00000000-0000-4000-8000-000000000099")


def main() -> None:
    url = (
        f"postgresql://{os.environ['COLLECTIONDB_USER']}:{os.environ['COLLECTIONDB_PASS']}"
        f"@{os.environ.get('COLLECTIONDB_HOST', '127.0.0.1')}:{os.environ.get('COLLECTIONDB_PORT', '5432')}"
        f"/{os.environ['COLLECTIONDB_NAME']}"
    )
    engine = create_engine(url)
    sid = uuid.UUID(STRANGER)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO users (id, ibm_id, email, name, role, created_at, updated_at)
                VALUES (
                    :id,
                    'stage6-stranger',
                    'stranger@stage6.test',
                    'Stage6 Stranger',
                    'end_user',
                    NOW(),
                    NOW()
                )
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {"id": sid},
        )
    print(STRANGER)


if __name__ == "__main__":
    main()