"""Easy Clean — веб-сервис управления заданиями клининговой компании.

Учебный full-stack проект: Flask + SQL Server + Jinja2/JavaScript.
Конфигурация читается из переменных окружения (см. .env.example).
"""
import hmac
import os
import re
import secrets
import smtplib
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from functools import wraps
from pathlib import Path

import pyodbc
from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from itsdangerous import URLSafeTimedSerializer
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from dotenv import load_dotenv
except ImportError:  # зависимость нужна только для локального запуска
    def load_dotenv(*args, **kwargs):
        return False


load_dotenv()

BASE_DIR = Path(__file__).resolve().parent


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {'1', 'true', 'yes', 'on'}


def load_secret_key():
    """Берёт SECRET_KEY из окружения или из локального instance/secret_key."""
    env_key = os.getenv('SECRET_KEY')
    if env_key:
        return env_key
    instance_dir = BASE_DIR / 'instance'
    instance_dir.mkdir(exist_ok=True)
    key_file = instance_dir / 'secret_key'
    if key_file.exists():
        return key_file.read_text(encoding='utf-8').strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding='utf-8')
    return key


app = Flask(__name__)
app.config.update(
    SECRET_KEY=load_secret_key(),
    PERMANENT_SESSION_LIFETIME=timedelta(days=1),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=env_bool('SESSION_COOKIE_SECURE', False),
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_REFRESH_EACH_REQUEST=True,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    UPLOAD_FOLDER=str(BASE_DIR / 'static' / 'uploads'),
)

app.logger.setLevel(os.getenv('LOG_LEVEL', 'INFO').upper())

ROLE_COMPANY = '1'
ROLE_EXECUTOR = '2'

# Отправка email (значения задаются в .env, см. .env.example)
MAIL_SERVER = os.getenv('MAIL_SERVER', 'smtp.gmail.com')
MAIL_PORT = int(os.getenv('MAIL_PORT', '587'))
MAIL_USERNAME = os.getenv('MAIL_USERNAME', '')
MAIL_PASSWORD = os.getenv('MAIL_PASSWORD', '')

# Firebase Realtime Database (чат). Без этих значений чат отключается.
FIREBASE_CONFIG = {
    'apiKey': os.getenv('FIREBASE_API_KEY', ''),
    'authDomain': os.getenv('FIREBASE_AUTH_DOMAIN', ''),
    'databaseURL': os.getenv('FIREBASE_DATABASE_URL', ''),
    'projectId': os.getenv('FIREBASE_PROJECT_ID', ''),
    'storageBucket': os.getenv('FIREBASE_STORAGE_BUCKET', ''),
    'messagingSenderId': os.getenv('FIREBASE_MESSAGING_SENDER_ID', ''),
    'appId': os.getenv('FIREBASE_APP_ID', ''),
}

# Токен для восстановления пароля
serializer = URLSafeTimedSerializer(app.config['SECRET_KEY'], salt='reset-password')

# Подключение к SQL Server
DB_SERVER = os.getenv('DB_SERVER', 'localhost')
DB_NAME = os.getenv('DB_NAME', 'EasyClean')
DB_USER = os.getenv('DB_USER', '')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_DRIVER = os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server')
DB_TRUSTED_CONNECTION = env_bool('DB_TRUSTED_CONNECTION', True)


def build_conn_str():
    parts = [
        f'DRIVER={{{DB_DRIVER}}}',
        f'SERVER={DB_SERVER}',
        f'DATABASE={DB_NAME}',
    ]
    if DB_TRUSTED_CONNECTION or not DB_USER:
        parts.append('Trusted_Connection=yes')
    else:
        parts.append(f'UID={DB_USER}')
        parts.append(f'PWD={DB_PASSWORD}')
    return ';'.join(parts) + ';'


conn_str = build_conn_str()

# Загрузка фото и проверка формата
UPLOAD_FOLDER = app.config['UPLOAD_FOLDER']
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_avatar(file_storage, prefix):
    """Проверяет, что файл действительно изображение, и сохраняет его.

    Возвращает относительный путь для БД или None, если файл не подходит.
    """
    if not file_storage or not file_storage.filename or not allowed_file(file_storage.filename):
        return None
    try:
        with Image.open(file_storage.stream) as image:
            image.verify()
            detected_format = (image.format or '').lower()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        return None

    extension = {'jpeg': 'jpg', 'png': 'png', 'gif': 'gif', 'webp': 'webp'}.get(detected_format)
    if not extension:
        return None

    file_storage.stream.seek(0)
    filename = f'{prefix}_{uuid.uuid4().hex}.{extension}'
    file_storage.save(os.path.join(UPLOAD_FOLDER, filename))
    return f'uploads/{filename}'


def delete_uploaded_file(db_path):
    """Удаляет старый файл аватарки, если он лежит в static/uploads."""
    if not db_path or not db_path.startswith('uploads/'):
        return
    path = BASE_DIR / 'static' / db_path
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        app.logger.warning('Не удалось удалить старый файл: %s', path)


# --- CSRF-защита (double-submit cookie + заголовок X-CSRF-Token) ---
@app.before_request
def ensure_csrf_token():
    if '_csrf_token' not in session:
        session['_csrf_token'] = secrets.token_urlsafe(32)


@app.before_request
def csrf_protect():
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        expected = session.get('_csrf_token')
        provided = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            app.logger.warning('CSRF check failed: %s %s', request.method, request.path)
            abort(400, description='CSRF token missing or invalid')


def hash_password(password):
    return generate_password_hash(password)


def verify_password(stored, candidate):
    """Проверяет пароль. Возвращает (ok, needs_rehash).

    Поддерживает пароли, сохранённые старым кодом в открытом виде:
    после успешного входа такой пароль автоматически перехешируется.
    """
    if not stored or candidate is None:
        return False, False
    stored = str(stored)
    is_hash = stored.startswith(('pbkdf2:', 'scrypt:'))
    if is_hash:
        try:
            return check_password_hash(stored, candidate), False
        except (ValueError, TypeError):
            return False, False
    return hmac.compare_digest(stored, str(candidate)), True

# Обновление ссесии при активности
@app.before_request
def make_session_permanent():
    session.permanent = True
    session['last_activity'] = datetime.now().isoformat()

# Проверка ссесии после выполнения запросов
@app.before_request
def check_session():
    if request.endpoint == 'static':
        return None
    
    public_routes = [
        'index', 'enter', 'singin', 'role',
        'enter_email', 'enter_new_password',
        'reset_password_request', 'reset_password',
    ]
    
    if not request.endpoint:
        return None
    
    if request.endpoint not in public_routes:
        if 'loggedin' not in session or 'incoming_id' not in session:
            session.clear()
            return redirect(url_for('enter'))
        
        last_activity = session.get('last_activity')
        if last_activity:
            try:
                last_time = datetime.fromisoformat(last_activity)
                if datetime.now() - last_time > timedelta(days=1):
                    session.clear()
                    return redirect(url_for('enter'))
            except (TypeError, ValueError):
                session.clear()
                return redirect(url_for('enter'))
        
        # Проверяем, что пользователь всё ещё существует в БД
        if not validate_session():
            session.clear()
            return redirect(url_for('enter'))
        
        session['last_activity'] = datetime.now().isoformat()


