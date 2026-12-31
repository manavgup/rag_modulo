"""Process-level per-user search config store with Postgres LISTEN/NOTIFY invalidation."""

from __future__ import annotations

import select
import threading
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from pydantic import UUID4
from sqlalchemy import text
from sqlalchemy.orm import Session

from core.logging_utils import get_logger
from rag_solution.file_management.database import SessionLocal, engine
from rag_solution.schemas.llm_model_schema import LLMModelOutput, ModelType
from rag_solution.schemas.llm_parameters_schema import LLMParametersOutput
from rag_solution.schemas.llm_provider_schema import LLMProviderConfig
from rag_solution.schemas.pipeline_schema import LLMProviderInfo, PipelineConfigOutput
from rag_solution.schemas.prompt_template_schema import PromptTemplateOutput, PromptTemplateType

logger = get_logger(__name__)

NOTIFY_CHANNEL = "user_config_invalidate"
CONFIG_TTL_SECONDS = 60.0

_LOAD_SQL = text(
    """
    SELECT
        p.id AS pipeline_id,
        p.user_id AS pipeline_user_id,
        p.collection_id AS pipeline_collection_id,
        p.name AS pipeline_name,
        p.description AS pipeline_description,
        p.chunking_strategy AS pipeline_chunking_strategy,
        p.embedding_model AS pipeline_embedding_model,
        p.retriever AS pipeline_retriever,
        p.context_strategy AS pipeline_context_strategy,
        p.enable_logging AS pipeline_enable_logging,
        p.max_context_length AS pipeline_max_context_length,
        p.timeout AS pipeline_timeout,
        p.config_metadata AS pipeline_config_metadata,
        p.is_default AS pipeline_is_default,
        p.provider_id AS pipeline_provider_id,
        p.created_at AS pipeline_created_at,
        p.updated_at AS pipeline_updated_at,
        pr.id AS provider_id,
        pr.name AS provider_name,
        pr.base_url AS provider_base_url,
        pr.api_key AS provider_api_key,
        pr.org_id AS provider_org_id,
        pr.project_id AS provider_project_id,
        pr.is_active AS provider_is_active,
        pr.is_default AS provider_is_default,
        pr.created_at AS provider_created_at,
        pr.updated_at AS provider_updated_at,
        m.id AS model_id,
        m.provider_id AS model_provider_id,
        m.model_id AS model_model_id,
        m.default_model_id AS model_default_model_id,
        m.model_type AS model_type,
        m.timeout AS model_timeout,
        m.max_retries AS model_max_retries,
        m.batch_size AS model_batch_size,
        m.retry_delay AS model_retry_delay,
        m.concurrency_limit AS model_concurrency_limit,
        m.stream AS model_stream,
        m.rate_limit AS model_rate_limit,
        m.is_default AS model_is_default,
        m.is_active AS model_is_active,
        m.created_at AS model_created_at,
        m.updated_at AS model_updated_at,
        lp.id AS param_id,
        lp.user_id AS param_user_id,
        lp.name AS param_name,
        lp.description AS param_description,
        lp.max_new_tokens AS param_max_new_tokens,
        lp.temperature AS param_temperature,
        lp.top_k AS param_top_k,
        lp.top_p AS param_top_p,
        lp.repetition_penalty AS param_repetition_penalty,
        lp.is_default AS param_is_default,
        lp.created_at AS param_created_at,
        lp.updated_at AS param_updated_at,
        t.id AS template_id,
        t.user_id AS template_user_id,
        t.name AS template_name,
        t.template_type AS template_type,
        t.system_prompt AS template_system_prompt,
        t.template_format AS template_format,
        t.input_variables AS template_input_variables,
        t.example_inputs AS template_example_inputs,
        t.context_strategy AS template_context_strategy,
        t.max_context_length AS template_max_context_length,
        t.stop_sequences AS template_stop_sequences,
        t.validation_schema AS template_validation_schema,
        t.is_default AS template_is_default,
        t.created_at AS template_created_at,
        t.updated_at AS template_updated_at
    FROM pipeline_configs p
    JOIN llm_providers pr ON pr.id = p.provider_id
    LEFT JOIN llm_models m ON m.provider_id = pr.id
    LEFT JOIN llm_parameters lp ON lp.user_id = p.user_id AND lp.is_default IS TRUE
    LEFT JOIN prompt_templates t
        ON t.user_id = p.user_id AND t.template_type = 'RAG_QUERY'
    WHERE p.user_id = :user_id
      AND p.collection_id IS NULL
      AND p.is_default IS TRUE
    """
)

