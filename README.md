# Easy Clean

Веб-сервис для управления заданиями клининговой компании: заказчик ставит задачи, исполнители берут их в работу и закрывают, а компания видит архив, аналитику и общается с сотрудниками в чате.

Учебный full-stack проект (дипломная работа), доведённый до состояния портфолио: воспроизводимый запуск, схема БД, тесты, CI и документация с диаграммами.

## Возможности

- Регистрация и вход с разделением ролей **компания / исполнитель**.
- Восстановление пароля по подписанной одноразовой ссылке (действует 1 час).
- Профили компании и исполнителя, загрузка и замена аватарок.
- Поиск свободных исполнителей по номеру телефона, привязка и отвязка от компании.
- Полный жизненный цикл задания: **новое → в работе → архив**, приоритеты (срочное / среднее / не срочное).
- Архив выполненных заданий отдельно для компании и исполнителя.
- Аналитика: рейтинг исполнителей, статистика по приоритетам и дням, частотный анализ текста заданий, графики Chart.js и экспорт отчёта в PDF.
- Чат компании с исполнителем через Firebase Realtime Database.
- Адаптивная вёрстка под мобильные устройства.

## Стек

| Слой | Технологии |
|---|---|
| Backend | Python 3.12, Flask, Jinja2 |
| База данных | Microsoft SQL Server, pyodbc, параметризованные SQL-запросы |
| Frontend | HTML5, CSS3, JavaScript, jQuery, Chart.js |
| Интеграции | Firebase Realtime Database, SMTP, jsPDF + html2canvas |
| Качество | pytest, GitHub Actions |

## Архитектура

Исходные диаграммы в Visio лежат в [`docs/diagrams/`](docs/diagrams): ER, DFD, IDEF0 (контекстная и два уровня декомпозиции), диаграмма классов, диаграмма вариантов использования, диаграмма Ганта, функциональная схема.

## Быстрый старт

### 1. Зависимости

Нужны Python 3.12+ и Microsoft ODBC Driver 17 for SQL Server
([скачать для Windows](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server)).

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. База данных

**Вариант A — Docker (рекомендуется для проверки):**

```bash
docker compose up -d
```

Дождитесь статуса `healthy`, затем примените схему и демо-данные:

```bash
docker cp database/schema.sql easyclean-sql:/tmp/schema.sql
docker cp database/seed_demo.sql easyclean-sql:/tmp/seed_demo.sql

docker exec -it easyclean-sql /opt/mssql-tools18/bin/sqlcmd \
  -S localhost -U sa -P "EasyClean!2026" -C -i /tmp/schema.sql

docker exec -it easyclean-sql /opt/mssql-tools18/bin/sqlcmd \
  -S localhost -U sa -P "EasyClean!2026" -C -i /tmp/seed_demo.sql
```

**Вариант B — локальный SQL Server / Express:**

Откройте `database/schema.sql`, затем `database/seed_demo.sql` в SQL Server Management Studio или Azure Data Studio и выполните их.

### 3. Настройки

```bash
copy .env.example .env      # Windows
cp .env.example .env        # Linux / macOS
```

Заполните `SECRET_KEY` и параметры БД. Для Docker-варианта раскомментируйте блок с `DB_USER=sa` и `DB_TRUSTED_CONNECTION=0`.

Почта и Firebase необязательны: без них приложение работает, восстановление пароля и чат будут отключены.

### 4. Запуск

```bash
python app.py
```

Приложение откроется на <http://127.0.0.1:5000>.

### Демо-аккаунты

| Роль | Email | Пароль |
|---|---|---|
| Компания | `company@easyclean.demo` | `Demo12345` |
| Исполнитель | `ivan@easyclean.demo` | `Demo12345` |
| Исполнитель | `maria@easyclean.demo` | `Demo12345` |
| Свободный исполнитель | `alexey@easyclean.demo` | `Demo12345` |

## Тесты

```bash
pip install -r requirements-dev.txt
pytest
```

41 тест: валидация email и файлов, проверка изображений, хеширование и проверка паролей, CSRF, разграничение ролей, обработка ошибок, бизнес-логика работы с БД на тестовых двойниках. Тесты не требуют запущенного SQL Server.

CI настроен в [.github/workflows/tests.yml](.github/workflows/tests.yml) и запускается на каждый push и pull request.

## Структура проекта

```
.
├── app.py                     # Flask-приложение: маршруты и бизнес-логика
├── database/
│   ├── schema.sql             # схема БД SQL Server
│   └── seed_demo.sql          # демонстрационные данные
├── docs/
│   |
│   └── diagrams/              # исходные диаграммы Visio (.vsdx)
├── static/
│   ├── css/                   # стили
│   ├── js/app.js              # CSRF и общие клиентские утилиты
│   ├── image/                 # логотипы и иконки
│   └── uploads/               # пользовательские аватарки (не коммитятся)
├── templates/                 # Jinja2-шаблоны
├── tests/                     # pytest
├── .env.example
├── docker-compose.yml
├── requirements.txt
└── pytest.ini
```

## Безопасность

Что уже реализовано:

- пароли хранятся только в виде хешей (`werkzeug.security`, scrypt); старые пароли в открытом виде автоматически перехешируются при входе;
- проверка ролей и владельца объекта на изменяющих маршрутах (нельзя удалить чужое задание или снять чужого исполнителя);
- CSRF-защита для всех POST/PUT/DELETE-запросов (double-submit cookie + заголовок `X-CSRF-Token`);
- секреты и доступы вынесены в переменные окружения, `.env` не попадает в репозиторий;
- загрузка аватарок проверяется как изображение (Pillow), имя файла генерируется случайно, старый файл удаляется;
- параметризованные SQL-запросы, защита от подстановки HTML в именах и сообщениях чата;
- безопасные настройки сессии (`HttpOnly`, `SameSite`, срок жизни), security-заголовки;
- обработчики ошибок 400/401/403/404/413/500 без вывода внутренних деталей пользователю.

## Ограничения и планы развития

- Приложение рассчитано на SQL Server; для локальной проверки удобнее Docker-вариант.
- Чат использует Firebase Realtime Database без Firebase Authentication: для production нужны правила безопасности и вход через Firebase Auth.
- Нет rate limiting на вход и восстановление пароля — стоит добавить Flask-Limiter.
- Монолитный `app.py` можно разделить на blueprints и вынести слой доступа к данным.
- Возможные улучшения: SQLAlchemy + миграции Alembic, Docker-образ приложения, загрузка файлов в S3, уведомления о сроках задач, 2FA.

## Лицензия

[MIT](LICENSE).
