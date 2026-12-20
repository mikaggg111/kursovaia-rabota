"""Автоматические проверки на малом наборе (data/small). Запуск: python -m unittest discover -s tests -v"""
import json
import sqlite3
import warnings

warnings.simplefilter("ignore", ResourceWarning)  # соединения в памяти закрываются при сборке мусора
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import import_data as imp  # noqa: E402
import main as app  # noqa: E402

SMALL = ROOT / "data" / "small"


def fresh_db():
    conn = imp.connect(":memory:")
    imp.create_schema(conn)
    imp.load_all(conn, SMALL / "tickets.csv", SMALL / "staff_events.json")
    return conn


class TestConstraints(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def ins_ticket(self, **kw):
        v = dict(ticket_id="T100", subject="x", category_id="NET", requester_id="U01", agent_id=None,
                 priority="low", status="new", opened_at="2026-03-10 10:00", resolved_at=None)
        v.update(kw)
        self.conn.execute("INSERT INTO ticket VALUES (:ticket_id,:subject,:category_id,:requester_id,:agent_id,"
                          ":priority,:status,:opened_at,:resolved_at)", v)

    def test_01_duplicate_key_bad_reference_bad_date(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.ins_ticket(ticket_id="T001")                       # повтор ключа
        with self.assertRaises(sqlite3.IntegrityError):
            self.ins_ticket(category_id="NOPE")                     # ссылка на отсутствующую категорию
        with self.assertRaises(sqlite3.IntegrityError):
            self.ins_ticket(opened_at="2026-13-01 10:00")           # несуществующая дата
        with self.assertRaises(sqlite3.IntegrityError):
            self.ins_ticket(opened_at="10.03.2026")                 # неверный формат

    def test_02_resolution_rules(self):
        with self.assertRaises(sqlite3.IntegrityError):             # решение раньше создания
            self.ins_ticket(status="resolved", agent_id="A01", resolved_at="2026-03-10 09:00")
        with self.assertRaises(sqlite3.IntegrityError):             # статус resolved без даты решения
            self.ins_ticket(status="resolved", agent_id="A01")
        with self.assertRaises(sqlite3.IntegrityError):             # заявка в работе без исполнителя
            self.ins_ticket(status="in_progress")

    def test_03_invalid_status_and_transition(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.ins_ticket(status="closed")
        with self.assertRaises(sqlite3.IntegrityError):             # триггер: new -> waiting запрещён
            self.conn.execute("UPDATE ticket SET status = 'waiting' WHERE ticket_id = 'T004'")
        with self.assertRaises(sqlite3.IntegrityError):             # resolved -> in_progress запрещён
            self.conn.execute("UPDATE ticket SET status = 'in_progress' WHERE ticket_id = 'T002'")

    def test_04_time_entry_rules(self):
        base = ("E", "T001", "A01", "2026-03-09", 30)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO time_entry VALUES ('W100','T001','A01','2026-03-09',0)")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO time_entry VALUES ('W100','T001','A01','2026-02-30',30)")
        with self.assertRaises(sqlite3.IntegrityError):             # повтор (заявка, исполнитель, день)
            self.conn.execute("INSERT INTO time_entry VALUES ('W100','T001','A01','2026-03-02',30)")


class TestQueries(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def test_05_empty_result_and_null(self):
        _, rows = app.run_query(self.conn, 1, before="2026-01-01 00:00")
        self.assertEqual(rows, [])
        _, rows = app.run_query(self.conn, 4)
        self.assertEqual(rows[3], ("T004", None))                  # NULL для заявки без исполнителя
        _, rows = app.run_query(self.conn, 5)
        self.assertIn(("A02", None), rows)                         # исполнитель без открытых заявок

    def test_06_exact_answers(self):
        _, rows = app.run_query(self.conn, 1, before="2026-03-03 00:00")
        self.assertEqual(rows, [("T001", "Нет доступа к сети", "2026-03-02 09:00", "high")])
        _, rows = app.run_query(self.conn, 4)
        self.assertEqual(rows, [("T001", "A01"), ("T002", "A01"), ("T003", "A02"), ("T004", None)])
        _, rows = app.run_query(self.conn, 9)
        self.assertEqual(rows, [("T004", "new")])
        _, rows = app.run_query(self.conn, 6)
        self.assertEqual([(r[0], r[2], r[3]) for r in rows], [("MAIL", 1, 6.0), ("NET", 1, 24.0)])

    def test_07_exists_and_group_with_zero(self):
        _, rows = app.run_query(self.conn, 10)
        self.assertEqual(rows, [("NET", "Сеть и доступ")])
        _, rows = app.run_query(self.conn, 8)
        self.assertEqual([(r[0], r[2]) for r in rows], [("A01", 165), ("A02", 150)])

    def test_08_modifying_operations(self):
        app.run_query(self.conn, 11, ticket_id="T010", subject="Новая", category_id="NET", requester_id="U01",
                      priority="low", opened_at="2026-03-09 08:00")
        self.assertEqual(self.conn.execute("SELECT status FROM ticket WHERE ticket_id='T010'").fetchone(), ("new",))
        app.run_query(self.conn, 12, entry_id="W050", ticket_id="T001", agent_id="A01", work_day="2026-03-09",
                      minutes=30)
        self.assertEqual(self.conn.execute("SELECT minutes FROM time_entry WHERE entry_id='W050'").fetchone(), (30,))
        app.delete_ticket(self.conn, "T001")
        for table in ("ticket", "ticket_event", "time_entry"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE ticket_id=?", ("T001",)).fetchone()[0], 0)


class TestTransactions(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def test_09_status_change_and_event(self):
        ev = app.change_status(self.conn, "T004", "in_progress", "A02", "2026-03-06 09:00")
        st = app.ticket_state(self.conn, "T004")
        self.assertEqual(st["ticket"], ("in_progress", "A02", None))
        self.assertEqual(st["events"], 1)
        app.change_status(self.conn, "T004", "resolved", "A02", "2026-03-06 12:30")
        self.assertEqual(app.ticket_state(self.conn, "T004")["ticket"][0], "resolved")
        self.assertEqual(app.ticket_state(self.conn, "T004")["events"], 2)
        with self.assertRaises(ValueError):
            app.change_status(self.conn, "T004", "waiting", "A02", "2026-03-07 09:00")

    def test_10_rollback(self):
        before = imp.snapshot(self.conn)
        with self.assertRaises(app.InjectedFailure):
            app.change_status(self.conn, "T004", "in_progress", "A02", "2026-03-06 09:00", fail=True)
        self.assertEqual(imp.snapshot(self.conn), before)
        app.change_status(self.conn, "T004", "in_progress", "A02", "2026-03-06 09:00")
        self.assertEqual(app.ticket_state(self.conn, "T004")["events"], 1)


class TestImportExport(unittest.TestCase):
    def test_11_repeat_import_and_error_log(self):
        conn = fresh_db()
        first = imp.snapshot(conn)
        st = imp.load_all(conn, SMALL / "tickets.csv", SMALL / "staff_events.json")
        self.assertEqual(imp.snapshot(conn), first)
        self.assertEqual(st["inserted"], 0)
        # основной набор: неверные записи отклоняются и после повторной загрузки
        c2 = imp.connect(":memory:")
        imp.create_schema(c2)
        d = ROOT / "data"
        s1 = imp.load_all(c2, d / "tickets.csv", d / "staff_events.json")
        snap = imp.snapshot(c2)
        s2 = imp.load_all(c2, d / "tickets.csv", d / "staff_events.json")
        self.assertEqual(imp.snapshot(c2), snap)
        self.assertEqual({e[2] for e in s1["errors"]}, {"T9001", "T9002", "T9003", "E9001", "W9001"})
        self.assertEqual(len(s1["errors"]), len(s2["errors"]))

    def test_12_conflict_is_logged(self):
        conn = fresh_db()
        with tempfile.TemporaryDirectory() as tmp:
            src = (SMALL / "tickets.csv").read_text(encoding="utf-8").replace("Нет доступа к сети", "Другая тема")
            p = Path(tmp) / "t.csv"
            p.write_text(src, encoding="utf-8")
            st = imp.load_all(conn, p, SMALL / "staff_events.json")
        self.assertEqual([e[2] for e in st["errors"]], ["T001"])
        self.assertIn("Conflict", st["errors"][0][3])

    def test_13_export_and_readback(self):
        conn = fresh_db()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "e.json"
            app.export_json(conn, p)
            self.assertTrue(app.check_export(conn, p))
            doc = json.loads(p.read_text(encoding="utf-8"))
        t1 = next(t for t in doc["tickets"] if t["ticket_id"] == "T001")
        self.assertIsNone(t1["resolved_at"])                       # NULL -> null
        self.assertEqual(len(doc["tickets"]), 4)
        self.assertEqual(len(doc["events"]), 7)


class TestDecomposition(unittest.TestCase):
    def test_15_lossless_join(self):
        """Соединение отношений Ticket, Category, Requester, Department восстанавливает исходные строки CSV."""
        import csv
        conn = fresh_db()
        with open(SMALL / "tickets.csv", newline="", encoding="utf-8") as fh:
            src = {(r["ticket_no"], r["cat_code"], r["cat_name"], r["requester_login"], r["unit_code"],
                    r["unit_name"]) for r in csv.DictReader(fh)}
        joined = set(conn.execute(
            "SELECT t.ticket_id, c.category_id, c.name, r.requester_id, d.dept_code, d.name "
            "FROM ticket t JOIN category c ON c.category_id = t.category_id "
            "JOIN requester r ON r.requester_id = t.requester_id "
            "JOIN department d ON d.dept_code = r.dept_code").fetchall())
        self.assertEqual(joined, src)
        self.assertEqual(len(joined), 4)


class TestAnalytics(unittest.TestCase):
    def test_14_statistics_and_index(self):
        conn = fresh_db()
        res = app.run_statistics(conn)
        self.assertEqual(res[2]["rows"], [("MAIL", "Электронная почта", 1, 6.0), ("NET", "Сеть и доступ", 1, 24.0)])
        dept = {r[0]: r for r in res[3]["rows"]}
        self.assertEqual(dept["FIN"][1:4], (3, 1, 2))
        self.assertAlmostEqual(dept["FIN"][4], 1 / 3)
        self.assertEqual(dept["HR"][1:], (1, 1, 0, 1.0))
        self.assertEqual(sum(r[1] for r in res[1]["rows"]), 4)
        sql = app.read_queries()[1]["sql"]
        plan = conn.execute("EXPLAIN QUERY PLAN " + sql, {"before": "2026-03-03 00:00"}).fetchall()
        self.assertTrue(any("ix_ticket_open_opened" in r[3] for r in plan))


if __name__ == "__main__":
    unittest.main()
