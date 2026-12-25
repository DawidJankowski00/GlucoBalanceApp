"""Shared pytest fixtures: a fresh in-memory SQLite database for every test."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import glucobalance.models  # noqa: F401  (registers every table on Base.metadata)
from glucobalance.config import Settings
from glucobalance.db import Base, make_engine, make_session_factory
from glucobalance.main import create_app


@pytest.fixture
def engine() -> Iterator[Engine]:
    """An empty database with every table: in-memory SQLite, or the PostgreSQL server named in
    ``GBA_TEST_DATABASE_URL`` (CI runs the database tests on both)."""
    url = os.environ.get("GBA_TEST_DATABASE_URL")
    engine = make_engine(url or "sqlite://")
    if url:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """A session bound to the test engine, closed after the test."""
    with make_session_factory(engine)() as session:
        yield session


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    """A test client for an app that uses the test database."""
    settings = Settings(environment="test", secret_key="test-secret-key", llm_provider="none")
    with TestClient(create_app(settings, engine)) as client:
        yield client