# Декоратор для проверки авторизации
def login_required(view):
    @wraps(view)
    def decorated_function(*args, **kwargs):
        if 'loggedin' not in session or 'incoming_id' not in session:
            session.clear()
            return redirect(url_for('enter'))
        return view(*args, **kwargs)
    return decorated_function


def current_role():
    return str(session.get('role_id', session.get('role', '')))


def role_required(*roles):
    """Разрешает маршрут только указанным ролям (1 — компания, 2 — исполнитель)."""
    def decorator(view):
        @wraps(view)
        def decorated_function(*args, **kwargs):
            if 'loggedin' not in session:
                session.clear()
                return redirect(url_for('enter'))
            if current_role() not in roles:
                abort(403)
            return view(*args, **kwargs)
        return decorated_function
    return decorator


# Проверка корректности email
def validate_email(address):
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, address or '') is not None


# Получение заданий компании с сортировкой по приоритету (далее по id)
def get_tasks_for_company(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT task_id, notes, [date], priority
                FROM Task
                WHERE corporation_id = ?
                ORDER BY
                    CASE WHEN priority IS NULL THEN 999 ELSE priority END,
                    task_id DESC
            """, (corporation_id,))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Не удалось получить задания компании: %s', exc)
        return []


def get_tasks_for_executor(corporation_id):
    """Задания, доступные исполнителю компании (та же выборка, что и у компании)."""
    return get_tasks_for_company(corporation_id)


# Добавление задания в БД
def add_task_to_db(notes, date, corporation_id, priority):
    if not notes or not str(notes).strip() or not date:
        return False
    try:
        priority = int(priority)
    except (TypeError, ValueError):
        return False
    if priority not in (1, 2, 3):
        return False

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                "INSERT INTO Task (notes, date, corporation_id, priority) VALUES (?, ?, ?, ?)",
                (notes.strip(), date, corporation_id, priority),
            )
        return True
    except Exception as exc:
        app.logger.exception('Не удалось добавить задание: %s', exc)
        return False
    

# Точка для подключения к БД
def get_db_connection():
    try:
        return pyodbc.connect(conn_str)
    except Exception as exc:
        app.logger.exception('Ошибка подключения к БД: %s', exc)
        return None


@contextmanager
def db_cursor(commit=False):
    """Контекстный менеджер: всегда закрывает cursor и connection."""
    conn = get_db_connection()
    if conn is None:
        raise RuntimeError('Нет подключения к базе данных')
    cursor = conn.cursor()
    try:
        yield cursor
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def get_company_id_for_user(incoming_id):
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT corporation_id FROM Corporation WHERE incoming_id = ?',
            (incoming_id,),
        )
        row = cursor.fetchone()
        return row[0] if row else None


def get_executor_for_user(incoming_id):
    """Возвращает (executor_id, corporation_id) текущего исполнителя."""
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT executor_id, corporation_id FROM Executor WHERE incoming_id = ?',
            (incoming_id,),
        )
        return cursor.fetchone()


def task_belongs_to_company(task_id, corporation_id):
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT 1 FROM Task WHERE task_id = ? AND corporation_id = ?',
            (task_id, corporation_id),
        )
        return cursor.fetchone() is not None


def progress_belongs_to_company(progress_id, corporation_id):
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT 1 FROM TaskInProgress WHERE progress_id = ? AND corporation_id = ?',
            (progress_id, corporation_id),
        )
        return cursor.fetchone() is not None


def progress_belongs_to_executor(progress_id, executor_id):
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT 1 FROM TaskInProgress WHERE progress_id = ? AND executor_id = ?',
            (progress_id, executor_id),
        )
        return cursor.fetchone() is not None


# Проверка текущего пользователя(его существование в БД) и его сессии
def validate_session():
    if 'loggedin' not in session or 'incoming_id' not in session:
        return False
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT incoming_id FROM Incoming WHERE incoming_id = ?',
                (session['incoming_id'],),
            )
            return cursor.fetchone() is not None
    except Exception as exc:
        app.logger.exception('Ошибка при проверке сессии: %s', exc)
        return False


# Поиск свободных исполнителей по номеру телефона
def search_executors(phone_query):
    search_digits = re.sub(r'\D', '', phone_query or '')
    if not search_digits:
        return []
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT executor_id, name, phone, avatar
                FROM Executor
                WHERE REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(phone, '-', ''), ' ', ''), '(', ''), ')', ''), '+', '') LIKE ?
                AND corporation_id IS NULL
            """, (f'%{search_digits}%',))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при поиске исполнителей: %s', exc)
        return []


# Добавление свободного исполнителя в компанию
def add_executor_to_company(executor_id, incoming_id):
    try:
        corporation_id = get_company_id_for_user(incoming_id)
        if not corporation_id:
            return False
        with db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE Executor
                SET corporation_id = ?
                WHERE executor_id = ? AND corporation_id IS NULL
            """, (corporation_id, executor_id))
            return cursor.rowcount > 0
    except Exception as exc:
        app.logger.exception('Ошибка при добавлении исполнителя: %s', exc)
        return False


# Удаление исполнителя из компании
def remove_executor_from_company(executor_id, corporation_id):
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE Executor
                SET corporation_id = NULL
                WHERE executor_id = ? AND corporation_id = ?
            """, (executor_id, corporation_id))
            return cursor.rowcount > 0
    except Exception as exc:
        app.logger.exception('Ошибка при удалении исполнителя: %s', exc)
        return False


# Получение информации о компании
def get_comp_info(incoming_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT name, specific FROM Corporation WHERE incoming_id = ?',
                (incoming_id,),
            )
            return cursor.fetchone()
    except Exception as exc:
        app.logger.warning('Ошибка при получении данных компании: %s', exc)
        return None


# Получение информации об исполнителе
def get_executor_info(incoming_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT name, phone FROM Executor WHERE incoming_id = ?',
                (incoming_id,),
            )
            return cursor.fetchone()
    except Exception as exc:
        app.logger.warning('Ошибка при получении данных исполнителя: %s', exc)
        return None


# Получение названия компании по corporation_id
def get_company_name(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT name FROM Corporation WHERE corporation_id = ?',
                (corporation_id,),
            )
            company = cursor.fetchone()
            return company[0] if company else None
    except Exception as exc:
        app.logger.warning('Ошибка при получении названия компании: %s', exc)
        return None


# Получение corporation_id исполнителя
def get_executor_corporation_id(incoming_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT corporation_id FROM Executor WHERE incoming_id = ?',
                (incoming_id,),
            )
            result = cursor.fetchone()
            return result[0] if result else None
    except Exception as exc:
        app.logger.warning('Ошибка при получении corporation_id исполнителя: %s', exc)
        return None


