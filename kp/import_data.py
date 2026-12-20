"""Загрузка двух источников (CSV и JSON) в базу SQLite, преобразование полей и журнал ошибок.

Порядок: исполнители (JSON) -> строки CSV (подразделение, категория, заявитель, заявка) -> события и затраты (JSON).
Каждая запись обрабатывается в собственной точке сохранения (SAVEPOINT): при ошибке откатывается только она.
Повторная загрузка: запись с тем же ключом и теми же значениями принимается без вставки, иное значение — конфликт.
"""
import csv
import json
import sqlite3
from datetime import datetime
from pathlib import Path

PRIO_MAP = {"1": "low", "2": "normal", "3": "high"}
STATE_MAP = {"new": "new", "work": "in_progress", "wait": "waiting", "done": "resolved"}


class ImportErrorRecord(Exception):
    """Ошибка преобразования или проверки одной записи."""


class Conflict(Exception):
    """Запись с таким ключом уже есть, но значения отличаются."""


def connect(path):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn, schema_path=None):
    schema_path = schema_path or Path(__file__).parent / "schema.sql"
    conn.executescript(Path(schema_path).read_text(encoding="utf-8"))


def parse_ts(value, field):
    """Приводит 'ГГГГ-ММ-ДД ЧЧ:ММ' или 'ГГГГ-ММ-ДДTЧЧ:ММ' к виду 'ГГГГ-ММ-ДД ЧЧ:ММ'. Пустое значение -> None."""
    if value is None:
        return None
    value = str(value).strip()
    if value == "":
        return None
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(value, f).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    raise ImportErrorRecord(f"поле {field}: неверный формат даты и времени «{value}»")


def parse_day(value, field):
    value = (value or "").strip()
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ImportErrorRecord(f"поле {field}: неверный формат даты «{value}»")


def put(conn, table, key_cols, row):
    """Вставляет строку либо подтверждает совпадение с уже имеющейся. Возвращает 'new' или 'same'."""
    where = " AND ".join(f"{k} = ?" for k in key_cols)
    cur = conn.execute(f"SELECT {', '.join(row)} FROM {table} WHERE {where}", [row[k] for k in key_cols])
    old = cur.fetchone()
    if old is not None:
        if tuple(old) == tuple(row.values()):
            return "same"
        raise Conflict(f"{table}: ключ {[row[k] for k in key_cols]} уже есть с другими значениями")
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                 list(row.values()))
    return "new"


