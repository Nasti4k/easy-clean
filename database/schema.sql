-- Easy Clean — схема базы данных для Microsoft SQL Server
-- Запуск: sqlcmd -S localhost -U sa -P "<пароль>" -C -i database/schema.sql

IF DB_ID(N'EasyClean') IS NULL
    CREATE DATABASE EasyClean;
GO

USE EasyClean;
GO

-- Порядок удаления учитывает внешние ключи
IF OBJECT_ID(N'dbo.Archive', N'U') IS NOT NULL DROP TABLE dbo.Archive;
IF OBJECT_ID(N'dbo.TaskInProgress', N'U') IS NOT NULL DROP TABLE dbo.TaskInProgress;
IF OBJECT_ID(N'dbo.Task', N'U') IS NOT NULL DROP TABLE dbo.Task;
IF OBJECT_ID(N'dbo.Executor', N'U') IS NOT NULL DROP TABLE dbo.Executor;
IF OBJECT_ID(N'dbo.Corporation', N'U') IS NOT NULL DROP TABLE dbo.Corporation;
IF OBJECT_ID(N'dbo.Incoming', N'U') IS NOT NULL DROP TABLE dbo.Incoming;
GO

CREATE TABLE dbo.Incoming (
    incoming_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Incoming PRIMARY KEY,
    email NVARCHAR(255) NOT NULL,
    password NVARCHAR(255) NOT NULL,
    role_id INT NOT NULL,
    CONSTRAINT UQ_Incoming_Email UNIQUE (email),
    CONSTRAINT CK_Incoming_Role CHECK (role_id IN (1, 2))
);
GO

CREATE TABLE dbo.Corporation (
    corporation_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Corporation PRIMARY KEY,
    incoming_id INT NOT NULL,
    name NVARCHAR(200) NOT NULL,
    email NVARCHAR(255) NULL,
    specific NVARCHAR(MAX) NULL,
    avatar NVARCHAR(500) NULL,
    CONSTRAINT UQ_Corporation_Incoming UNIQUE (incoming_id),
    CONSTRAINT FK_Corporation_Incoming FOREIGN KEY (incoming_id)
        REFERENCES dbo.Incoming (incoming_id)
);
GO

CREATE TABLE dbo.Executor (
    executor_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Executor PRIMARY KEY,
    incoming_id INT NOT NULL,
    name NVARCHAR(200) NOT NULL,
    phone NVARCHAR(30) NULL,
    email NVARCHAR(255) NULL,
    corporation_id INT NULL,
    avatar NVARCHAR(500) NULL,
    CONSTRAINT UQ_Executor_Incoming UNIQUE (incoming_id),
    CONSTRAINT FK_Executor_Incoming FOREIGN KEY (incoming_id)
        REFERENCES dbo.Incoming (incoming_id),
    CONSTRAINT FK_Executor_Corporation FOREIGN KEY (corporation_id)
        REFERENCES dbo.Corporation (corporation_id)
);
GO

CREATE TABLE dbo.Task (
    task_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Task PRIMARY KEY,
    notes NVARCHAR(MAX) NOT NULL,
    [date] DATE NOT NULL,
    corporation_id INT NOT NULL,
    priority INT NULL,
    CONSTRAINT FK_Task_Corporation FOREIGN KEY (corporation_id)
        REFERENCES dbo.Corporation (corporation_id),
    CONSTRAINT CK_Task_Priority CHECK (priority IS NULL OR priority IN (1, 2, 3))
);
GO

CREATE TABLE dbo.TaskInProgress (
    progress_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_TaskInProgress PRIMARY KEY,
    notes NVARCHAR(MAX) NOT NULL,
    [date] DATE NOT NULL,
    corporation_id INT NOT NULL,
    executor_id INT NOT NULL,
    priority INT NULL,
    added_date DATETIME NOT NULL CONSTRAINT DF_TaskInProgress_AddedDate DEFAULT GETDATE(),
    CONSTRAINT FK_TaskInProgress_Corporation FOREIGN KEY (corporation_id)
        REFERENCES dbo.Corporation (corporation_id),
    CONSTRAINT FK_TaskInProgress_Executor FOREIGN KEY (executor_id)
        REFERENCES dbo.Executor (executor_id),
    CONSTRAINT CK_TaskInProgress_Priority CHECK (priority IS NULL OR priority IN (1, 2, 3))
);
GO

CREATE TABLE dbo.Archive (
    archive_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Archive PRIMARY KEY,
    corporation_id INT NOT NULL,
    executor_id INT NOT NULL,
    notes NVARCHAR(MAX) NOT NULL,
    [date] DATE NOT NULL,
    priority INT NULL,
    CONSTRAINT FK_Archive_Corporation FOREIGN KEY (corporation_id)
        REFERENCES dbo.Corporation (corporation_id),
    CONSTRAINT FK_Archive_Executor FOREIGN KEY (executor_id)
        REFERENCES dbo.Executor (executor_id)
);
GO

CREATE INDEX IX_Task_Corporation ON dbo.Task (corporation_id, priority);
CREATE INDEX IX_TaskInProgress_Corporation ON dbo.TaskInProgress (corporation_id, priority);
CREATE INDEX IX_TaskInProgress_Executor ON dbo.TaskInProgress (executor_id);
CREATE INDEX IX_Archive_Corporation ON dbo.Archive (corporation_id);
CREATE INDEX IX_Archive_Executor ON dbo.Archive (executor_id);
GO

PRINT N'Схема EasyClean создана.';
GO
