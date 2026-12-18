import time
import unittest
from unittest import mock

import client


class Flaky:
    def __init__(self, failures, error=TimeoutError):
        self.failures, self.error, self.calls = failures, error, 0

    def __call__(self, url):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error("slow")
        return "page of " + url


class FetchRetriesTest(unittest.TestCase):
    def setUp(self):
        # backoff.pause is the only thing that waits, and it calls time.sleep: catch the waits there.
        self.waits = []
        patcher = mock.patch.object(time, "sleep", self.waits.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_works_first_time_without_waiting(self):
        transport = Flaky(0)
        self.assertEqual(client.fetch("u", transport), "page of u")
        self.assertEqual((transport.calls, self.waits), (1, []))

    def test_tries_again_after_a_timeout(self):
        transport = Flaky(2)
        self.assertEqual(client.fetch("u", transport), "page of u")
        self.assertEqual((transport.calls, self.waits), (3, [0.5, 1.0]))

    def test_gives_up_after_three_more_tries(self):
        transport = Flaky(99)
        with self.assertRaises(TimeoutError):
            client.fetch("u", transport)
        self.assertEqual((transport.calls, self.waits), (4, [0.5, 1.0, 2.0]))

    def test_other_errors_go_straight_through(self):
        transport = Flaky(1, error=ValueError)
        with self.assertRaises(ValueError):
            client.fetch("u", transport)
        self.assertEqual((transport.calls, self.waits), (1, []))


if __name__ == "__main__":
    unittest.main()
