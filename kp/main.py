"""Управление заявками технической поддержки. Запуск: python main.py."""
import json
import re
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import import_data as imp

ROOT = Path(__file__).parent
DB_MAIN = ROOT / "results" / "support.db"
DB_SMALL = ROOT / "results" / "support_small.db"
ALLOWED = {("new", "in_progress"), ("in_progress", "waiting"), ("in_progress", "resolved"),
           ("waiting", "in_progress")}


class InjectedFailure(Exception):
    """Искусственная ошибка для проверки отката транзакции."""


# ---------------------------------------------------------------- запросы
def read_queries(path=ROOT / "queries.sql"):
    text = Path(path).read_text(encoding="utf-8")
    parts = re.split(r"^-- #(\d+) \| ([^|]+) \| (.*)$", text, flags=re.M)
    qs = {}
    for i in range(1, len(parts), 4):
        qs[int(parts[i])] = {"category": parts[i + 1].strip(), "title": parts[i + 2].strip(),
                             "sql": parts[i + 3].strip()}
    return qs


def run_query(conn, n, **params):
    q = read_queries()[n]
    cur = conn.execute(q["sql"], params)
    if cur.description is None:
        return [], []
    return [d[0] for d in cur.description], cur.fetchall()


# ---------------------------------------------------------------- составная операция
def change_status(conn, ticket_id, new_status, agent_id, at, fail=False):
    """Меняет состояние заявки и записывает событие одной транзакцией.

    fail=True прерывает операцию между двумя изменениями (контрольный сбой): транзакция откатывается целиком.
    """
    at = imp.parse_ts(at, "at")
    row = conn.execute("SELECT status, agent_id FROM ticket WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if row is None:
        raise ValueError(f"заявка {ticket_id} не найдена")
    old_status, old_agent = row
    if (old_status, new_status) not in ALLOWED:
        raise ValueError(f"переход {old_status} -> {new_status} запрещён")
    n_ev = conn.execute("SELECT COUNT(*) FROM ticket_event").fetchone()[0]
    while True:
        n_ev += 1
        event_id = f"E{n_ev:04d}"
        if not conn.execute("SELECT 1 FROM ticket_event WHERE event_id = ?", (event_id,)).fetchone():
            break
    conn.execute("BEGIN")
    try:
        if new_status == "resolved":
            conn.execute("UPDATE ticket SET status = ?, resolved_at = ? WHERE ticket_id = ?",
                         (new_status, at, ticket_id))
        elif old_status == "new":
            conn.execute("UPDATE ticket SET status = ?, agent_id = ? WHERE ticket_id = ?",
                         (new_status, agent_id, ticket_id))
        else:
            conn.execute("UPDATE ticket SET status = ? WHERE ticket_id = ?", (new_status, ticket_id))
        if fail:
            raise InjectedFailure("контрольный сбой между изменением заявки и записью события")
        conn.execute("INSERT INTO ticket_event (event_id, ticket_id, event_kind, agent_id, occurred_at) "
                     "VALUES (?, ?, ?, ?, ?)", (event_id, ticket_id, new_status, agent_id, at))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return event_id


def ticket_state(conn, ticket_id):
    t = conn.execute("SELECT status, agent_id, resolved_at FROM ticket WHERE ticket_id = ?", (ticket_id,)).fetchone()
    n = conn.execute("SELECT COUNT(*) FROM ticket_event WHERE ticket_id = ?", (ticket_id,)).fetchone()[0]
    return {"ticket": t, "events": n}


# ---------------------------------------------------------------- выгрузка
def export_json(conn, path):
    tickets = [dict(zip(["ticket_id", "subject", "category_id", "requester_id", "agent_id", "priority",
                         "status", "opened_at", "resolved_at"], r))
               for r in conn.execute("SELECT ticket_id, subject, category_id, requester_id, agent_id, priority, "
                                     "status, opened_at, resolved_at FROM ticket ORDER BY ticket_id")]
    events = [dict(zip(["event_id", "ticket_id", "event_kind", "agent_id", "occurred_at"], r))
              for r in conn.execute("SELECT event_id, ticket_id, event_kind, agent_id, occurred_at "
                                    "FROM ticket_event ORDER BY event_id")]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"tickets": tickets, "events": events}, fh, ensure_ascii=False, indent=1)
    return len(tickets), len(events)