# Перемещение задания в задания в процессе
def move_task_to_in_progress(task_id, executor_id):
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute("""
                SELECT t.notes, t.date, t.corporation_id, t.priority
                FROM Task t
                JOIN Executor e ON e.executor_id = ?
                WHERE t.task_id = ? AND t.corporation_id = e.corporation_id
            """, (executor_id, task_id))
            task = cursor.fetchone()
            if not task:
                return False

            cursor.execute("""
                INSERT INTO TaskInProgress (notes, date, corporation_id, executor_id, priority)
                VALUES (?, ?, ?, ?, ?)
            """, (task[0], task[1], task[2], executor_id, task[3]))

            cursor.execute("DELETE FROM Task WHERE task_id = ?", (task_id,))
        return True
    except Exception as exc:
        app.logger.exception('Ошибка при перемещении задания: %s', exc)
        return False

# Получение заданий в процессе
def get_in_progress_tasks(executor_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT progress_id, notes, date, priority
                FROM TaskInProgress
                WHERE executor_id = ?
                ORDER BY
                    CASE WHEN priority IS NULL THEN 999 ELSE priority END,
                    added_date DESC
            """, (executor_id,))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при чтении заданий в процессе: %s', exc)
        return []

# Отметка задания как выполненное и перемещение его в архив
def mark_task_as_completed(progress_id):
    return move_task_to_archive(progress_id)

# Получение заданий в процессе всех исполнителей компании
def get_company_in_progress_tasks(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT tip.progress_id, tip.notes, tip.date, e.name AS executor_name, tip.priority
                FROM TaskInProgress tip
                JOIN Executor e ON tip.executor_id = e.executor_id
                WHERE tip.corporation_id = ?
                ORDER BY
                    CASE WHEN tip.priority IS NULL THEN 999 ELSE tip.priority END,
                    tip.added_date DESC
            """, (corporation_id,))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при чтении заданий в процессе компании: %s', exc)
        return []

# Перемещение задания в процессе в архив
def move_task_to_archive(progress_id):
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute("""
                SELECT notes, date, corporation_id, executor_id, priority
                FROM TaskInProgress
                WHERE progress_id = ?
            """, (progress_id,))
            task = cursor.fetchone()
            if not task:
                return False

            cursor.execute("""
                INSERT INTO Archive (corporation_id, executor_id, notes, date, priority)
                VALUES (?, ?, ?, ?, ?)
            """, (task[2], task[3], task[0], task[1], task[4]))

            cursor.execute("DELETE FROM TaskInProgress WHERE progress_id = ?", (progress_id,))
        return True
    except Exception as exc:
        app.logger.exception('Ошибка при перемещении в архив: %s', exc)
        return False


# Получение архивных заданий компании
def get_archived_tasks(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT archive_id, notes, date, executor_id
                FROM Archive
                WHERE corporation_id = ?
                ORDER BY archive_id DESC
            """, (corporation_id,))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при чтении архива: %s', exc)
        return []


# Удаление задания из архива (для компании)
def delete_from_archive(archive_id, corporation_id):
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'DELETE FROM Archive WHERE archive_id = ? AND corporation_id = ?',
                (archive_id, corporation_id),
            )
            return cursor.rowcount > 0
    except Exception as exc:
        app.logger.exception('Ошибка при удалении из архива: %s', exc)
        return False


# Получение статистики по каждому исполнителю компании
def get_executor_statistics(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT executor_id, name, phone
                FROM Executor
                WHERE corporation_id = ?
            """, (corporation_id,))
            executors = cursor.fetchall()
            result = []

            for executor in executors:
                executor_id = executor[0]

                cursor.execute('SELECT COUNT(*) FROM Archive WHERE executor_id = ?', (executor_id,))
                completed = cursor.fetchone()[0] or 0

                cursor.execute('SELECT COUNT(*) FROM TaskInProgress WHERE executor_id = ?', (executor_id,))
                in_progress = cursor.fetchone()[0] or 0

                cursor.execute("""
                    SELECT MIN([date]), MAX([date])
                    FROM Archive
                    WHERE executor_id = ? AND [date] IS NOT NULL
                """, (executor_id,))
                dates = cursor.fetchone()

                result.append({
                    'id': executor_id,
                    'name': executor[1],
                    'phone': executor[2],
                    'completed': completed,
                    'in_progress': in_progress,
                    'first_task': dates[0] if dates and dates[0] else 'Нет данных',
                    'last_task': dates[1] if dates and dates[1] else 'Нет данных',
                })

            result.sort(key=lambda item: item['completed'], reverse=True)
            return result
    except Exception as exc:
        app.logger.exception('Ошибка при получении статистики: %s', exc)
        return []


# Получение дневной статистики выполненных заданий
def get_daily_statistics(corporation_id, days=30):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT CAST(a.[date] AS DATE) AS task_date, COUNT(*) AS tasks_count
                FROM Archive a
                WHERE a.corporation_id = ?
                    AND a.[date] >= DATEADD(day, -?, GETDATE())
                GROUP BY CAST(a.[date] AS DATE)
                ORDER BY task_date DESC
            """, (corporation_id, days))
            rows = cursor.fetchall()

        return [
            {
                'date': row[0].strftime('%Y-%m-%d') if row[0] else 'Нет даты',
                'total': row[1] or 0,
            }
            for row in rows
        ]
    except Exception as exc:
        app.logger.exception('Ошибка при получении дневной статистики: %s', exc)
        return []


# Получение статистики текущих заданий
def get_priority_statistics(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT ISNULL(priority, 3) AS priority, COUNT(*) AS count
                FROM Task
                WHERE corporation_id = ?
                GROUP BY priority
            """, (corporation_id,))
            tasks_rows = cursor.fetchall()

            cursor.execute("""
                SELECT ISNULL(priority, 3) AS priority, COUNT(*) AS count
                FROM TaskInProgress
                WHERE corporation_id = ?
                GROUP BY priority
            """, (corporation_id,))
            in_progress_rows = cursor.fetchall()

            cursor.execute("""
                SELECT ISNULL(priority, 3) AS priority, COUNT(*) AS count
                FROM Archive
                WHERE corporation_id = ?
                GROUP BY priority
            """, (corporation_id,))
            archive_rows = cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при получении статистики по приоритетам: %s', exc)
        return []

    tasks_dict = {row[0]: row[1] for row in tasks_rows}
    in_progress_dict = {row[0]: row[1] for row in in_progress_rows}
    archive_dict = {row[0]: row[1] for row in archive_rows}
    priority_names = {1: 'Срочное', 2: 'Среднее', 3: 'Не срочное'}

    return [
        {
            'priority': priority_names[priority],
            'tasks': tasks_dict.get(priority, 0),
            'in_progress': in_progress_dict.get(priority, 0),
            'completed': archive_dict.get(priority, 0),
        }
        for priority in (1, 2, 3)
    ]


