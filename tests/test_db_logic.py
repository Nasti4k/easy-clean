import app


class FakeCursor:
    def __init__(self, one=None, many=None, rowcount=0):
        self._one = one
        self._many = many or []
        self.rowcount = rowcount
        self.executed = []
        self.closed = False

    def execute(self, sql, params=()):
        self.executed.append((sql, params))
        return self

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self._cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def use_fake_db(monkeypatch, cursor):
    connection = FakeConnection(cursor)
    monkeypatch.setattr(app, 'get_db_connection', lambda: connection)
    return connection


def test_add_task_rejects_empty_notes(monkeypatch):
    def fail():
        raise AssertionError('БД не должна вызываться при невалидных данных')

    monkeypatch.setattr(app, 'get_db_connection', fail)
    assert app.add_task_to_db('', '2026-01-01', 1, 1) is False
    assert app.add_task_to_db('   ', '2026-01-01', 1, 1) is False
    assert app.add_task_to_db('Уборка', '', 1, 1) is False


def test_add_task_rejects_invalid_priority(monkeypatch):
    def fail():
        raise AssertionError('БД не должна вызываться при невалидном приоритете')

    monkeypatch.setattr(app, 'get_db_connection', fail)
    assert app.add_task_to_db('Уборка', '2026-01-01', 1, 99) is False
    assert app.add_task_to_db('Уборка', '2026-01-01', 1, 'high') is False


def test_add_task_saves_and_commits(monkeypatch):
    cursor = FakeCursor(rowcount=1)
    connection = use_fake_db(monkeypatch, cursor)

    assert app.add_task_to_db('  Уборка офиса  ', '2026-01-01', 7, 2) is True
    assert connection.committed is True
    assert cursor.closed is True
    assert connection.closed is True
    sql, params = cursor.executed[0]
    assert 'INSERT INTO Task' in sql
    assert params == ('Уборка офиса', '2026-01-01', 7, 2)


def test_move_task_requires_executor_company_match(monkeypatch):
    # JOIN Executor не нашёл задание в компании исполнителя
    cursor = FakeCursor(one=None)
    connection = use_fake_db(monkeypatch, cursor)

    assert app.move_task_to_in_progress(10, 3) is False
    assert len(cursor.executed) == 1
    assert 'JOIN Executor' in cursor.executed[0][0]


def test_move_task_moves_between_tables(monkeypatch):
    cursor = FakeCursor(one=('Помыть окна', '2026-02-01', 4, 1))
    connection = use_fake_db(monkeypatch, cursor)

    assert app.move_task_to_in_progress(10, 3) is True
    assert connection.committed is True
    queries = [sql for sql, _ in cursor.executed]
    assert any('INSERT INTO TaskInProgress' in sql for sql in queries)
    assert any('DELETE FROM Task' in sql for sql in queries)


def test_delete_from_archive_checks_company(monkeypatch):
    cursor = FakeCursor(rowcount=1)
    connection = use_fake_db(monkeypatch, cursor)

    assert app.delete_from_archive(5, 4) is True
    assert connection.committed is True
    sql, params = cursor.executed[0]
    assert 'corporation_id = ?' in sql
    assert params == (5, 4)


def test_delete_from_archive_reports_missing_task(monkeypatch):
    cursor = FakeCursor(rowcount=0)
    use_fake_db(monkeypatch, cursor)

    assert app.delete_from_archive(999, 4) is False


def test_search_executors_without_digits_skips_db(monkeypatch):
    def fail():
        raise AssertionError('БД не должна вызываться без цифр в запросе')

    monkeypatch.setattr(app, 'get_db_connection', fail)
    assert app.search_executors('') == []
    assert app.search_executors('телефон') == []
