"""Генерация исходных файлов: data/tickets.csv (источник 1) и data/staff_events.json (источник 2).

Все данные вымышленные. Генератор детерминирован: при одном и том же --seed файлы совпадают.
Использование:
    python seed.py            # основной набор в data/ (80 заявок + 4 намеренно неверные записи)
    python seed.py --small    # малый контрольный набор в data/small/
"""
import argparse
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

CSV_FIELDS = ["ticket_no", "subject", "prio", "cat_code", "cat_name", "requester_login",
              "requester_name", "unit_code", "unit_name", "agent_tab", "state", "opened", "resolved"]

DEPARTMENTS = [("FIN", "Финансовый отдел"), ("HR", "Отдел кадров"), ("LOG", "Логистика"),
               ("MKT", "Маркетинг"), ("LAB", "Исследовательская лаборатория")]
SUPPORT_UNIT = ("ITS", "Служба технической поддержки")
CATEGORIES = [("NET", "Сеть и доступ", 22), ("MAIL", "Электронная почта", 18), ("SOFT", "Программное обеспечение", 24),
              ("HARD", "Оборудование", 16), ("ACC", "Учётные записи", 14), ("PRN", "Печать", 6)]
SUBJECTS = {
    "NET": ["Нет доступа к сети", "Медленный интернет", "Не работает VPN", "Обрыв Wi-Fi в кабинете"],
    "MAIL": ["Не приходит почта", "Переполнен ящик", "Ошибка отправки письма", "Не открывается календарь"],
    "SOFT": ["Не запускается программа", "Нужна установка ПО", "Ошибка при обновлении", "Зависает офисный пакет"],
    "HARD": ["Не включается монитор", "Шумит системный блок", "Не работает клавиатура", "Замена мыши"],
    "ACC": ["Сброс пароля", "Заблокирована учётная запись", "Права доступа к папке", "Новая учётная запись"],
    "PRN": ["Принтер не печатает", "Замятие бумаги", "Не определяется сканер"],
}
FIRST = ["Анна", "Борис", "Виктор", "Галина", "Денис", "Елена", "Игорь", "Ксения", "Леонид", "Мария",
         "Николай", "Ольга", "Павел", "Римма", "Степан", "Татьяна", "Фёдор", "Юлия"]
LAST = ["Орлов", "Лебедев", "Зайцев", "Крылов", "Мартынов", "Соколов", "Тихонов", "Ефимов", "Громов", "Исаев",
        "Власов", "Беляев", "Комаров", "Фролов", "Данилов", "Куликов", "Горелов", "Жуков"]
AGENTS = [("A01", "Смирнов Алексей"), ("A02", "Кузнецова Ирина"), ("A03", "Попов Дмитрий"),
          ("A04", "Васильева Наталья"), ("A05", "Новиков Сергей"), ("A06", "Морозова Лидия")]
PRIO = {"low": 1, "normal": 2, "high": 3}
STATE = {"new": "new", "in_progress": "work", "waiting": "wait", "resolved": "done"}


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M")


