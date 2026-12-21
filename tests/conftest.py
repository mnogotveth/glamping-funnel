import pytest

from funnel import db


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()