# Модуль часто повторяющихся заданий
def get_word_frequency_statistics(corporation_id):
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT notes FROM Task WHERE corporation_id = ?
                UNION ALL
                SELECT notes FROM TaskInProgress WHERE corporation_id = ?
                UNION ALL
                SELECT notes FROM Archive WHERE corporation_id = ?
            """, (corporation_id, corporation_id, corporation_id))
            rows = cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при получении текстов заданий: %s', exc)
        return []

    stop_words = {
        'в', 'на', 'с', 'со', 'из', 'по', 'к', 'у', 'о', 'об', 'от', 'до',
        'за', 'для', 'про', 'через', 'над', 'под', 'перед', 'при', 'между',
        'и', 'а', 'но', 'да', 'или', 'либо', 'то', 'как', 'что', 'чтобы',
        'также', 'тоже', 'это', 'этого', 'этом', 'этот', 'эта', 'эти',
        'весь', 'все', 'всё', 'всю', 'всех', 'всеми', 'помыть', 'помить',
        'вымыть', 'протереть', 'убрать', 'почистить', 'сделать', 'надо',
        'нужно', 'необходимо', 'требуется', 'срочно', 'пожалуйста', 'очень',
        'комната', 'помещение', 'место', 'поверхность', 'объект', 'территория',
        'сегодня', 'завтра', 'вчера', 'утром', 'днем', 'вечером', 'ночью',
        'кв', 'квм', 'метр', 'метров', 'часов', 'часа', 'минут', 'раз', 'раза',
    }

    word_frequency = {}
    for row in rows:
        if not row[0]:
            continue
        text = row[0].lower()
        for char in '.,!?;:()[]{}"\'—–-':
            text = text.replace(char, ' ')
        for word in text.split():
            word = word.strip()
            if len(word) < 3 or word in stop_words or word.isdigit():
                continue
            word_frequency[word] = word_frequency.get(word, 0) + 1

    result = [{'word': word, 'count': count} for word, count in word_frequency.items()]
    result.sort(key=lambda item: item['count'], reverse=True)
    return result[:5]


# Проверка существует ли пользователь с таким email
def check_user_exists(email):
    try:
        with db_cursor() as cursor:
            cursor.execute('SELECT incoming_id FROM Incoming WHERE email = ?', (email,))
            return cursor.fetchone() is not None
    except Exception as exc:
        app.logger.exception('Ошибка при проверке email: %s', exc)
        return False


# Отправка письма для восстановления пароля
def send_reset_email(email, reset_link):
    if not MAIL_USERNAME or not MAIL_PASSWORD:
        app.logger.warning('SMTP не настроен: задайте MAIL_USERNAME и MAIL_PASSWORD в .env')
        return False
    try:
        message = MIMEMultipart('alternative')
        message['Subject'] = 'Восстановление пароля Easy Clean'
        message['From'] = MAIL_USERNAME
        message['To'] = email

        text = f"""
        Здравствуйте!

        Вы запросили восстановление пароля на сайте Easy Clean.

        Для создания нового пароля перейдите по ссылке:
        {reset_link}

        Если вы не запрашивали восстановление пароля, просто проигнорируйте это письмо.

        Ссылка действительна в течение 1 часа.

        С уважением,
        Команда Easy Clean
        """

        html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <div style="background-color: #f8f9fa; padding: 20px; border-radius: 10px;">
                <h2 style="color: #333;">Восстановление пароля Easy Clean</h2>
                <p>Здравствуйте!</p>
                <p>Вы запросили восстановление пароля на сайте <strong>Easy Clean</strong>.</p>
                <p>Для создания нового пароля нажмите на кнопку ниже:</p>
                <div style="text-align: center; margin: 30px 0;">
                    <a href="{reset_link}" style="background-color: #007bff; color: white; padding: 12px 30px; text-decoration: none; border-radius: 5px; font-weight: bold;">Сбросить пароль</a>
                </div>
                <p>Если кнопка не работает, скопируйте ссылку в браузер:</p>
                <p style="word-break: break-all; color: #666;">{reset_link}</p>
                <p>Если вы не запрашивали восстановление пароля, просто проигнорируйте это письмо.</p>
                <p><small>Ссылка действительна в течение 1 часа.</small></p>
                <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                <p style="color: #777; font-size: 12px;">С уважением, Команда Easy Clean</p>
            </div>
        </body>
        </html>
        """

        message.attach(MIMEText(text, 'plain'))
        message.attach(MIMEText(html, 'html'))

        with smtplib.SMTP(MAIL_SERVER, MAIL_PORT, timeout=15) as server:
            server.starttls()
            server.login(MAIL_USERNAME, MAIL_PASSWORD)
            server.sendmail(MAIL_USERNAME, email, message.as_string())

        app.logger.info('Письмо для восстановления пароля отправлено на %s', email)
        return True
    except Exception as exc:
        app.logger.exception('Ошибка при отправке email: %s', exc)
        return False


# Получение аватарки компании
def get_company_avatar(incoming_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT avatar FROM Corporation WHERE incoming_id = ?',
                (incoming_id,),
            )
            result = cursor.fetchone()
            if result and result[0]:
                return result[0]
    except Exception as exc:
        app.logger.warning('Ошибка при получении аватарки компании: %s', exc)
    return 'image/free-icon-profile-3135715.png'


# Получение аватарки исполнителя
def get_executor_avatar(incoming_id):
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT avatar FROM Executor WHERE incoming_id = ?',
                (incoming_id,),
            )
            result = cursor.fetchone()
            if result and result[0]:
                return result[0]
    except Exception as exc:
        app.logger.warning('Ошибка при получении аватарки исполнителя: %s', exc)
    return 'image/free-icon-profile-3135715.png'

# Получение автарки исполнителя для списка исполнителей компании
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/enter', methods=['GET', 'POST'])
def enter():
    msg = ''
    msg_success = request.args.get('msg_success', '')
    login_value = ''

    if request.method == 'POST':
        email = (request.form.get('Login') or '').strip()
        password = request.form.get('Password') or ''
        login_value = email

        if not email or not password:
            msg = 'Введите email и пароль'
        else:
            try:
                with db_cursor() as cursor:
                    cursor.execute(
                        'SELECT incoming_id, email, password, role_id FROM Incoming WHERE email = ?',
                        (email,),
                    )
                    user = cursor.fetchone()

                    if user:
                        ok, needs_rehash = verify_password(user[2], password)
                    else:
                        ok, needs_rehash = False, False

                    if ok:
                        if needs_rehash:
                            cursor.execute(
                                'UPDATE Incoming SET password = ? WHERE incoming_id = ?',
                                (hash_password(password), user[0]),
                            )
                            cursor.connection.commit()

                        session.clear()
                        session['loggedin'] = True
                        session['incoming_id'] = user[0]
                        session['email'] = user[1]
                        session['role_id'] = str(user[3])
                        session.permanent = True

                        if str(user[3]) == ROLE_COMPANY:
                            return redirect(url_for('maincomp'))
                        if str(user[3]) == ROLE_EXECUTOR:
                            return redirect(url_for('mainex'))
                        msg = 'Неизвестная роль пользователя'
                    else:
                        msg = 'Неверный email или пароль'
            except Exception as exc:
                app.logger.exception('Ошибка входа: %s', exc)
                msg = 'Сервис временно недоступен. Попробуйте позже.'
            login_value = '' if msg else login_value

    return render_template('login.html', msg=msg, msg_success=msg_success, login_value=login_value)


