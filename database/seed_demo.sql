-- Демонстрационные данные Easy Clean.
-- Пароль всех демо-аккаунтов: Demo12345
-- Запуск: sqlcmd -S localhost -U sa -P "<пароль>" -C -i database/seed_demo.sql

USE EasyClean;
GO

DECLARE @password NVARCHAR(255) = N'scrypt:32768:8:1$RBO9hjza4PICuYfS$8f57f8992b760973fa333582004d060cf4819b6115ecd39b73f8c5d7fff951a5a59fe0fe6e2aacf2ad07a20efd207701f57412b9ccd85bb10b80513f7c2a014d';

-- Аккаунты
IF NOT EXISTS (SELECT 1 FROM dbo.Incoming WHERE email = N'company@easyclean.demo')
    INSERT INTO dbo.Incoming (email, password, role_id)
    VALUES (N'company@easyclean.demo', @password, 1);

IF NOT EXISTS (SELECT 1 FROM dbo.Incoming WHERE email = N'ivan@easyclean.demo')
    INSERT INTO dbo.Incoming (email, password, role_id)
    VALUES (N'ivan@easyclean.demo', @password, 2);

IF NOT EXISTS (SELECT 1 FROM dbo.Incoming WHERE email = N'maria@easyclean.demo')
    INSERT INTO dbo.Incoming (email, password, role_id)
    VALUES (N'maria@easyclean.demo', @password, 2);

IF NOT EXISTS (SELECT 1 FROM dbo.Incoming WHERE email = N'alexey@easyclean.demo')
    INSERT INTO dbo.Incoming (email, password, role_id)
    VALUES (N'alexey@easyclean.demo', @password, 2);

DECLARE @company_incoming INT = (SELECT incoming_id FROM dbo.Incoming WHERE email = N'company@easyclean.demo');
DECLARE @ivan_incoming INT = (SELECT incoming_id FROM dbo.Incoming WHERE email = N'ivan@easyclean.demo');
DECLARE @maria_incoming INT = (SELECT incoming_id FROM dbo.Incoming WHERE email = N'maria@easyclean.demo');
DECLARE @alexey_incoming INT = (SELECT incoming_id FROM dbo.Incoming WHERE email = N'alexey@easyclean.demo');

-- Компания
IF NOT EXISTS (SELECT 1 FROM dbo.Corporation WHERE incoming_id = @company_incoming)
    INSERT INTO dbo.Corporation (incoming_id, name, email, specific)
    VALUES (@company_incoming, N'Clean Office', N'company@easyclean.demo', N'Уборка офисов и коммерческих помещений');

DECLARE @corporation_id INT = (SELECT corporation_id FROM dbo.Corporation WHERE incoming_id = @company_incoming);

-- Исполнители: двое в компании, один свободный (для демонстрации поиска)
IF NOT EXISTS (SELECT 1 FROM dbo.Executor WHERE incoming_id = @ivan_incoming)
    INSERT INTO dbo.Executor (incoming_id, name, phone, email, corporation_id)
    VALUES (@ivan_incoming, N'Иван Петров', N'+7 (944) 111-22-33', N'ivan@easyclean.demo', @corporation_id);

IF NOT EXISTS (SELECT 1 FROM dbo.Executor WHERE incoming_id = @maria_incoming)
    INSERT INTO dbo.Executor (incoming_id, name, phone, email, corporation_id)
    VALUES (@maria_incoming, N'Мария Соколова', N'+7 (944) 222-33-44', N'maria@easyclean.demo', @corporation_id);

IF NOT EXISTS (SELECT 1 FROM dbo.Executor WHERE incoming_id = @alexey_incoming)
    INSERT INTO dbo.Executor (incoming_id, name, phone, email, corporation_id)
    VALUES (@alexey_incoming, N'Алексей Смирнов', N'+7 (944) 333-44-55', N'alexey@easyclean.demo', NULL);

DECLARE @ivan_id INT = (SELECT executor_id FROM dbo.Executor WHERE incoming_id = @ivan_incoming);
DECLARE @maria_id INT = (SELECT executor_id FROM dbo.Executor WHERE incoming_id = @maria_incoming);

-- Задания в ожидании
IF NOT EXISTS (SELECT 1 FROM dbo.Task WHERE corporation_id = @corporation_id)
BEGIN
    INSERT INTO dbo.Task (notes, [date], corporation_id, priority) VALUES
        (N'Помыть окна в переговорной комнате', DATEADD(day, 2, CAST(GETDATE() AS DATE)), @corporation_id, 1),
        (N'Влажная уборка открытого офиса на 3 этаже', DATEADD(day, 1, CAST(GETDATE() AS DATE)), @corporation_id, 2),
        (N'Протереть пыль на рабочих местах', DATEADD(day, 4, CAST(GETDATE() AS DATE)), @corporation_id, 3);
END

-- Задания в работе
IF NOT EXISTS (SELECT 1 FROM dbo.TaskInProgress WHERE corporation_id = @corporation_id)
BEGIN
    INSERT INTO dbo.TaskInProgress (notes, [date], corporation_id, executor_id, priority, added_date) VALUES
        (N'Уборка кухни и зоны отдыха', DATEADD(day, 0, CAST(GETDATE() AS DATE)), @corporation_id, @ivan_id, 2, DATEADD(hour, -3, GETDATE())),
        (N'Вынести мусор и заменить пакеты', DATEADD(day, 0, CAST(GETDATE() AS DATE)), @corporation_id, @maria_id, 3, DATEADD(hour, -1, GETDATE()));
END

-- Выполненные задания (архив)
IF NOT EXISTS (SELECT 1 FROM dbo.Archive WHERE corporation_id = @corporation_id)
BEGIN
    INSERT INTO dbo.Archive (corporation_id, executor_id, notes, [date], priority) VALUES
        (@corporation_id, @ivan_id, N'Помыть полы в коридоре', DATEADD(day, -1, CAST(GETDATE() AS DATE)), 2),
        (@corporation_id, @ivan_id, N'Уборка входной группы', DATEADD(day, -3, CAST(GETDATE() AS DATE)), 1),
        (@corporation_id, @maria_id, N'Протереть подоконники', DATEADD(day, -2, CAST(GETDATE() AS DATE)), 3),
        (@corporation_id, @maria_id, N'Уборка санузлов', DATEADD(day, -4, CAST(GETDATE() AS DATE)), 1);
END

PRINT N'Демо-данные добавлены. Вход: company@easyclean.demo / Demo12345';
GO
