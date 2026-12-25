"""The test runner: each test starts with an empty cache, as it starts with
an empty database, so one test's counts (hourly and daily limits) never
reach the next."""

from django.core.cache import cache
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        before = SimpleTestCase._setup_and_call

        def _setup_and_call(case, *args, **kw):
            cache.clear()
            return before(case, *args, **kw)

        self._before = before
        SimpleTestCase._setup_and_call = _setup_and_call

    def teardown_test_environment(self, **kwargs):
        SimpleTestCase._setup_and_call = self._before
        super().teardown_test_environment(**kwargs)