@app.route('/reset_password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """Страница для ввода нового пароля по одноразовой ссылке."""
    try:
        email = serializer.loads(token, max_age=3600)
    except Exception:
        return render_template(
            'password_reset_request.html',
            msg='Ссылка для восстановления пароля недействительна или истекла',
        )

    if request.method == 'POST':
        new_password = request.form.get('password') or ''
        confirm_password = request.form.get('confirm_password') or ''

        if not new_password or not confirm_password:
            return render_template('password_reset.html', msg='Заполните все поля', email=email)
        if len(new_password) < 8:
            return render_template('password_reset.html', msg='Пароль должен содержать минимум 8 символов', email=email)
        if new_password != confirm_password:
            return render_template('password_reset.html', msg='Пароли не совпадают', email=email)

        try:
            with db_cursor(commit=True) as cursor:
                cursor.execute(
                    'UPDATE Incoming SET password = ? WHERE email = ?',
                    (hash_password(new_password), email),
                )
            return render_template(
                'login.html',
                msg_success='Пароль успешно изменён. Теперь вы можете войти',
            )
        except Exception as exc:
            app.logger.exception('Ошибка при обновлении пароля: %s', exc)
            return render_template('password_reset.html', msg='Не удалось обновить пароль', email=email)

    return render_template('password_reset.html', email=email)


# Обработка запроса на восстановление пароля
@app.route('/reset_password_request', methods=['POST'])
def reset_password_request():
    email = (request.form.get('email') or '').strip()
    generic_message = 'Если указанный email зарегистрирован, на него отправлены инструкции'

    if not email or not validate_email(email):
        return render_template('password_reset_request.html', msg='Введите корректный email')

    if check_user_exists(email):
        token = serializer.dumps(email)
        reset_link = url_for('reset_password', token=token, _external=True)
        if not send_reset_email(email, reset_link):
            app.logger.warning('Не удалось отправить письмо для %s', email)

    return render_template('password_reset_request.html', msg_success=generic_message)


@app.route('/singin', methods=['GET', 'POST'])
def singin():
    msg = ''
    if request.method == 'POST':
        password = request.form.get('password') or ''
        email = (request.form.get('email') or '').strip()
        reppas = request.form.get('reppas') or ''

        if not email or not password:
            msg = 'Заполните все поля'
        elif not validate_email(email):
            msg = 'Некорректный email'
        elif password != reppas:
            msg = 'Пароли не совпадают'
        elif len(password) < 8:
            msg = 'Пароль должен содержать минимум 8 символов'
        else:
            try:
                with db_cursor() as cursor:
                    cursor.execute('SELECT incoming_id FROM Incoming WHERE email = ?', (email,))
                    account = cursor.fetchone()
                if account:
                    msg = 'Аккаунт с таким email уже существует'
                else:
                    # Пароль в сессии хранится только в виде хеша
                    session['reg_email'] = email
                    session['reg_password_hash'] = hash_password(password)
                    return redirect(url_for('role'))
            except Exception as exc:
                app.logger.exception('Ошибка регистрации: %s', exc)
                msg = 'Сервис временно недоступен. Попробуйте позже.'
    return render_template('register.html', msg=msg)


@app.route('/role', methods=['GET', 'POST'])
def role():
    if 'reg_email' not in session or 'reg_password_hash' not in session:
        return redirect(url_for('singin'))

    msg = ''
    if request.method == 'POST':
        role_id = request.form.get('role')
        if role_id not in (ROLE_COMPANY, ROLE_EXECUTOR):
            msg = 'Выберите роль'
        else:
            email = session['reg_email']
            password_hash = session['reg_password_hash']
            try:
                with db_cursor(commit=True) as cursor:
                    cursor.execute(
                        'INSERT INTO Incoming (email, password, role_id) VALUES (?, ?, ?)',
                        (email, password_hash, int(role_id)),
                    )
                    cursor.execute('SELECT incoming_id FROM Incoming WHERE email = ?', (email,))
                    user_id = cursor.fetchone()[0]

                session.pop('reg_email', None)
                session.pop('reg_password_hash', None)
                session['loggedin'] = True
                session['incoming_id'] = user_id
                session['email'] = email
                session['role_id'] = role_id
                session.permanent = True

                if role_id == ROLE_COMPANY:
                    return redirect(url_for('infcomp'))
                return redirect(url_for('infex'))
            except Exception as exc:
                app.logger.exception('Ошибка создания аккаунта: %s', exc)
                msg = 'Не удалось создать аккаунт. Возможно, email уже занят.'

    return render_template('role.html', msg=msg)


@app.route('/enter_email')
def enter_email():
    return render_template('password_reset_request.html')


@app.route('/enter_new_password')
def enter_new_password():
    return render_template('password_reset.html')


@app.route('/infcomp', methods=['GET', 'POST'])
@role_required(ROLE_COMPANY)
def infcomp():
    msg = ''
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        specific = (request.form.get('specific') or '').strip()
        email = session.get('email', '')
        incoming_id = session['incoming_id']

        if not name or not specific:
            msg = 'Пожалуйста, заполните все поля!'
        else:
            try:
                with db_cursor(commit=True) as cursor:
                    cursor.execute('SELECT corporation_id FROM Corporation WHERE incoming_id = ?', (incoming_id,))
                    existing_record = cursor.fetchone()

                    if existing_record:
                        cursor.execute(
                            'UPDATE Corporation SET name = ?, email = ?, specific = ? WHERE incoming_id = ?',
                            (name, email, specific, incoming_id),
                        )
                    else:
                        cursor.execute(
                            'INSERT INTO Corporation (incoming_id, name, email, specific) VALUES (?, ?, ?, ?)',
                            (incoming_id, name, email, specific),
                        )
                return redirect(url_for('maincomp'))
            except Exception as exc:
                app.logger.exception('Ошибка сохранения компании: %s', exc)
                msg = 'Не удалось сохранить данные'
    return render_template('company_setup.html', msg=msg)


@app.route('/infex', methods=['GET', 'POST'])
@role_required(ROLE_EXECUTOR)
def infex():
    msg = ''
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        phone = (request.form.get('phone') or '').strip()
        email = session.get('email', '')
        incoming_id = session['incoming_id']

        if not name or not phone:
            msg = 'Пожалуйста, заполните все поля!'
        else:
            try:
                with db_cursor(commit=True) as cursor:
                    cursor.execute('SELECT executor_id FROM Executor WHERE incoming_id = ?', (incoming_id,))
                    existing_record = cursor.fetchone()

                    if existing_record:
                        cursor.execute(
                            'UPDATE Executor SET name = ?, phone = ?, email = ? WHERE incoming_id = ?',
                            (name, phone, email, incoming_id),
                        )
                    else:
                        cursor.execute(
                            'INSERT INTO Executor (incoming_id, name, phone, email) VALUES (?, ?, ?, ?)',
                            (incoming_id, name, phone, email),
                        )
                return redirect(url_for('mainex'))
            except Exception as exc:
                app.logger.exception('Ошибка сохранения исполнителя: %s', exc)
                msg = 'Не удалось сохранить данные'
    return render_template('executor_setup.html', msg=msg)


@app.route('/proforg')
@role_required(ROLE_COMPANY)
def proforg():
    incoming_id = session['incoming_id']
    inf = get_comp_info(incoming_id)
    avatar = get_company_avatar(incoming_id)
    edit_mode = request.args.get('edit', False)

    return render_template(
        'company_profile.html',
        inf=inf,
        avatar=avatar,
        edit_mode=edit_mode,
    )


@app.route('/update_company_profile', methods=['POST'])
@role_required(ROLE_COMPANY)
def update_company_profile():
    """Обновить профиль компании."""
    name = (request.form.get('name') or '').strip()
    specific = (request.form.get('specific') or '').strip()

    if not name or not specific:
        flash('Пожалуйста, заполните все поля!', 'error')
        return redirect(url_for('proforg', edit=1))

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'UPDATE Corporation SET name = ?, specific = ? WHERE incoming_id = ?',
                (name, specific, session['incoming_id']),
            )
        flash('Профиль успешно обновлен!', 'success')
    except Exception as exc:
        app.logger.exception('Ошибка при обновлении профиля компании: %s', exc)
        flash('Не удалось обновить профиль', 'error')
        return redirect(url_for('proforg', edit=1))

    return redirect(url_for('proforg'))


