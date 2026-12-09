import sqlite3
from calendar import monthrange
from contextlib import closing
from datetime import date
from pathlib import Path

from flask import Flask, request

app = Flask(__name__)


DB_PATH = Path(__file__).with_name("frokostordning.sqlite3")
EXAMPLE_DATE = "2026-12-07"
DEMO_EMPLOYEE_ID = 1
DEMO_EMPLOYEE_NAME = "Rasmus"
DEFAULT_PREFERENCES = {"participation": "Tilmeld selv", "default_meal": "Dagens ret"}
PREFERENCES_ROUTE = "/employees/<int:employee_id>/preferences"
MAX_SQLITE_ID = 2**63 - 1


def connect_db():
    connection = sqlite3.connect(DB_PATH)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS daily_choices (
            employee_id INTEGER,
            date TEXT,
            meal TEXT NOT NULL,
            PRIMARY KEY (employee_id, date)
        )
    """)
    initialize_employees(connection)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS employee_preferences (
            employee_id INTEGER PRIMARY KEY,
            participation TEXT NOT NULL,
            default_meal TEXT NOT NULL
        )
    """)
    return connection


def initialize_employees(connection):
    table_info = "PRAGMA table_info(employees)"
    if any(column[1] == "active" for column in connection.execute(table_info)):
        return

    with connection:
        connection.execute("BEGIN IMMEDIATE")
        # Tjek igen under låsen, hvis et andet kald nåede at ændre tabellen.
        columns = [column[1] for column in connection.execute(table_info)]
        if "active" in columns:
            return
        if columns:
            connection.execute("ALTER TABLE employees ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
            return

        # Tabellen kan godt være tom senere. Demoen indsættes kun ved oprettelsen.
        connection.execute("""
            CREATE TABLE employees (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
        """)
        connection.execute(
            "INSERT INTO employees (id, name) VALUES (?, ?)",
            (DEMO_EMPLOYEE_ID, DEMO_EMPLOYEE_NAME),
        )


def employee_is_active(connection, employee_id):
    return connection.execute(
        "SELECT 1 FROM employees WHERE id = ? AND active = 1", (employee_id,)
    ).fetchone() is not None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/employees")
def get_employees():
    with closing(connect_db()) as connection:
        rows = connection.execute("SELECT id, name FROM employees WHERE active = 1 ORDER BY id").fetchall()

    return [{"id": employee_id, "name": name} for employee_id, name in rows]


@app.post("/employees")
def create_employee():
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        return {"error": "Navn skal være tekst og må ikke være tomt"}, 400

    with closing(connect_db()) as connection:
        result = connection.execute("INSERT INTO employees (name) VALUES (?)", (name,))
        employee_id = result.lastrowid
        connection.commit()

    return {"id": employee_id, "name": name}, 201


@app.delete("/employees/<int:employee_id>")
def remove_employee(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    with closing(connect_db()) as connection:
        result = connection.execute(
            "UPDATE employees SET active = 0 WHERE id = ? AND active = 1", (employee_id,)
        )
        if result.rowcount == 0:
            return {"error": "Medarbejderen findes ikke"}, 404
        connection.commit()

    return "", 204


def read_preferences(connection, employee_id):
    row = connection.execute("""
        SELECT preferences.participation, preferences.default_meal
        FROM employees
        LEFT JOIN employee_preferences AS preferences ON preferences.employee_id = employees.id
        WHERE employees.id = ? AND employees.active = 1
    """, (employee_id,)).fetchone()
    if row is None:
        return None
    if row[0] is None:
        return DEFAULT_PREFERENCES
    return {"participation": row[0], "default_meal": row[1]}


@app.get(PREFERENCES_ROUTE)
def get_preferences(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    with closing(connect_db()) as connection:
        preferences = read_preferences(connection, employee_id)
    if preferences is None:
        return {"error": "Medarbejderen findes ikke"}, 404
    return preferences


@app.put(PREFERENCES_ROUTE)
def save_preferences(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    data = request.get_json(silent=True)
    with closing(connect_db()) as connection, connection:
        # Hold kontrollen af aktiv status og gemningen i samme skrivetransaktion.
        connection.execute("BEGIN IMMEDIATE")
        if not employee_is_active(connection, employee_id):
            return {"error": "Medarbejderen findes ikke"}, 404

        if not isinstance(data, dict):
            return {"error": "Standardvalgene skal sendes som JSON"}, 400
        participation = data.get("participation")
        default_meal = data.get("default_meal")
        if participation not in ("Fast med", "Tilmeld selv"):
            return {"error": "Ugyldigt valg for participation"}, 400
        if default_meal not in ("Dagens ret", "Vegetar", "Pescetar"):
            return {"error": "Ugyldigt valg for default_meal"}, 400

        connection.execute("""
            INSERT INTO employee_preferences (employee_id, participation, default_meal)
            VALUES (?, ?, ?)
            ON CONFLICT (employee_id) DO UPDATE SET
                participation = excluded.participation,
                default_meal = excluded.default_meal
        """, (employee_id, participation, default_meal))

    return {"participation": participation, "default_meal": default_meal}


@app.get("/employees/<int:employee_id>/months/<month>")
def get_employee_month(employee_id, month):
    try:
        first_day = date.fromisoformat(f"{month}-01")
    except ValueError:
        return {"error": "Måneden skal være en gyldig måned i formatet YYYY-MM"}, 400
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    last_day = first_day.replace(day=monthrange(first_day.year, first_day.month)[1])
    with closing(connect_db()) as connection:
        preferences = read_preferences(connection, employee_id)
        if preferences is None:
            return {"error": "Medarbejderen findes ikke"}, 404
        saved_meals = dict(connection.execute("""
            SELECT date, meal FROM daily_choices
            WHERE employee_id = ? AND date BETWEEN ? AND ?
        """, (employee_id, first_day.isoformat(), last_day.isoformat())))

    default_meal = "Ingen frokost"
    if preferences["participation"] == "Fast med":
        default_meal = preferences["default_meal"]

    days = []
    for day in range(1, last_day.day + 1):
        current_date = first_day.replace(day=day)
        if current_date.weekday() < 5:
            date_text = current_date.isoformat()
            days.append({"date": date_text, "meal": saved_meals.get(date_text, default_meal)})
    return days


@app.get("/weeks/2026-12-07")
def get_example_week():
    with closing(connect_db()) as connection:
        row = connection.execute(
            "SELECT meal FROM daily_choices WHERE employee_id = ? AND date = ?",
            (DEMO_EMPLOYEE_ID, EXAMPLE_DATE),
        ).fetchone()

    meal = row[0] if row else "Vegetar"

    return {
        "week_start": EXAMPLE_DATE,
        "choices": [
            {"employee": DEMO_EMPLOYEE_NAME, "date": EXAMPLE_DATE, "meal": meal}
        ],
    }


@app.put("/employees/<int:employee_id>/choices/<choice_date>")
def save_daily_choice(employee_id, choice_date):
    try:
        day = date.fromisoformat(choice_date)
        if day.isoformat() != choice_date:
            raise ValueError("Datoen har forkert format")
    except ValueError:
        return {"error": "Datoen skal være en gyldig dato i formatet YYYY-MM-DD"}, 400
    if day.weekday() >= 5:
        return {"error": "Dagsvalg kan kun gemmes på hverdage"}, 400
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    data = request.get_json(silent=True)
    meal = data.get("meal") if isinstance(data, dict) else None

    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if not employee_is_active(connection, employee_id):
            return {"error": "Medarbejderen findes ikke"}, 404

        if meal not in ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost"):
            return {"error": "Ugyldigt frokostvalg"}, 400

        connection.execute("""
            INSERT INTO daily_choices (employee_id, date, meal)
            VALUES (?, ?, ?)
            ON CONFLICT (employee_id, date) DO UPDATE SET meal = excluded.meal
        """, (employee_id, choice_date, meal))

    return {"meal": meal}
