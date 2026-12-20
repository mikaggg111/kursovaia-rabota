-- Схема базы данных «Управление заявками технической поддержки»
-- SQLite 3.37+ (таблицы STRICT). Внешние ключи включаются при каждом соединении (PRAGMA foreign_keys = ON).
-- Формат даты и времени: ГГГГ-ММ-ДД ЧЧ:ММ (TEXT), формат даты: ГГГГ-ММ-ДД.

CREATE TABLE IF NOT EXISTS department (
    dept_code  TEXT NOT NULL PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE IF NOT EXISTS category (
    category_id TEXT NOT NULL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE IF NOT EXISTS agent (
    agent_id   TEXT NOT NULL PRIMARY KEY,          -- табельный номер исполнителя
    full_name  TEXT NOT NULL,
    dept_code  TEXT NOT NULL REFERENCES department (dept_code)
) STRICT;

CREATE TABLE IF NOT EXISTS requester (
    requester_id TEXT NOT NULL PRIMARY KEY,        -- логин заявителя
    full_name    TEXT NOT NULL,
    dept_code    TEXT NOT NULL REFERENCES department (dept_code)
) STRICT;

CREATE TABLE IF NOT EXISTS ticket (
    ticket_id    TEXT NOT NULL PRIMARY KEY,        -- номер заявки
    subject      TEXT NOT NULL,
    category_id  TEXT NOT NULL REFERENCES category (category_id),
    requester_id TEXT NOT NULL REFERENCES requester (requester_id),
    agent_id     TEXT REFERENCES agent (agent_id), -- NULL, пока заявка не принята в работу
    priority     TEXT NOT NULL CHECK (priority IN ('low', 'normal', 'high')),
    status       TEXT NOT NULL CHECK (status IN ('new', 'in_progress', 'waiting', 'resolved')),
    opened_at    TEXT NOT NULL,
    resolved_at  TEXT,                             -- NULL, пока заявка не решена
    CHECK (opened_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]'
           AND julianday(opened_at) IS NOT NULL),
    CHECK (resolved_at IS NULL
           OR (resolved_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]'
               AND julianday(resolved_at) IS NOT NULL
               AND resolved_at >= opened_at)),
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
    CHECK (status = 'new' OR agent_id IS NOT NULL)
) STRICT;

CREATE TABLE IF NOT EXISTS ticket_event (
    event_id     TEXT NOT NULL PRIMARY KEY,
    ticket_id    TEXT NOT NULL REFERENCES ticket (ticket_id),
    event_kind   TEXT NOT NULL CHECK (event_kind IN ('in_progress', 'waiting', 'resolved')),
    agent_id     TEXT NOT NULL REFERENCES agent (agent_id),
    occurred_at  TEXT NOT NULL
        CHECK (occurred_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]'
               AND julianday(occurred_at) IS NOT NULL),
    UNIQUE (ticket_id, occurred_at)
) STRICT;

CREATE TABLE IF NOT EXISTS time_entry (
    entry_id   TEXT NOT NULL PRIMARY KEY,
    ticket_id  TEXT NOT NULL REFERENCES ticket (ticket_id),
    agent_id   TEXT NOT NULL REFERENCES agent (agent_id),
    work_day   TEXT NOT NULL
        CHECK (work_day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(work_day) = work_day),
    minutes    INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 480),
    UNIQUE (ticket_id, agent_id, work_day)
) STRICT;

-- Допустимые переходы состояния заявки (правило предметной области, выраженное триггером).
CREATE TRIGGER IF NOT EXISTS trg_ticket_status_flow
BEFORE UPDATE OF status ON ticket
WHEN NOT (
       OLD.status = NEW.status
    OR (OLD.status = 'new'         AND NEW.status = 'in_progress')
    OR (OLD.status = 'in_progress' AND NEW.status IN ('waiting', 'resolved'))
    OR (OLD.status = 'waiting'     AND NEW.status = 'in_progress')
)
BEGIN
    SELECT RAISE(ABORT, 'недопустимый переход состояния заявки');
END;

-- Вспомогательные индексы по внешним ключам.
CREATE INDEX IF NOT EXISTS ix_ticket_category  ON ticket (category_id);
CREATE INDEX IF NOT EXISTS ix_ticket_requester ON ticket (requester_id);
CREATE INDEX IF NOT EXISTS ix_event_ticket     ON ticket_event (ticket_id);
CREATE INDEX IF NOT EXISTS ix_time_ticket      ON time_entry (ticket_id);

-- Частичный индекс для поиска нерешённых заявок (запрос № 1).
CREATE INDEX IF NOT EXISTS ix_ticket_open_opened ON ticket (opened_at, ticket_id) WHERE resolved_at IS NULL;
