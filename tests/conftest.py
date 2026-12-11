import os

from requests import Session
import pytest

from ferry_cli.helpers.auth import Auth


class fakeAuth(Auth):
    def __init__(self):
        pass

    def __call__(self, s: Session) -> Session:
        return s


@pytest.fixture
def stash_env(monkeypatch):
    def inner(env_var):
        env_previous = os.getenv(env_var)
        monkeypatch.delenv(env_var, raising=False)
        yield
        if env_previous:
            os.environ[env_var] = env_previous

    return inner


@pytest.fixture
def mock_requests_timeout(monkeypatch):
    """Fixture that mocks requests.Session.request to capture timeout and raise TimeoutError."""
    import requests.exceptions

    captured_timeout = []

    def mock_request(self, method, url, **kwargs):
        # Capture the timeout if it was passed
        if "timeout" in kwargs:
            captured_timeout.append(kwargs["timeout"])
        # Raise a Timeout exception
        raise requests.exceptions.Timeout("Mocked timeout")

    # Monkeypatch the request method
    monkeypatch.setattr(Session, "request", mock_request)

    # Return a function to get the captured timeout values
    def get_captured_timeout():
        return captured_timeout.copy()

    return get_captured_timeout

