"""Talks to the API through a transport: a function (url, timeout) -> text."""


class Client:
    def __init__(self, settings, transport):
        self.settings = settings
        self.transport = transport

    def get(self, path):
        """The text at `path` of the API."""
        url = self.settings["base_url"].rstrip("/") + "/" + path.lstrip("/")
        return self.transport(url, self.settings["timeout"])
