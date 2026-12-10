import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as app_module  # noqa: E402


@pytest.fixture()
def flask_app():
    app_module.app.config.update(
        TESTING=True,
        SECRET_KEY='test-secret-key',
        SESSION_COOKIE_SECURE=False,
    )
    return app_module.app


@pytest.fixture()
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture()
def csrf_token(client):
    """Создаёт сессию с CSRF-токеном и возвращает его значение."""
    with client.session_transaction() as session_data:
        session_data['_csrf_token'] = 'test-csrf-token'
    return 'test-csrf-token'


@pytest.fixture()
def logged_in_company(client, monkeypatch):
    monkeypatch.setattr(app_module, 'validate_session', lambda: True)
    with client.session_transaction() as session_data:
        session_data['_csrf_token'] = 'test-csrf-token'
        session_data['loggedin'] = True
        session_data['incoming_id'] = 1
        session_data['role_id'] = app_module.ROLE_COMPANY
    return client


@pytest.fixture()
def logged_in_executor(client, monkeypatch):
    monkeypatch.setattr(app_module, 'validate_session', lambda: True)
    with client.session_transaction() as session_data:
        session_data['_csrf_token'] = 'test-csrf-token'
        session_data['loggedin'] = True
        session_data['incoming_id'] = 2
        session_data['role_id'] = app_module.ROLE_EXECUTOR
    return client