def read_export(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def check_export(conn, path):
    """Сравнивает выгруженный и прочитанный обратно состав записей с базой."""
    doc = read_export(path)
    t_db = [dict(zip(["ticket_id", "subject", "category_id", "requester_id", "agent_id", "priority", "status",
                      "opened_at", "resolved_at"], r))
            for r in conn.execute("SELECT ticket_id, subject, category_id, requester_id, agent_id, priority, "
                                  "status, opened_at, resolved_at FROM ticket ORDER BY ticket_id")]
    e_db = [dict(zip(["event_id", "ticket_id", "event_kind", "agent_id", "occurred_at"], r))
            for r in conn.execute("SELECT event_id, ticket_id, event_kind, agent_id, occurred_at "
                                  "FROM ticket_event ORDER BY event_id")]
    return doc["tickets"] == t_db and doc["events"] == e_db


# ---------------------------------------------------------------- загрузка
def do_load(small):
    data = ROOT / "data" / ("small" if small else "")
    db = DB_SMALL if small else DB_MAIN
    db.parent.mkdir(exist_ok=True)
    if db.exists():
        db.unlink()
    conn = imp.connect(db)
    imp.create_schema(conn)
    st = imp.load_all(conn, data / "tickets.csv", data / "staff_events.json",
                      ROOT / "results" / ("import_errors_small.csv" if small else "import_errors.csv"))
    return conn, st


def fmt_table(cols, rows):
    lines = ["\t".join(cols)] + ["\t".join("NULL" if v is None else str(v) for v in r) for r in rows]
    return "\n".join(lines)



# Статистика рассчитывается прямо по основной базе (без дополнительных таблиц).
def run_statistics(conn):
    cols, rows = run_query(conn, 6)
    days = conn.execute("SELECT substr(opened_at,1,10), COUNT(*) FROM ticket GROUP BY 1 ORDER BY 1").fetchall()
    dept = conn.execute("""
        SELECT d.dept_code, COUNT(t.ticket_id), COUNT(t.resolved_at),
               COUNT(t.ticket_id) - COUNT(t.resolved_at),
               COUNT(t.resolved_at) * 1.0 / NULLIF(COUNT(t.ticket_id), 0)
        FROM department d JOIN requester r ON r.dept_code=d.dept_code
        LEFT JOIN ticket t ON t.requester_id=r.requester_id
        GROUP BY d.dept_code ORDER BY d.dept_code
    """).fetchall()
    return {1: {"title": "Заявки по дням", "columns": ["День", "Заявок"], "rows": days},
            2: {"title": "Среднее время решения по категориям", "columns": cols, "rows": rows},
            3: {"title": "Доля решённых по подразделениям", "columns": ["Код", "Заявок", "Решено", "Не решено", "Доля"], "rows": dept}}


def delete_ticket(conn, ticket_id):
    """Удаляет заявку и связанные события/затраты одной транзакцией."""
    if not conn.execute("SELECT 1 FROM ticket WHERE ticket_id=?", (ticket_id,)).fetchone():
        raise ValueError("Заявка не найдена")
    conn.execute("BEGIN")
    try:
        conn.execute("DELETE FROM ticket_event WHERE ticket_id=?", (ticket_id,))
        conn.execute("DELETE FROM time_entry WHERE ticket_id=?", (ticket_id,))
        conn.execute("DELETE FROM ticket WHERE ticket_id=?", (ticket_id,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def print_tickets(conn):
    cur = conn.execute("SELECT ticket_id, subject, status, priority, agent_id FROM ticket ORDER BY ticket_id")
    print(fmt_table(["Номер", "Тема", "Статус", "Приоритет", "Исполнитель"], cur.fetchall()))


def show_refs(conn, sql):
    for code, name in conn.execute(sql):
        print(code, "-", name)


def date_input(label, default=None):
    default = default or datetime.now().strftime("%Y-%m-%d %H:%M")
    return imp.parse_ts(input(f"{label} [{default}]: ").strip() or default, label)


def register_ticket(conn):
    number = input("Номер новой заявки: ").strip()
    subject = input("Тема заявки: ").strip()
    if not number or not subject:
        raise ValueError("Номер и тема обязательны")
    print("Категории:")
    show_refs(conn, "SELECT category_id,name FROM category ORDER BY category_id")
    cat = input("Код категории: ").strip()
    print("Заявители:")
    show_refs(conn, "SELECT requester_id,full_name FROM requester ORDER BY requester_id")
    requester = input("Код заявителя: ").strip()
    priority = input("Приоритет (low/normal/high) [normal]: ").strip() or "normal"
    opened = date_input("Дата и время создания")
    run_query(conn, 11, ticket_id=number, subject=subject, category_id=cat,
              requester_id=requester, priority=priority, opened_at=opened)
    print("Заявка создана.")


def update_ticket(conn):
    number = input("Номер заявки: ").strip()
    row = conn.execute("SELECT status, agent_id, opened_at FROM ticket WHERE ticket_id=?", (number,)).fetchone()
    if row is None:
        raise ValueError("Заявка не найдена")
    state, agent, opened = row
    options = sorted(b for a, b in ALLOWED if a == state)
    print("Текущее состояние:", state)
    if not options:
        print("Заявка уже решена.")
        return
    print("Допустимые состояния:", ", ".join(options))
    status = input("Новое состояние: ").strip()
    if status not in options:
        raise ValueError("Переход запрещён")
    if agent is None:
        show_refs(conn, "SELECT agent_id,full_name FROM agent ORDER BY agent_id")
        agent = input("Код исполнителя: ").strip()
    last = conn.execute("SELECT MAX(occurred_at) FROM ticket_event WHERE ticket_id=?", (number,)).fetchone()[0]
    default = max(opened, datetime.now().strftime("%Y-%m-%d %H:%M"))
    if last and default <= last:
        default = (datetime.strptime(last, "%Y-%m-%d %H:%M") + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")
    at = date_input("Время изменения", default)
    if at < opened or (last and at <= last):
        raise ValueError("Дата не может быть раньше открытия или предыдущего события")
    event = change_status(conn, number, status, agent, at)
    print("Состояние изменено, событие:", event)


def record_time(conn):
    entry = input("Номер записи времени: ").strip()
    ticket = input("Номер заявки: ").strip()
    row = conn.execute("SELECT agent_id FROM ticket WHERE ticket_id=?", (ticket,)).fetchone()
    if row is None or row[0] is None:
        raise ValueError("Сначала назначьте исполнителя заявки")
    day = imp.parse_day(input("День (ГГГГ-ММ-ДД): "), "work_day")
    minutes = int(input("Количество минут (1-480): "))
    run_query(conn, 12, entry_id=entry, ticket_id=ticket, agent_id=row[0], work_day=day, minutes=minutes)
    print("Запись времени добавлена.")


def query_menu(conn):
    queries = read_queries()
    for n, q in queries.items():
        print(f"{n}. {q['title']}")
    print("0. Назад")
    n = int(input("Номер запроса: "))
    if n == 0:
        return
    if n not in queries:
        raise ValueError("Такого запроса нет")
    if n == 11:
        return register_ticket(conn)
    if n == 12:
        return record_time(conn)
    params = {}
    for key in dict.fromkeys(re.findall(r":([A-Za-z_]\w*)", queries[n]["sql"])):
        label = {"before": "До даты", "date_from": "Начало периода", "date_to": "Конец периода", "priority": "Приоритет (low/normal/high)"}.get(key, key)
        params[key] = date_input(label) if key in ("before", "date_from", "date_to") else input(label + ": ").strip()
    cols, rows = run_query(conn, n, **params)
    print(fmt_table(cols, rows))
    print("Строк:", len(rows))


def print_statistics(conn):
    total, resolved = conn.execute("SELECT COUNT(*), COUNT(resolved_at) FROM ticket").fetchone()
    print(f"Всего заявок: {total}; решено: {resolved}; не решено: {total-resolved}")
    for n, report in run_statistics(conn).items():
        rows = report["rows"]
        if n == 3:
            rows = [(*r[:4], f"{r[4]:.1%}" if r[4] is not None else None) for r in rows]
        print("\n" + report["title"])
        print(fmt_table(report["columns"], rows))


def load_summary(small):
    conn, stats = do_load(small)
    with closing(conn):
        print("Всего строк:", sum(imp.table_counts(conn).values()))
        print("CSV принято:", stats["csv_ok"], "отклонено:", stats["csv_bad"])
        print("JSON принято:", stats["json_ok"], "отклонено:", stats["json_bad"])
        print("База подготовлена.")


def rollback_demo():
    # Отдельная временная база, рабочая база не изменяется.
    with closing(imp.connect(":memory:")) as conn:
        imp.create_schema(conn)
        data = ROOT / "data" / "small"
        imp.load_all(conn, data / "tickets.csv", data / "staff_events.json")
        print("До:", ticket_state(conn, "T004"))
        try:
            change_status(conn, "T004", "in_progress", "A02", "2026-03-06 09:00", fail=True)
        except InjectedFailure as exc:
            print("Сбой:", exc)
        print("После сбоя:", ticket_state(conn, "T004"))
        ev = change_status(conn, "T004", "in_progress", "A02", "2026-03-06 09:00")
        print("Повтор без сбоя, событие", ev, ticket_state(conn, "T004"))


def main():
    small = False
    while True:
        db = DB_SMALL if small else DB_MAIN
        try:
            if not db.exists():
                load_summary(small)
            print("\nУправление заявками технической поддержки |", "Малый набор" if small else "Основной набор")
            print("""1. Показать заявки
2. Создать заявку
3. Изменить статус заявки
4. Удалить заявку
5. Выполнить SQL-запрос
6. Показать статистику
7. Запустить тесты
8. Восстановить исходные данные
9. Переключить основной/малый набор
10. Выгрузить заявки в JSON
11. Демонстрация отката транзакции
0. Выход""")
            choice = input("Выберите действие: ").strip()
            if choice == "0":
                break
            if choice == "7":
                suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
                unittest.TextTestRunner(verbosity=2).run(suite)
                continue
            if choice == "8":
                answer = input("Все ручные изменения выбранной базы будут удалены. Продолжить? (да/нет): ")
                if answer.strip().lower() == "да":
                    load_summary(small)
                continue
            if choice == "9":
                small = not small
                continue
            if choice == "11":
                rollback_demo()
                continue
            with closing(imp.connect(db)) as conn:
                imp.create_schema(conn)
                if choice == "1":
                    print_tickets(conn)
                elif choice == "2":
                    register_ticket(conn)
                elif choice == "3":
                    update_ticket(conn)
                elif choice == "4":
                    number = input("Номер удаляемой заявки: ").strip()
                    if input("Удалить заявку, её события и записи времени? (да/нет): ").strip().lower() == "да":
                        delete_ticket(conn, number)
                        print("Заявка удалена.")
                elif choice == "5":
                    query_menu(conn)
                elif choice == "6":
                    print_statistics(conn)
                elif choice == "10":
                    path = ROOT / "results" / ("small_export.json" if small else "export.json")
                    n, e = export_json(conn, path)
                    print("Выгружено заявок:", n, "событий:", e, "Проверка:", check_export(conn, path))
                else:
                    print("Нет такого пункта меню.")
        except (ValueError, KeyError, sqlite3.Error, OSError) as exc:
            print("Ошибка:", exc)
        except (EOFError, KeyboardInterrupt):
            break


if __name__ == "__main__":
    main()
