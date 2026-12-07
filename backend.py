import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, request

app = Flask(__name__)


DB_PATH = Path(__file__).with_name("frokostordning.sqlite3")
EXAMPLE_DATE = "2026-12-07"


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
    return connection


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/weeks/2026-12-07")
def get_example_week():
    with closing(connect_db()) as connection:
        row = connection.execute(
            "SELECT meal FROM daily_choices WHERE employee_id = ? AND date = ?",
            (1, EXAMPLE_DATE),
        ).fetchone()

    meal = row[0] if row else "Vegetar"

    return {
        "week_start": EXAMPLE_DATE,
        "choices": [
            {"employee": "Rasmus", "date": EXAMPLE_DATE, "meal": meal}
        ],
    }


@app.put("/employees/1/choices/2026-12-07")
def save_example_choice():
    data = request.get_json(silent=True)
    meal = data.get("meal") if isinstance(data, dict) else None

    if meal not in ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost"):
        return {"error": "Ugyldigt frokostvalg"}, 400

    with closing(connect_db()) as connection:
        connection.execute("""
            INSERT INTO daily_choices (employee_id, date, meal)
            VALUES (?, ?, ?)
            ON CONFLICT (employee_id, date) DO UPDATE SET meal = excluded.meal
        """, (1, EXAMPLE_DATE, meal))
        connection.commit()

    return {"meal": meal}