def write_files(out: Path, rows, agents, events, work):
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "tickets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)
    doc = {"agents": agents, "events": events, "work": work}
    with open(out / "staff_events.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)


def small(out: Path):
    cats = {"NET": "Сеть и доступ", "MAIL": "Электронная почта"}
    req = {"U01": ("Орлов Антон", "FIN"), "U02": ("Лебедева Вера", "FIN"), "U03": ("Зайцев Павел", "HR")}
    units = dict(DEPARTMENTS)

    def row(no, subj, prio, cat, user, agent, state, opened, resolved):
        n, u = req[user]
        return dict(ticket_no=no, subject=subj, prio=prio, cat_code=cat, cat_name=cats[cat],
                    requester_login=user, requester_name=n, unit_code=u, unit_name=units[u],
                    agent_tab=agent, state=state, opened=opened, resolved=resolved)

    rows = [
        row("T001", "Нет доступа к сети", 3, "NET", "U01", "A01", "work", "2026-03-02 09:00", ""),
        row("T002", "Не приходит почта", 2, "MAIL", "U02", "A01", "done", "2026-03-02 10:00", "2026-03-02 16:00"),
        row("T003", "Не работает VPN", 2, "NET", "U03", "A02", "done", "2026-03-03 11:00", "2026-03-04 11:00"),
        row("T004", "Переполнен ящик", 1, "MAIL", "U02", "", "new", "2026-03-05 09:30", ""),
    ]
    agents = [{"tab": "A01", "fullName": "Смирнов Алексей", "unitCode": SUPPORT_UNIT[0], "unitName": SUPPORT_UNIT[1]},
              {"tab": "A02", "fullName": "Кузнецова Ирина", "unitCode": SUPPORT_UNIT[0], "unitName": SUPPORT_UNIT[1]}]
    events = [
        {"id": "E001", "ticket": "T001", "status": "in_progress", "at": "2026-03-02T09:20", "by": "A01"},
        {"id": "E002", "ticket": "T002", "status": "in_progress", "at": "2026-03-02T10:10", "by": "A01"},
        {"id": "E003", "ticket": "T002", "status": "resolved", "at": "2026-03-02T16:00", "by": "A01"},
        {"id": "E004", "ticket": "T003", "status": "in_progress", "at": "2026-03-03T11:30", "by": "A02"},
        {"id": "E005", "ticket": "T003", "status": "waiting", "at": "2026-03-03T15:00", "by": "A02"},
        {"id": "E006", "ticket": "T003", "status": "in_progress", "at": "2026-03-04T09:00", "by": "A02"},
        {"id": "E007", "ticket": "T003", "status": "resolved", "at": "2026-03-04T11:00", "by": "A02"},
    ]
    work = [
        {"id": "W001", "ticket": "T001", "agent": "A01", "day": "2026-03-02", "minutes": 45},
        {"id": "W002", "ticket": "T002", "agent": "A01", "day": "2026-03-02", "minutes": 120},
        {"id": "W003", "ticket": "T003", "agent": "A02", "day": "2026-03-03", "minutes": 90},
        {"id": "W004", "ticket": "T003", "agent": "A02", "day": "2026-03-04", "minutes": 60},
    ]
    write_files(out, rows, agents, events, work)


def main_set(out: Path, seed: int, n_tickets: int = 80, n_requesters: int = 30):
    rnd = random.Random(seed)
    units = dict(DEPARTMENTS)
    requesters = []
    for i in range(1, n_requesters + 1):
        name = f"{rnd.choice(LAST)} {rnd.choice(FIRST)}"
        requesters.append((f"u{i:02d}", name, rnd.choice(DEPARTMENTS)[0]))
    cat_codes = [c[0] for c in CATEGORIES]
    cat_weights = [c[2] for c in CATEGORIES]
    cat_names = {c[0]: c[1] for c in CATEGORIES}
    agents = [{"tab": t, "fullName": n, "unitCode": SUPPORT_UNIT[0], "unitName": SUPPORT_UNIT[1]} for t, n in AGENTS]

    start = datetime(2026, 1, 12, 8, 30)
    rows, events, work = [], [], []
    ev_n = wk_n = 0
    for i in range(1, n_tickets + 1):
        no = f"T{i:04d}"
        cat = rnd.choices(cat_codes, cat_weights)[0]
        uid, uname, ucode = rnd.choice(requesters)
        prio = rnd.choices(["low", "normal", "high"], [3, 5, 2])[0]
        opened = start + timedelta(days=rnd.randint(0, 150), hours=rnd.randint(0, 9), minutes=rnd.randint(0, 59))
        opened = opened.replace(second=0, microsecond=0)
        fate = rnd.choices(["new", "in_progress", "waiting", "resolved"], [8, 10, 7, 75])[0]
        agent = rnd.choice(AGENTS)[0] if fate != "new" else ""
        resolved = ""
        chain = []
        if fate != "new":
            t = opened + timedelta(minutes=rnd.randint(10, 150))
            chain.append(("in_progress", t))
            if fate == "waiting":
                chain.append(("waiting", t + timedelta(hours=rnd.randint(1, 8))))
            elif fate == "in_progress":
                if rnd.random() < 0.4:
                    t2 = t + timedelta(hours=rnd.randint(1, 8))
                    chain.append(("waiting", t2))
                    chain.append(("in_progress", t2 + timedelta(hours=rnd.randint(2, 20))))
            else:
                if rnd.random() < 0.3:
                    t2 = t + timedelta(hours=rnd.randint(1, 8))
                    chain.append(("waiting", t2))
                    t = t2 + timedelta(hours=rnd.randint(2, 20))
                    chain.append(("in_progress", t))
                end = t + timedelta(hours=rnd.choice([1, 2, 3, 5, 8, 20, 30, 47, 70]), minutes=rnd.randint(0, 59))
                chain.append(("resolved", end))
                resolved = fmt(end)
        rows.append(dict(ticket_no=no, subject=rnd.choice(SUBJECTS[cat]), prio=PRIO[prio], cat_code=cat,
                         cat_name=cat_names[cat], requester_login=uid, requester_name=uname, unit_code=ucode,
                         unit_name=units[ucode], agent_tab=agent, state=STATE[fate], opened=fmt(opened),
                         resolved=resolved))
        for kind, t in chain:
            ev_n += 1
            events.append({"id": f"E{ev_n:04d}", "ticket": no, "status": kind, "at": iso(t), "by": agent})
        if chain and rnd.random() > 0.15:
            days = sorted({chain[0][1].date(), chain[-1][1].date()})
            for d in days:
                wk_n += 1
                work.append({"id": f"W{wk_n:04d}", "ticket": no, "agent": agent, "day": d.isoformat(),
                             "minutes": rnd.choice([15, 20, 30, 45, 60, 90, 120, 180])})

    # Намеренно неверные записи (для журнала ошибок).
    bad = dict(rows[0])
    bad.update(ticket_no="T9001", opened="2026-13-40 10:00", resolved="", state="new", agent_tab="")
    rows.append(bad)
    bad = dict(rows[1])
    bad.update(ticket_no="T9002", opened="2026-02-10 12:00", resolved="2026-02-10 09:00", state="done")
    rows.append(bad)
    bad = dict(rows[2])
    bad.update(ticket_no="T9003", state="work", agent_tab="A99", opened="2026-02-11 12:00", resolved="")
    rows.append(bad)
    events.append({"id": "E9001", "ticket": "T999", "status": "in_progress", "at": "2026-02-12T10:00", "by": "A01"})
    work.append({"id": "W9001", "ticket": "T0001", "agent": "A01", "day": "2026-02-12", "minutes": 0})
    write_files(out, rows, agents, events, work)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true", help="малый контрольный набор")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    base = Path(__file__).parent / "data"
    if a.small:
        small(Path(a.out) if a.out else base / "small")
        print("Малый набор записан.")
    else:
        main_set(Path(a.out) if a.out else base, a.seed)
        print("Основной набор записан.")
