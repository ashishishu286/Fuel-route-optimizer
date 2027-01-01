"""Each session owns a new PostgreSQL database. Each test owns its Redis prefix."""

from contextlib import contextmanager
from uuid import uuid4

import psycopg
import pytest
import requests
from alembic.config import Config
from psycopg import sql
from sqlalchemy import create_engine, delete, event, text

from alembic import command
from app import config
from app.database import SessionLocal, engine
from app.models import Station
from app.services.trip_cache import cache


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("Unexpected live HTTP request")

    monkeypatch.setattr(requests.Session, "send", unexpected)


@pytest.fixture(scope="session")
def test_engine():
    name = "test_fuel_" + uuid4().hex
    url = config.DATABASE_URL
    with psycopg.connect(
        host=url.host,
        port=url.port,
        dbname="postgres",
        user=url.username,
        password=url.password,
        autocommit=True,
    ) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        test_db = create_engine(url.set(database=name))
        try:
            with test_db.connect() as connection:
                if connection.scalar(text("SELECT current_database()")) != name:
                    raise RuntimeError("Test database isolation check failed")
            migration = Config(str(config.BASE_DIR / "alembic.ini"))
            migration.attributes["engine"] = test_db
            command.upgrade(migration, "head")
            SessionLocal.configure(bind=test_db)
            yield test_db
        finally:
            SessionLocal.configure(bind=engine)
            test_db.dispose()
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def db(test_engine):
    # The importer really commits. Clear only our private database between cases.
    with test_engine.begin() as connection:
        connection.execute(delete(Station))
    return test_engine


@pytest.fixture
def isolated_cache(monkeypatch):
    prefix = "test-" + uuid4().hex + ":1:"
    monkeypatch.setattr(config, "CACHE_PREFIX", prefix)
    yield
    keys = list(cache.scan_iter(match=prefix + "*"))
    if keys:
        cache.delete(*keys)


@contextmanager
def count_queries(engine):
    statements = []

    def track(conn, cursor, statement, params, context, many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", track)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", track)


@pytest.fixture
def assert_num_queries(db):
    @contextmanager
    def check(expected):
        with count_queries(db) as queries:
            yield
        assert len(queries) == expected, queries

    return check


@pytest.fixture
def add_station(db):
    def create(**values):
        with SessionLocal.begin() as session:
            session.add(Station(**values))

    return create
