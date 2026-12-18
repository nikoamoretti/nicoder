"""Settings come from a TOML file; anything missing takes its default."""
import tomllib

DEFAULTS = {"base_url": "https://api.example.test", "timeout": 10, "max_retries": 3}


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def load(path):
    """The settings in the file at `path`, with defaults filled in. A missing file means all defaults."""
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError:
        data = {}
    settings = {**DEFAULTS, **data}
    if not _whole(settings["timeout"]) or settings["timeout"] <= 0:
        raise ValueError("timeout must be a whole number above 0")
    if not _whole(settings["max_retries"]) or settings["max_retries"] < 0:
        raise ValueError("max_retries must be a whole number of 0 or more")
    return settings
