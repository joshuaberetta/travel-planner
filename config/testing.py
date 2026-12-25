"""The test runner.

Each test starts with an empty cache, as it starts with an empty database, so
one test's counts (hourly and daily limits) never reach the next.

And the clock stands still: every test runs at NOW. Many tests place stays on
fixed dates "next spring" and ask what is ahead, so they passed or failed by
the day they were run on; several would have started failing on 1 January.
A test that needs another moment sets its own (mock.patch on timezone.now).
"""

from datetime import UTC, datetime
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._clock = mock.patch("django.utils.timezone.now", return_value=NOW)
        self._clock.start()
        before = SimpleTestCase._setup_and_call

        def _setup_and_call(case, *args, **kw):
            cache.clear()
            return before(case, *args, **kw)

        self._before = before
        SimpleTestCase._setup_and_call = _setup_and_call

    def teardown_test_environment(self, **kwargs):
        SimpleTestCase._setup_and_call = self._before
        self._clock.stop()
        super().teardown_test_environment(**kwargs)
