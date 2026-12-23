"""Live tests (marked `live`) call real YouTube/APIs. When YouTube blocks the current network
(IP block / bot check / rate limit), that is an environment condition we documented, not a code
bug — so such a failure is reported as SKIPPED with the reason. Any other failure still fails.
Run offline-only tests with:  pytest -m "not live"
"""

import pytest

BLOCK_SIGNS = ("IpBlocked", "RequestBlocked", "confirm you're not a bot", "not a bot", "Too Many Requests", "HTTP Error 429")


def _chain_text(exc: BaseException) -> str:
    parts, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        parts.append(f"{type(exc).__name__}: {exc}")
        exc = exc.__cause__ or exc.__context__
    return " | ".join(parts)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    try:
        return (yield)
    except Exception as e:
        text = _chain_text(e)
        if item.get_closest_marker("live") and any(s in text for s in BLOCK_SIGNS):
            pytest.skip(f"YouTube blocked this network (environment, not a code bug): {text[:160]}")
        raise
