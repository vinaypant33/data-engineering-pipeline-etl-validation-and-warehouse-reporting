import datetime as dt

import pytest

from etl.generate import generate

RUN_DATE = dt.date(2026, 1, 10)


@pytest.fixture(scope="session")
def incoming(tmp_path_factory):
    """One small generated set of source files, shared (read-only) by the tests."""
    path = tmp_path_factory.mktemp("src") / "incoming"
    generate(path, n_customers=120, n_products=25, days=90)
    return path


@pytest.fixture()
def fresh_incoming(tmp_path):
    """A private copy for tests that modify the source files."""
    path = tmp_path / "incoming"
    generate(path, n_customers=120, n_products=25, days=90)
    return path
