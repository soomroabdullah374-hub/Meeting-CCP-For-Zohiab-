import fakeredis
import pytest
from fakes import Rig


@pytest.fixture
def redis():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def rig(redis, tmp_path):
    return lambda rules=(), **kwargs: Rig(redis, tmp_path, list(rules), **kwargs)