class Loader:
    def __init__(self, conn):
        self.conn = conn
        self.errors = []      # (источник, позиция, идентификатор, причина)
        self.stats = {"csv_ok": 0, "csv_bad": 0, "json_ok": 0, "json_bad": 0,
                      "inserted": 0, "same": 0}

    def _record(self, source, pos, rec_id, func):
        c = self.conn
        c.execute("SAVEPOINT rec")
        try:
            results = func()
            c.execute("RELEASE rec")
            self.stats["inserted"] += results.count("new")
            self.stats["same"] += results.count("same")
            self.stats[source + "_ok"] += 1
        except (ImportErrorRecord, Conflict, sqlite3.IntegrityError, KeyError, ValueError, TypeError) as e:
            c.execute("ROLLBACK TO rec")
            c.execute("RELEASE rec")
            self.stats[source + "_bad"] += 1
            reason = " ".join(f"{type(e).__name__}: {e}".split())
            self.errors.append((source.upper(), pos, rec_id, reason[:160]))

    # ---- JSON: исполнители -------------------------------------------------
    def load_agents(self, doc):
        for pos, a in enumerate(doc.get("agents", []), 1):
            def f(a=a):
                return [put(self.conn, "department", ["dept_code"],
                            {"dept_code": a["unitCode"].strip(), "name": a["unitName"].strip()}),
                        put(self.conn, "agent", ["agent_id"],
                            {"agent_id": a["tab"].strip(), "full_name": a["fullName"].strip(),
                             "dept_code": a["unitCode"].strip()})]
            self._record("json", f"agents[{pos}]", a.get("tab", "?"), f)

    # ---- CSV: заявки и справочники ------------------------------------------
    def load_tickets(self, csv_path):
        with open(csv_path, newline="", encoding="utf-8") as fh:
            for pos, r in enumerate(csv.DictReader(fh), 1):
                r = {k: (v or "").strip() for k, v in r.items()}

                def f(r=r):
                    opened = parse_ts(r["opened"], "opened")
                    resolved = parse_ts(r["resolved"], "resolved")
                    if r["prio"] not in PRIO_MAP:
                        raise ImportErrorRecord(f"поле prio: неизвестное значение «{r['prio']}»")
                    if r["state"] not in STATE_MAP:
                        raise ImportErrorRecord(f"поле state: неизвестное значение «{r['state']}»")
                    res = [
                        put(self.conn, "department", ["dept_code"],
                            {"dept_code": r["unit_code"], "name": r["unit_name"]}),
                        put(self.conn, "category", ["category_id"],
                            {"category_id": r["cat_code"], "name": r["cat_name"]}),
                        put(self.conn, "requester", ["requester_id"],
                            {"requester_id": r["requester_login"], "full_name": r["requester_name"],
                             "dept_code": r["unit_code"]}),
                        put(self.conn, "ticket", ["ticket_id"],
                            {"ticket_id": r["ticket_no"], "subject": r["subject"], "category_id": r["cat_code"],
                             "requester_id": r["requester_login"], "agent_id": r["agent_tab"] or None,
                             "priority": PRIO_MAP[r["prio"]], "status": STATE_MAP[r["state"]],
                             "opened_at": opened, "resolved_at": resolved}),
                    ]
                    return res
                self._record("csv", f"строка {pos}", r.get("ticket_no", "?"), f)

    # ---- JSON: события и затраты времени ------------------------------------
    def load_events_and_work(self, doc):
        for pos, e in enumerate(doc.get("events", []), 1):
            def f(e=e):
                return [put(self.conn, "ticket_event", ["event_id"],
                            {"event_id": e["id"], "ticket_id": e["ticket"], "event_kind": e["status"],
                             "agent_id": e["by"], "occurred_at": parse_ts(e["at"], "at")})]
            self._record("json", f"events[{pos}]", e.get("id", "?"), f)
        for pos, w in enumerate(doc.get("work", []), 1):
            def f(w=w):
                return [put(self.conn, "time_entry", ["entry_id"],
                            {"entry_id": w["id"], "ticket_id": w["ticket"], "agent_id": w["agent"],
                             "work_day": parse_day(w["day"], "day"), "minutes": int(w["minutes"])})]
            self._record("json", f"work[{pos}]", w.get("id", "?"), f)


def load_all(conn, csv_path, json_path, errors_path=None):
    """Загружает оба источника. Возвращает словарь со статистикой и списком ошибок."""
    with open(json_path, encoding="utf-8") as fh:
        doc = json.load(fh)
    ld = Loader(conn)
    conn.execute("BEGIN")
    ld.load_agents(doc)
    ld.load_tickets(csv_path)
    ld.load_events_and_work(doc)
    conn.execute("COMMIT")
    if errors_path:
        Path(errors_path).parent.mkdir(parents=True, exist_ok=True)
        with open(errors_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["source", "position", "id", "reason"])
            w.writerows(ld.errors)
    out = dict(ld.stats)
    out["errors"] = ld.errors
    return out


def table_counts(conn):
    names = ["department", "category", "agent", "requester", "ticket", "ticket_event", "time_entry"]
    return {n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}


def snapshot(conn):
    """Полный снимок всех таблиц для сравнения до и после повторной загрузки."""
    out = {}
    for n in table_counts(conn):
        out[n] = conn.execute(f"SELECT * FROM {n} ORDER BY 1").fetchall()
    return out
