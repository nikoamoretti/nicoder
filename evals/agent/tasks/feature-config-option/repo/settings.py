"""Settings come from a TOML file; anything missing takes its default."""
import tomllib

DEFAULTS = {"base_url": "https://api.example.test", "timeout": 10}


def load(path):
    """The settings in the file at `path`, with defaults filled in. A missing file means all defaults."""
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError:
        data = {}
    settings = {**DEFAULTS, **data}
    if not isinstance(settings["timeout"], int) or isinstance(settings["timeout"], bool) or settings["timeout"] <= 0:
        raise ValueError("timeout must be a whole number above 0")
    return settings
