"""Talks to the API through a transport: a function (url, timeout) -> text."""


class Client:
    def __init__(self, settings, transport):
        self.settings = settings
        self.transport = transport

    def get(self, path):
        """The text at `path` of the API. A dropped connection is tried again, max_retries more times."""
        url = self.settings["base_url"].rstrip("/") + "/" + path.lstrip("/")
        for left in range(self.settings.get("max_retries", 3), -1, -1):
            try:
                return self.transport(url, self.settings["timeout"])
            except ConnectionError:
                if left == 0:
                    raise