@app.route('/logout')
@login_required
def logout():
    """Выход из аккаунта."""
    session.clear()
    return redirect(url_for('index'))


@app.route('/addtasks', methods=['GET', 'POST'])
@role_required(ROLE_COMPANY)
def addtasks():
    if request.method == 'POST':
        notes = (request.form.get('notes') or '').strip()
        date = request.form.get('date') or ''
        priority = request.form.get('priority', 3)

        if not notes or not date:
            return 'Пожалуйста, заполните все поля', 400

        try:
            corporation_id = get_company_id_for_user(session['incoming_id'])
        except Exception as exc:
            app.logger.exception('Ошибка при получении компании: %s', exc)
            return 'Ошибка подключения к базе данных', 500

        if not corporation_id:
            return 'Ошибка: компания не найдена', 400

        if add_task_to_db(notes, date, corporation_id, priority):
            return redirect(url_for('maincomp'))
        return 'Ошибка при добавлении задачи в базу', 500

    return render_template('add_task.html')


@app.route('/delete_task/<int:task_id>', methods=['DELETE'])
@role_required(ROLE_COMPANY)
def delete_task(task_id):
    """Удалить задание текущей компании."""
    try:
        corporation_id = get_company_id_for_user(session['incoming_id'])
        if not corporation_id:
            return {'success': False, 'error': 'Компания не найдена'}, 404
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'DELETE FROM Task WHERE task_id = ? AND corporation_id = ?',
                (task_id, corporation_id),
            )
            if cursor.rowcount == 0:
                return {'success': False, 'error': 'Задание не найдено'}, 404
        return {'success': True}
    except Exception as exc:
        app.logger.exception('Ошибка при удалении задания: %s', exc)
        return {'success': False, 'error': 'Внутренняя ошибка сервера'}, 500


@app.route('/maincomp')
@role_required(ROLE_COMPANY)
def maincomp():
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT corporation_id, avatar FROM Corporation WHERE incoming_id = ?',
                (session['incoming_id'],),
            )
            company = cursor.fetchone()
    except Exception as exc:
        app.logger.exception('Ошибка при загрузке компании: %s', exc)
        return 'Сервис временно недоступен', 500

    if not company:
        # Пользователь ещё не заполнил профиль компании
        return redirect(url_for('infcomp'))

    corporation_id = company[0]
    session['company_avatar'] = company[1] or 'image/free-icon-profile-3135715.png'

    return render_template(
        'company_dashboard.html',
        tasks=get_tasks_for_company(corporation_id),
        in_progress_tasks=get_company_in_progress_tasks(corporation_id),
    )


@app.route('/search_executors', methods=['POST'])
@role_required(ROLE_COMPANY)
def search_executors_route():
    """AJAX-поиск свободных исполнителей по номеру телефона."""
    payload = request.get_json(silent=True) or {}
    executors = search_executors(payload.get('phone', ''))

    return jsonify([
        {
            'executor_id': executor[0],
            'name': executor[1],
            'phone': executor[2],
            'avatar': executor[3] or 'image/free-icon-profile-3135715.png',
        }
        for executor in executors
    ])


@app.route('/add_executor', methods=['POST'])
@role_required(ROLE_COMPANY)
def add_executor():
    """Добавить свободного исполнителя в компанию."""
    payload = request.get_json(silent=True) or {}
    executor_id = payload.get('executor_id')

    if not isinstance(executor_id, int):
        return jsonify({'success': False, 'error': 'Некорректный исполнитель'}), 400

    if add_executor_to_company(executor_id, session['incoming_id']):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Исполнитель недоступен или уже в компании'}), 400


