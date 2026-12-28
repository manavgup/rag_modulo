"""Regression coverage for the shared Pymilvus default-channel lifecycle."""

import importlib
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pymilvus import MilvusException, connections

from core.config import Settings, get_settings
from vectordbs import milvus_store
from vectordbs.milvus_store import MilvusStore

pytestmark = pytest.mark.unit


@pytest.fixture
def settings() -> Settings:
    return get_settings().model_copy(update={"milvus_host": "milvus-e2e", "milvus_port": 19530})


def test_locked_sdk_registers_combined_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise real pinned SDK connection registration; stub the remote gRPC transport only."""
    sdk = importlib.import_module("pymilvus.orm.connections")
    handler = Mock()
    monkeypatch.setattr(sdk, "GrpcHandler", Mock(return_value=handler))
    alias = f"address-regression-{uuid4().hex}"
    try:
        connections.connect(alias, host="milvus-e2e", port=19530)
        address = connections.get_connection_addr(alias)
        assert address["address"] == "milvus-e2e:19530"
        assert "host" not in address and "port" not in address
        assert connections.has_connection(alias)
    finally:
        connections.remove_connection(alias)


def test_healthy_same_address_does_not_close_active_rpc(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """Represent a concurrent load/create RPC over a shared channel as in the hosted failure."""
    sdk = Mock()
    sdk.get_connection_addr.return_value = {"address": "milvus-e2e:19530", "user": ""}
    sdk.has_connection.return_value = True
    closed = Event()
    active = Event()
    release = Event()
    sdk.disconnect.side_effect = lambda _alias: closed.set()
    monkeypatch.setattr(milvus_store, "connections", sdk)
    list_collections = Mock(return_value=[])
    monkeypatch.setattr(milvus_store.utility, "list_collections", list_collections)

    def pending_rpc() -> str:
        active.set()
        assert release.wait(5), "RPC release timed out"
        if closed.is_set():
            raise RuntimeError("Cannot invoke RPC: Channel closed!")
        return "RPC completed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        rpc = pool.submit(pending_rpc)
        assert active.wait(5)
        try:
            # A health/other request creates another MilvusStore while an RPC is in flight.
            pool.submit(MilvusStore, settings).result(timeout=5)
        finally:
            release.set()
        assert rpc.result(timeout=5) == "RPC completed"

    list_collections.assert_called_once()
    sdk.disconnect.assert_not_called()
    sdk.connect.assert_not_called()


def test_concurrent_initializers_establish_only_one_same_endpoint_connection(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    """Cold concurrent initializers must serialize connection establishment and reuse it."""
    sdk = Mock()
    state: dict[str, str] = {}
    first_started = Event()
    second_connect = Event()
    release = Event()

    sdk.get_connection_addr.side_effect = lambda _alias: dict(state)
    sdk.has_connection.side_effect = lambda _alias: bool(state)

    def connect(alias: str, *, host: str, port: int) -> None:
        if first_started.is_set():
            second_connect.set()
        first_started.set()
        assert release.wait(5), "Connection release timed out"
        state["address"] = f"{host}:{port}"

    sdk.connect.side_effect = connect
    monkeypatch.setattr(milvus_store, "connections", sdk)
    monkeypatch.setattr(milvus_store.utility, "list_collections", Mock(return_value=[]))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(MilvusStore, settings)
        assert first_started.wait(5)
        second = pool.submit(MilvusStore, settings)
        try:
            second_connect.wait(0.25)
        finally:
            release.set()
        first.result(timeout=5)
        second.result(timeout=5)

    sdk.connect.assert_called_once_with("default", host="milvus-e2e", port=19530)


@pytest.mark.parametrize(
    ("address", "connected", "probe_fails"),
    [
        ("different-host:19530", True, False),
        ("milvus-e2e:19999", True, False),
        ("milvus-e2e:19530", False, False),
        ("milvus-e2e:19530", True, True),
    ],
    ids=["changed-host", "changed-port", "disconnected-alias", "stale-channel"],
)
def test_changed_disconnected_or_stale_connection_reconnects(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, address: str, connected: bool, probe_fails: bool
) -> None:
    sdk = Mock()
    sdk.get_connection_addr.return_value = {"address": address, "user": ""}
    sdk.has_connection.return_value = connected
    monkeypatch.setattr(milvus_store, "connections", sdk)
    probe = Mock(side_effect=MilvusException(message="stale channel")) if probe_fails else Mock(return_value=[])
    monkeypatch.setattr(milvus_store.utility, "list_collections", probe)

    MilvusStore(settings)

    if probe_fails:
        probe.assert_called_once()
    else:
        probe.assert_not_called()
    sdk.disconnect.assert_called_once_with("default")
    sdk.connect.assert_called_once_with("default", host="milvus-e2e", port=19530)
