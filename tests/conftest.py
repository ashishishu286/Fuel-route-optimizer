from uuid import uuid4

import pytest
from django.core.cache import cache


@pytest.fixture
def isolated_cache(settings):
    # Never flush Redis or invalidate a running demo's map links.
    settings.CACHES = {
        "default": {**settings.CACHES["default"], "KEY_PREFIX": "test-" + uuid4().hex}
    }
    yield
    cache.delete("prices-version")
