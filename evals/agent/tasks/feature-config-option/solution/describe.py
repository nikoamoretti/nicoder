"""Show the settings in use, one per line."""


def describe(settings):
    return "\n".join([
        f"base_url = {settings['base_url']}",
        f"timeout = {settings['timeout']}",
        f"max_retries = {settings['max_retries']}",
    ])
