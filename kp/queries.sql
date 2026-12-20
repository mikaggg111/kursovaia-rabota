-- 12 пронумерованных операций. Параметры передаются именованными (:name) средствами sqlite3.
-- Формат строки-разделителя: "-- #N | категория | пояснение".

-- #1 | отбор | Открытые (нерешённые) заявки, созданные до момента :before
SELECT ticket_id, subject, opened_at, priority
FROM ticket INDEXED BY ix_ticket_open_opened
WHERE resolved_at IS NULL
  AND opened_at < :before
ORDER BY opened_at, ticket_id;

-- #2 | отбор | Заявки, созданные в интервале [:date_from, :date_to) с приоритетом :priority
SELECT ticket_id, subject, opened_at, status
FROM ticket
WHERE opened_at >= :date_from
  AND opened_at <  :date_to
  AND priority = :priority
ORDER BY opened_at, ticket_id;

-- #3 | соединение | Журнал событий с заявками, категориями и исполнителями
SELECT e.occurred_at, e.ticket_id, c.name AS category, a.full_name AS agent, e.event_kind
FROM ticket_event AS e
JOIN ticket   AS t ON t.ticket_id   = e.ticket_id
JOIN category AS c ON c.category_id = t.category_id
JOIN agent    AS a ON a.agent_id    = e.agent_id
ORDER BY e.occurred_at, e.event_id;

-- #4 | соединение | Все заявки с исполнителем, если он назначен (LEFT JOIN, NULL для новых заявок)
SELECT t.ticket_id, a.agent_id
FROM ticket AS t
LEFT JOIN agent AS a ON a.agent_id = t.agent_id
ORDER BY t.ticket_id;

-- #5 | соединение | Все исполнители и их нерешённые заявки (LEFT JOIN, NULL при отсутствии заявок)
SELECT a.agent_id, t.ticket_id
FROM agent AS a
LEFT JOIN ticket AS t
       ON t.agent_id = a.agent_id AND t.resolved_at IS NULL
ORDER BY a.agent_id, t.ticket_id;

-- #6 | группировка | Среднее время решения (часы) по категориям; категории без решённых заявок дают NULL
SELECT c.category_id, c.name,
       COUNT(t.ticket_id) AS resolved_cnt,
       ROUND(AVG((julianday(t.resolved_at) - julianday(t.opened_at)) * 24), 2) AS avg_hours
FROM category AS c
LEFT JOIN ticket AS t
       ON t.category_id = c.category_id AND t.resolved_at IS NOT NULL
GROUP BY c.category_id, c.name
ORDER BY c.category_id;

-- #7 | группировка | Число заявок и решённых заявок по подразделениям заявителей
SELECT d.dept_code, d.name,
       COUNT(t.ticket_id) AS tickets,
       COUNT(t.resolved_at) AS resolved
FROM department AS d
JOIN requester AS r ON r.dept_code = d.dept_code
LEFT JOIN ticket AS t ON t.requester_id = r.requester_id
GROUP BY d.dept_code, d.name
ORDER BY d.dept_code;

-- #8 | группировка | Суммарные затраты времени (минуты) по исполнителям, включая нулевые
SELECT a.agent_id, a.full_name, COALESCE(SUM(te.minutes), 0) AS total_minutes
FROM agent AS a
LEFT JOIN time_entry AS te ON te.agent_id = a.agent_id
GROUP BY a.agent_id, a.full_name
ORDER BY a.agent_id;

-- #9 | not_exists | Заявки без единой записи о затратах времени
SELECT t.ticket_id, t.status
FROM ticket AS t
WHERE NOT EXISTS (SELECT 1 FROM time_entry AS te WHERE te.ticket_id = t.ticket_id)
ORDER BY t.ticket_id;

-- #10 | exists | Категории, в которых есть нерешённая заявка высокого приоритета
SELECT c.category_id, c.name
FROM category AS c
WHERE EXISTS (SELECT 1 FROM ticket AS t
              WHERE t.category_id = c.category_id
                AND t.priority = 'high'
                AND t.resolved_at IS NULL)
ORDER BY c.category_id;

-- #11 | изменение | Регистрация новой заявки
INSERT INTO ticket (ticket_id, subject, category_id, requester_id, agent_id, priority, status, opened_at, resolved_at)
VALUES (:ticket_id, :subject, :category_id, :requester_id, NULL, :priority, 'new', :opened_at, NULL);

-- #12 | изменение | Запись затрат времени исполнителя по заявке
INSERT INTO time_entry (entry_id, ticket_id, agent_id, work_day, minutes)
VALUES (:entry_id, :ticket_id, :agent_id, :work_day, :minutes);
