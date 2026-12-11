import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .employees import DEMO_EMPLOYEE_ID, DEMO_EMPLOYEE_NAME
from .orders import current_order_time, first_order_day

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if (PROJECT_ROOT / "pyproject.toml").is_file():
    DEFAULT_DB_PATH = PROJECT_ROOT / "frokostordning.sqlite3"
else:
    DEFAULT_DB_PATH = Path.home() / ".frokostordning" / "frokostordning.sqlite3"

DB_PATH = Path(os.environ.get("FROKOST_DB_PATH", DEFAULT_DB_PATH)).expanduser()
MAX_SQLITE_ID = 2**63 - 1


def connect_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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
    initialize_order_history(connection)
    initialize_menus(connection)
    return connection


def initialize_menus(connection):
    table_sql = "SELECT sql FROM sqlite_master WHERE name = 'menu' AND type = 'table'"
    schema = connection.execute(table_sql).fetchone()
    if schema and "AUTOINCREMENT" in schema[0].upper():
        return

    with connection:
        connection.execute("BEGIN IMMEDIATE")
        schema = connection.execute(table_sql).fetchone()
        if schema and "AUTOINCREMENT" in schema[0].upper():
            return
        if schema:
            connection.execute("ALTER TABLE menu RENAME TO previous_menu")

        connection.execute("""
            CREATE TABLE menu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                content_type TEXT NOT NULL,
                content BLOB NOT NULL,
                rotation INTEGER NOT NULL DEFAULT 0
            )
        """)
        if schema:
            columns = [
                column[1]
                for column in connection.execute("PRAGMA table_info(previous_menu)")
            ]
            rotation = "rotation" if "rotation" in columns else "0"
            connection.execute(f"""
                INSERT INTO menu (id, filename, content_type, content, rotation)
                SELECT id, filename, content_type, content, {rotation} FROM previous_menu
            """)
            connection.execute("DROP TABLE previous_menu")


def initialize_order_history(connection):
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS order_history (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            start_date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS final_orders (
            date TEXT PRIMARY KEY
        );
        CREATE TABLE IF NOT EXISTS final_order_choices (
            date TEXT NOT NULL,
            employee_id INTEGER NOT NULL,
            employee_name TEXT NOT NULL,
            meal TEXT NOT NULL,
            PRIMARY KEY (date, employee_id)
        );
    """)
    if connection.execute("SELECT 1 FROM order_history WHERE id = 1").fetchone():
        return

    with connection:
        connection.execute("BEGIN IMMEDIATE")
        start = first_order_day(current_order_time())
        connection.execute(
            "INSERT INTO order_history (id, start_date) VALUES (1, ?) ON CONFLICT (id) DO NOTHING",
            (start.isoformat(),),
        )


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
            connection.execute(
                "ALTER TABLE employees ADD COLUMN active INTEGER NOT NULL DEFAULT 1"
            )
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


@contextmanager
def open_db(*, immediate=False):
    with closing(connect_db()) as connection, connection:
        if immediate:
            connection.execute("BEGIN IMMEDIATE")
        yield connection