@app.route('/get_company_executors')
@role_required(ROLE_COMPANY)
def get_company_executors_route():
    """Список исполнителей текущей компании для AJAX-таблицы."""
    try:
        corporation_id = get_company_id_for_user(session['incoming_id'])
        if not corporation_id:
            return jsonify([])
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT executor_id, name, phone, avatar
                FROM Executor
                WHERE corporation_id = ?
            """, (corporation_id,))
            executors = cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при получении исполнителей компании: %s', exc)
        return jsonify([])

    return jsonify([
        {
            'executor_id': executor[0],
            'name': executor[1],
            'phone': executor[2],
            'avatar': executor[3] or 'image/free-icon-profile-3135715.png',
        }
        for executor in executors
    ])


@app.route('/mainex')
@role_required(ROLE_EXECUTOR)
def mainex():
    try:
        with db_cursor() as cursor:
            cursor.execute(
                'SELECT executor_id, corporation_id, avatar, name FROM Executor WHERE incoming_id = ?',
                (session['incoming_id'],),
            )
            executor_info = cursor.fetchone()
    except Exception as exc:
        app.logger.exception('Ошибка при загрузке исполнителя: %s', exc)
        return 'Сервис временно недоступен', 500

    if not executor_info:
        # Исполнитель ещё не заполнил профиль
        return redirect(url_for('infex'))

    executor_id, corporation_id, avatar, executor_name = executor_info
    session['executor_avatar'] = avatar or 'image/free-icon-profile-3135715.png'

    return render_template(
        'executor_dashboard.html',
        tasks=get_tasks_for_executor(corporation_id) if corporation_id else [],
        in_progress_tasks=get_in_progress_tasks(executor_id),
        has_company=bool(corporation_id),
        executor_id=executor_id,
        corporation_id=corporation_id,
        executor_name=executor_name,
        firebase_config=FIREBASE_CONFIG,
        chat_enabled=bool(FIREBASE_CONFIG['apiKey'] and FIREBASE_CONFIG['databaseURL']),
    )


@app.route('/move_to_progress/<int:task_id>', methods=['POST'])
@role_required(ROLE_EXECUTOR)
def move_to_progress(task_id):
    """Переместить задание в процесс выполнения."""
    try:
        executor = get_executor_for_user(session['incoming_id'])
    except Exception as exc:
        app.logger.exception('Ошибка при получении исполнителя: %s', exc)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500

    if not executor or not executor[1]:
        return jsonify({'success': False, 'error': 'Исполнитель не привязан к компании'}), 400

    if move_task_to_in_progress(task_id, executor[0]):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Задание не найдено или недоступно'}), 404


@app.route('/complete_task/<int:progress_id>', methods=['POST'])
@role_required(ROLE_EXECUTOR)
def complete_task(progress_id):
    """Исполнитель отмечает задание как выполненное."""
    try:
        executor = get_executor_for_user(session['incoming_id'])
        if not executor:
            return jsonify({'success': False, 'error': 'Исполнитель не найден'}), 404
        if not progress_belongs_to_executor(progress_id, executor[0]):
            return jsonify({'success': False, 'error': 'Задание не найдено'}), 404
    except Exception as exc:
        app.logger.exception('Ошибка при проверке задания: %s', exc)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500

    if mark_task_as_completed(progress_id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Не удалось завершить задание'}), 500


@app.route('/remove_executor', methods=['POST'])
@role_required(ROLE_COMPANY)
def remove_executor():
    """Удалить исполнителя из компании."""
    payload = request.get_json(silent=True) or {}
    executor_id = payload.get('executor_id')
    if not isinstance(executor_id, int):
        return jsonify({'success': False, 'error': 'Некорректный исполнитель'}), 400

    try:
        corporation_id = get_company_id_for_user(session['incoming_id'])
    except Exception as exc:
        app.logger.exception('Ошибка при получении компании: %s', exc)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500

    if not corporation_id:
        return jsonify({'success': False, 'error': 'Компания не найдена'}), 404

    if remove_executor_from_company(executor_id, corporation_id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Исполнитель не найден в компании'}), 404


@app.route('/leave_company', methods=['POST'])
@role_required(ROLE_EXECUTOR)
def leave_company():
    """Исполнитель покидает компанию."""
    try:
        executor = get_executor_for_user(session['incoming_id'])
        if not executor:
            return jsonify({'success': False, 'error': 'Исполнитель не найден'}), 404
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'UPDATE Executor SET corporation_id = NULL WHERE executor_id = ?',
                (executor[0],),
            )
        return jsonify({'success': True})
    except Exception as exc:
        app.logger.exception('Ошибка при выходе из компании: %s', exc)
        return jsonify({'success': False, 'error': 'Внутренняя ошибка сервера'}), 500


@app.route('/profile1')
@role_required(ROLE_EXECUTOR)
def profile1():
    executor = get_executor_for_user(session['incoming_id'])
    if not executor:
        return redirect(url_for('infex'))

    executor_id, corporation_id = executor
    avatar = get_executor_avatar(session['incoming_id'])
    session['executor_avatar'] = avatar

    company_name = None
    company_avatar = None
    if corporation_id:
        company_name = get_company_name(corporation_id)
        try:
            with db_cursor() as cursor:
                cursor.execute(
                    'SELECT avatar FROM Corporation WHERE corporation_id = ?',
                    (corporation_id,),
                )
                row = cursor.fetchone()
                company_avatar = row[0] if row and row[0] else None
        except Exception as exc:
            app.logger.exception('Ошибка при загрузке компании исполнителя: %s', exc)

    return render_template(
        'executor_profile.html',
        inf=get_executor_info(session['incoming_id']),
        avatar=avatar,
        company_name=company_name,
        company_avatar=company_avatar,
        has_company=bool(corporation_id),
        edit_mode=request.args.get('edit', False),
    )


@app.route('/upload_company_avatar', methods=['POST'])
@role_required(ROLE_COMPANY)
def upload_company_avatar():
    """Загрузка аватарки компании."""
    file = request.files.get('avatar')
    if not file or not file.filename:
        flash('Файл не выбран', 'error')
        return redirect(url_for('proforg', edit=1))

    db_path = save_avatar(file, f'company_{session["incoming_id"]}')
    if not db_path:
        flash('Недопустимый формат файла. Разрешены: png, jpg, jpeg, gif, webp', 'error')
        return redirect(url_for('proforg', edit=1))

    incoming_id = session['incoming_id']
    old_avatar = get_company_avatar(incoming_id)
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'UPDATE Corporation SET avatar = ? WHERE incoming_id = ?',
                (db_path, incoming_id),
            )
        delete_uploaded_file(old_avatar)
        session['company_avatar'] = db_path
        flash('Аватарка успешно обновлена!', 'success')
        return redirect(url_for('proforg'))
    except Exception as exc:
        delete_uploaded_file(db_path)
        app.logger.exception('Ошибка при сохранении аватарки компании: %s', exc)
        flash('Не удалось сохранить аватарку', 'error')
        return redirect(url_for('proforg', edit=1))


@app.route('/upload_executor_avatar', methods=['POST'])
@role_required(ROLE_EXECUTOR)
def upload_executor_avatar():
    """Загрузка аватарки исполнителя."""
    file = request.files.get('avatar')
    if not file or not file.filename:
        flash('Файл не выбран', 'error')
        return redirect(url_for('profile1', edit=1))

    db_path = save_avatar(file, f'executor_{session["incoming_id"]}')
    if not db_path:
        flash('Недопустимый формат файла. Разрешены: png, jpg, jpeg, gif, webp', 'error')
        return redirect(url_for('profile1', edit=1))

    incoming_id = session['incoming_id']
    old_avatar = get_executor_avatar(incoming_id)
    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'UPDATE Executor SET avatar = ? WHERE incoming_id = ?',
                (db_path, incoming_id),
            )
        delete_uploaded_file(old_avatar)
        session['executor_avatar'] = db_path
        flash('Аватарка успешно обновлена!', 'success')
        return redirect(url_for('profile1'))
    except Exception as exc:
        delete_uploaded_file(db_path)
        app.logger.exception('Ошибка при сохранении аватарки исполнителя: %s', exc)
        flash('Не удалось сохранить аватарку', 'error')
        return redirect(url_for('profile1', edit=1))


@app.route('/update_executor_profile', methods=['POST'])
@role_required(ROLE_EXECUTOR)
def update_executor_profile():
    """Обновить профиль исполнителя."""
    name = (request.form.get('name') or '').strip()
    phone = (request.form.get('phone') or '').strip()

    if not name or not phone:
        flash('Пожалуйста, заполните все поля!', 'error')
        return redirect(url_for('profile1', edit=1))

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                'UPDATE Executor SET name = ?, phone = ? WHERE incoming_id = ?',
                (name, phone, session['incoming_id']),
            )
        flash('Профиль успешно обновлен!', 'success')
        return redirect(url_for('profile1'))
    except Exception as exc:
        app.logger.exception('Ошибка при обновлении профиля: %s', exc)
        flash('Не удалось обновить профиль', 'error')
        return redirect(url_for('profile1', edit=1))


@app.route('/arhive')
@role_required(ROLE_COMPANY)
def arhive():
    corporation_id = get_company_id_for_user(session['incoming_id'])
    if not corporation_id:
        return redirect(url_for('infcomp'))
    return render_template('company_archive.html', archived_tasks=get_archived_tasks(corporation_id))


@app.route('/complete_task_from_company/<int:progress_id>', methods=['POST'])
@role_required(ROLE_COMPANY)
def complete_task_from_company(progress_id):
    """Компания отмечает задание как выполненное (переносит в архив)."""
    corporation_id = get_company_id_for_user(session['incoming_id'])
    if not corporation_id:
        return jsonify({'success': False, 'error': 'Компания не найдена'}), 404

    if not progress_belongs_to_company(progress_id, corporation_id):
        return jsonify({'success': False, 'error': 'Задание не найдено'}), 404

    if move_task_to_archive(progress_id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Не удалось завершить задание'}), 500


@app.route('/delete_from_archive/<int:archive_id>', methods=['DELETE'])
@role_required(ROLE_COMPANY)
def delete_from_archive_route(archive_id):
    """Удалить задание из архива компании."""
    corporation_id = get_company_id_for_user(session['incoming_id'])
    if not corporation_id:
        return {'success': False, 'error': 'Компания не найдена'}, 404

    if delete_from_archive(archive_id, corporation_id):
        return {'success': True}
    return {'success': False, 'error': 'Задание не найдено'}, 404


def get_archived_tasks_for_executor(executor_id):
    """Получить архивные задания конкретного исполнителя."""
    try:
        with db_cursor() as cursor:
            cursor.execute("""
                SELECT archive_id, notes, date, executor_id
                FROM Archive
                WHERE executor_id = ?
                ORDER BY archive_id DESC
            """, (executor_id,))
            return cursor.fetchall()
    except Exception as exc:
        app.logger.exception('Ошибка при чтении архива исполнителя: %s', exc)
        return []


@app.route('/arhiveisp')
@role_required(ROLE_EXECUTOR)
def arhiveisp():
    executor = get_executor_for_user(session['incoming_id'])
    if not executor:
        return redirect(url_for('infex'))
    return render_template(
        'executor_archive.html',
        archived_tasks=get_archived_tasks_for_executor(executor[0]),
    )


@app.route('/effect_analiz')
@role_required(ROLE_COMPANY)
def effect_analiz():
    with db_cursor() as cursor:
        cursor.execute(
            'SELECT corporation_id, name FROM Corporation WHERE incoming_id = ?',
            (session['incoming_id'],),
        )
        company = cursor.fetchone()

    if not company:
        return redirect(url_for('infcomp'))

    corporation_id = company[0]
    executor_stats = get_executor_statistics(corporation_id)
    daily_stats = get_daily_statistics(corporation_id)
    priority_stats = get_priority_statistics(corporation_id)
    word_frequency = get_word_frequency_statistics(corporation_id)

    total_completed = sum(e['completed'] for e in executor_stats)
    total_in_progress = sum(e['in_progress'] for e in executor_stats)
    total_executors = len(executor_stats)
    avg_per_executor = round(total_completed / total_executors, 1) if total_executors else 0

    return render_template(
        'analytics.html',
        executor_stats=executor_stats,
        daily_stats=daily_stats,
        priority_stats=priority_stats,
        word_frequency=word_frequency,
        total_completed=total_completed,
        total_in_progress=total_in_progress,
        total_executors=total_executors,
        avg_per_executor=avg_per_executor,
        company_name=company[1],
    )


@app.route('/chat')
@role_required(ROLE_COMPANY)
def chat():
    """Чат компании с конкретным исполнителем (Firebase Realtime Database)."""
    corporation_id = get_company_id_for_user(session['incoming_id'])
    if not corporation_id:
        return redirect(url_for('infcomp'))

    executor_id = request.args.get('executor_id', type=int)
    executor = None
    if executor_id:
        try:
            with db_cursor() as cursor:
                cursor.execute("""
                    SELECT name FROM Executor
                    WHERE executor_id = ? AND corporation_id = ?
                """, (executor_id, corporation_id))
                executor = cursor.fetchone()
        except Exception as exc:
            app.logger.exception('Ошибка при загрузке чата: %s', exc)

    if not executor:
        flash('Исполнитель не найден в вашей компании', 'error')
        return redirect(url_for('maincomp'))

    chat_enabled = bool(FIREBASE_CONFIG['apiKey'] and FIREBASE_CONFIG['databaseURL'])
    return render_template(
        'chat.html',
        corporation_id=corporation_id,
        executor_id=executor_id,
        executor_name=executor[0],
        company_name=get_company_name(corporation_id) or 'Компания',
        firebase_config=FIREBASE_CONFIG,
        chat_enabled=chat_enabled,
    )


@app.errorhandler(400)
def bad_request_error(error):
    return render_template('error.html', code=400, message='Некорректный запрос'), 400


@app.errorhandler(401)
def unauthorized_error(error):
    return redirect(url_for('enter'))


@app.errorhandler(403)
def forbidden_error(error):
    return render_template('error.html', code=403, message='Недостаточно прав для этого действия'), 403


@app.errorhandler(404)
def not_found_error(error):
    return render_template('error.html', code=404, message='Страница не найдена'), 404


@app.errorhandler(413)
def too_large_error(error):
    flash('Файл слишком большой. Максимальный размер — 5 МБ', 'error')
    return redirect(request.referrer or url_for('index'))


@app.errorhandler(500)
def internal_error(error):
    return render_template('error.html', code=500, message='Внутренняя ошибка сервера'), 500


@app.after_request
def add_header(response):
    # Запрещаем кэширование динамических страниц
    if request.endpoint != 'static':
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '-1'

    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'same-origin')

    csrf_token = session.get('_csrf_token')
    if csrf_token:
        response.set_cookie(
            'csrf_token',
            csrf_token,
            samesite='Lax',
            secure=app.config['SESSION_COOKIE_SECURE'],
            httponly=False,
        )
    return response


if __name__ == '__main__':
    app.run(
        debug=env_bool('FLASK_DEBUG', False),
        host=os.getenv('HOST', '127.0.0.1'),
        port=int(os.getenv('PORT', '5000')),
    )