_bound_user_config: ContextVar[UserSearchConfig | None] = ContextVar("user_search_config", default=None)
_store: UserSearchConfigStore | None = None
_store_lock = threading.Lock()


@dataclass(frozen=True)
class UserSearchConfig:
    user_id: UUID
    pipeline: PipelineConfigOutput
    provider: LLMProviderConfig
    models: tuple[LLMModelOutput, ...]
    parameters: LLMParametersOutput
    rag_template: PromptTemplateOutput
    loaded_at: float


def bind_user_search_config(config: UserSearchConfig | None) -> Token[UserSearchConfig | None]:
    return _bound_user_config.set(config)


def reset_user_search_config(token: Token[UserSearchConfig | None]) -> None:
    _bound_user_config.reset(token)


def current_user_search_config() -> UserSearchConfig | None:
    return _bound_user_config.get()


def get_user_search_config_store() -> UserSearchConfigStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = UserSearchConfigStore()
            _store.start_listener()
        return _store


def invalidate_user_search_config(user_id: UUID4, db: Session | None = None) -> None:
    get_user_search_config_store().invalidate_user(user_id, db)


def invalidate_all_search_config(db: Session | None = None) -> None:
    get_user_search_config_store().invalidate_all(db)


class UserSearchConfigStore:
    """In-process cache of UserSearchConfig keyed by user_id."""

    def __init__(self) -> None:
        self._cache: dict[UUID, UserSearchConfig] = {}
        self._lock = threading.Lock()
        self._notify_event = threading.Event()
        self._last_notify_at = 0.0
        self._listening = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start_listener(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._listening.clear()
        self._thread = threading.Thread(target=self._listen_loop, name="user-config-listen", daemon=True)
        self._thread.start()
        self._listening.wait(5)

    def stop_listener(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def get(self, user_id: UUID4, db: Session | None = None) -> UserSearchConfig | None:
        key = UUID(str(user_id))
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and now - cached.loaded_at < CONFIG_TTL_SECONDS:
                return cached
        loaded = self._load(key, db)
        if loaded is None:
            return None
        with self._lock:
            self._cache[key] = loaded
        return loaded

    def invalidate_user(self, user_id: UUID4, db: Session | None = None) -> None:
        key = UUID(str(user_id))
        with self._lock:
            self._cache.pop(key, None)
        self._notify(str(key), db)

    def invalidate_all(self, db: Session | None = None) -> None:
        with self._lock:
            self._cache.clear()
        self._notify("*", db)

    def wait_for_notify(self, timeout: float = 5.0) -> None:
        self.start_listener()
        self._notify_event.clear()
        self._notify_event.wait(timeout)
        self._notify_event.clear()

    def _drop_payload(self, payload: str) -> None:
        with self._lock:
            if payload == "*":
                self._cache.clear()
            else:
                self._cache.pop(UUID(payload), None)
        self._last_notify_at = time.monotonic()
        self._notify_event.set()

    def _notify(self, payload: str, db: Session | None) -> None:
        owns_session = db is None
        session = SessionLocal() if owns_session else db
        session.execute(text("SELECT pg_notify(:channel, :payload)"), {"channel": NOTIFY_CHANNEL, "payload": payload})
        session.commit()
        if owns_session:
            session.close()

    def _load(self, user_id: UUID, db: Session | None) -> UserSearchConfig | None:
        owns_session = db is None
        session = SessionLocal() if owns_session else db
        rows = session.execute(_LOAD_SQL, {"user_id": str(user_id)}).mappings().all()
        if owns_session:
            session.close()
        if not rows:
            return None
        first = rows[0]
        models: dict[UUID, LLMModelOutput] = {}
        templates: list[dict[str, Any]] = []
        seen_templates: set[UUID] = set()
        for row in rows:
            if row["model_id"] is not None:
                model_pk = row["model_id"]
                models[model_pk] = LLMModelOutput(
                    id=model_pk,
                    provider_id=row["model_provider_id"],
                    model_id=row["model_model_id"],
                    default_model_id=row["model_default_model_id"],
                    model_type=ModelType(str(row["model_type"]).lower()),
                    timeout=row["model_timeout"],
                    max_retries=row["model_max_retries"],
                    batch_size=row["model_batch_size"],
                    retry_delay=row["model_retry_delay"],
                    concurrency_limit=row["model_concurrency_limit"],
                    stream=row["model_stream"],
                    rate_limit=row["model_rate_limit"],
                    is_default=row["model_is_default"],
                    is_active=row["model_is_active"],
                    created_at=row["model_created_at"],
                    updated_at=row["model_updated_at"],
                )
            template_id = row["template_id"]
            if template_id is not None and template_id not in seen_templates:
                seen_templates.add(template_id)
                templates.append(row)
        template_row = next((row for row in templates if row["template_is_default"]), None)
        if template_row is None:
            template_row = max(templates, key=lambda row: row["template_created_at"])
        provider = LLMProviderConfig(
            id=first["provider_id"],
            name=first["provider_name"],
            base_url=first["provider_base_url"],
            api_key=first["provider_api_key"],
            org_id=first["provider_org_id"],
            project_id=first["provider_project_id"],
            is_active=first["provider_is_active"],
            is_default=first["provider_is_default"],
            created_at=first["provider_created_at"],
            updated_at=first["provider_updated_at"],
        )
        pipeline = PipelineConfigOutput(
            id=first["pipeline_id"],
            user_id=first["pipeline_user_id"],
            collection_id=first["pipeline_collection_id"],
            name=first["pipeline_name"],
            description=first["pipeline_description"],
            chunking_strategy=first["pipeline_chunking_strategy"],
            embedding_model=first["pipeline_embedding_model"],
            retriever=first["pipeline_retriever"],
            context_strategy=first["pipeline_context_strategy"],
            enable_logging=first["pipeline_enable_logging"],
            max_context_length=first["pipeline_max_context_length"],
            timeout=first["pipeline_timeout"],
            config_metadata=first["pipeline_config_metadata"],
            is_default=first["pipeline_is_default"],
            provider_id=first["pipeline_provider_id"],
            provider=LLMProviderInfo(
                id=provider.id,
                name=provider.name,
                base_url=provider.base_url,
                is_active=provider.is_active,
                is_default=provider.is_default,
            ),
            created_at=first["pipeline_created_at"],
            updated_at=first["pipeline_updated_at"],
        )
        parameters = LLMParametersOutput(
            id=first["param_id"],
            user_id=first["param_user_id"],
            name=first["param_name"],
            description=first["param_description"],
            max_new_tokens=first["param_max_new_tokens"],
            temperature=first["param_temperature"],
            top_k=first["param_top_k"],
            top_p=first["param_top_p"],
            repetition_penalty=first["param_repetition_penalty"],
            is_default=first["param_is_default"],
            created_at=first["param_created_at"],
            updated_at=first["param_updated_at"],
        )
        rag_template = PromptTemplateOutput(
            id=template_row["template_id"],
            user_id=template_row["template_user_id"],
            name=template_row["template_name"],
            template_type=PromptTemplateType(template_row["template_type"]),
            system_prompt=template_row["template_system_prompt"],
            template_format=template_row["template_format"],
            input_variables=template_row["template_input_variables"],
            example_inputs=template_row["template_example_inputs"],
            context_strategy=template_row["template_context_strategy"],
            max_context_length=template_row["template_max_context_length"],
            stop_sequences=template_row["template_stop_sequences"],
            validation_schema=template_row["template_validation_schema"],
            is_default=template_row["template_is_default"],
            created_at=template_row["template_created_at"],
            updated_at=template_row["template_updated_at"],
        )
        return UserSearchConfig(
            user_id=user_id,
            pipeline=pipeline,
            provider=provider,
            models=tuple(models.values()),
            parameters=parameters,
            rag_template=rag_template,
            loaded_at=time.monotonic(),
        )

    def _listen_loop(self) -> None:
        url = engine.url
        conn = psycopg2.connect(
            dbname=url.database,
            user=url.username,
            password=url.password,
            host=url.host,
            port=url.port,
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cursor = conn.cursor()
        cursor.execute(f"LISTEN {NOTIFY_CHANNEL}")
        self._listening.set()
        while not self._stop.is_set():
            ready, _, _ = select.select([conn], [], [], 1.0)
            if not ready:
                continue
            conn.poll()
            while conn.notifies:
                notice = conn.notifies.pop(0)
                self._drop_payload(notice.payload)
        cursor.close()
        conn.close()
