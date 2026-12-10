import app


def test_public_pages_render(client):
    for path in ('/', '/enter', '/singin', '/enter_email', '/enter_new_password'):
        response = client.get(path)
        assert response.status_code == 200, path


def test_unknown_page_returns_styled_404(client):
    response = client.get('/does-not-exist')
    assert response.status_code == 404
    assert 'Страница не найдена' in response.get_data(as_text=True)


def test_protected_route_redirects_anonymous_user(client):
    response = client.get('/maincomp')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/enter')


def test_post_without_csrf_token_is_rejected(client):
    response = client.post('/enter', data={'Login': 'user@example.com', 'Password': 'password'})
    assert response.status_code == 400


def test_post_with_csrf_token_passes_check(client, csrf_token, monkeypatch):
    monkeypatch.setattr(app, 'get_db_connection', lambda: None)
    response = client.post(
        '/enter',
        data={'Login': 'user@example.com', 'Password': 'password', 'csrf_token': csrf_token},
    )
    # БД в тестах недоступна, но CSRF-проверка пройдена и обработана ошибка подключения
    assert response.status_code == 200


def test_company_cannot_open_executor_dashboard(logged_in_company):
    response = logged_in_company.get('/mainex')
    assert response.status_code == 403


def test_executor_cannot_open_company_profile(logged_in_executor):
    response = logged_in_executor.get('/proforg')
    assert response.status_code == 403


def test_security_headers_are_set(client):
    response = client.get('/')
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['X-Frame-Options'] == 'SAMEORIGIN'
    assert response.headers['Referrer-Policy'] == 'same-origin'


def test_csrf_token_is_exposed_in_cookie(client):
    response = client.get('/enter')
    assert 'csrf_token=' in response.headers.get('Set-Cookie', '')
