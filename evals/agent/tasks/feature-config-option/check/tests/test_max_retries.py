import unittest

from client import Client
from describe import describe
from settings import load
from test_settings import load_text


class Flaky:
    """Fails with ConnectionError the first `failures` times."""

    def __init__(self, failures, error=ConnectionError):
        self.failures, self.error, self.calls = failures, error, 0

    def __call__(self, url, timeout):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error("down")
        return f"ok {url} {timeout}"


class MaxRetriesTest(unittest.TestCase):
    def test_default_is_three(self):
        self.assertEqual(load("/no/such/file.toml")["max_retries"], 3)

    def test_read_from_the_file(self):
        self.assertEqual(load_text("max_retries = 0")["max_retries"], 0)
        self.assertEqual(load_text("max_retries = 5\ntimeout = 2")["max_retries"], 5)

    def test_bad_values(self):
        for text in ("max_retries = -1", "max_retries = 1.5", 'max_retries = "2"', "max_retries = true"):
            with self.assertRaises(ValueError, msg=text):
                load_text(text)

    def test_tries_again_until_it_works(self):
        transport = Flaky(2)
        client = Client(load_text("max_retries = 2"), transport)
        self.assertEqual(client.get("/a"), "ok https://api.example.test/a 10")
        self.assertEqual(transport.calls, 3)

    def test_gives_up_after_max_retries(self):
        transport = Flaky(10)
        with self.assertRaises(ConnectionError):
            Client(load_text("max_retries = 2"), transport).get("/a")
        self.assertEqual(transport.calls, 3)

    def test_zero_means_one_try(self):
        transport = Flaky(1)
        with self.assertRaises(ConnectionError):
            Client(load_text("max_retries = 0"), transport).get("/a")
        self.assertEqual(transport.calls, 1)

    def test_other_errors_are_not_retried(self):
        transport = Flaky(1, error=ValueError)
        with self.assertRaises(ValueError):
            Client(load_text(""), transport).get("/a")
        self.assertEqual(transport.calls, 1)

    def test_describe_lists_it(self):
        lines = describe(load_text("max_retries = 4")).splitlines()
        self.assertEqual(lines, ["base_url = https://api.example.test", "timeout = 10", "max_retries = 4"])


if __name__ == "__main__":
    unittest.main()
