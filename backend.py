import re
import sqlite3
from calendar import monthrange
from contextlib import closing
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, request, send_file
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)


DB_PATH = Path(__file__).with_name("frokostordning.sqlite3")
EXAMPLE_DATE = "2026-12-07"
DEMO_EMPLOYEE_ID = 1
DEMO_EMPLOYEE_NAME = "Rasmus"
DEFAULT_PREFERENCES = {"participation": "Tilmeld selv", "default_meal": "Dagens ret"}
PREFERENCES_ROUTE = "/employees/<int:employee_id>/preferences"
MAX_SQLITE_ID = 2**63 - 1
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
MAX_MENU_BYTES = 5 * 1024 * 1024
MAX_MENU_IMAGES = 4
MENU_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf"}


def is_order_locked(day, now=None):
    if now is None:
        now = datetime.now(COPENHAGEN)
    elif now.utcoffset() is None:
        raise ValueError("Tidspunktet skal have en tidszone")

    local_now = now.astimezone(COPENHAGEN)
    if day <= local_now.date():
        return True

    deadline = datetime.combine(day - timedelta(days=1), time(14), tzinfo=COPENHAGEN)
    return local_now >= deadline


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
            columns = [column[1] for column in connection.execute("PRAGMA table_info(menu)")]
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
        now = datetime.now(COPENHAGEN)
        start = now.date()
        # Historikken begynder ved den første hverdag, der stadig kan bestilles til.
        while start.weekday() >= 5 or is_order_locked(start, now):
            start += timedelta(days=1)
        connection.execute(
            "INSERT INTO order_history (id, start_date) VALUES (1, ?) ON CONFLICT (id) DO NOTHING",
            (start.isoformat(),),
        )


def resolve_meal(saved_meal, participation, default_meal):
    if saved_meal is not None:
        return saved_meal
    if participation is None:
        participation = DEFAULT_PREFERENCES["participation"]
        default_meal = DEFAULT_PREFERENCES["default_meal"]
    if participation == "Fast med":
        return default_meal
    return "Ingen frokost"


def save_final_order(connection, day):
    employees = connection.execute("""
        SELECT employees.id, employees.name, daily_choices.meal,
               employee_preferences.participation, employee_preferences.default_meal
        FROM employees
        LEFT JOIN daily_choices ON daily_choices.employee_id = employees.id
            AND daily_choices.date = ?
        LEFT JOIN employee_preferences ON employee_preferences.employee_id = employees.id
        WHERE employees.active = 1
    """, (day,)).fetchall()

    # Datoen markerer også en færdig bestilling på dage, hvor ingen bestiller frokost.
    connection.execute("INSERT INTO final_orders (date) VALUES (?)", (day,))
    for employee_id, name, saved_meal, participation, default_meal in employees:
        meal = resolve_meal(saved_meal, participation, default_meal)
        if meal != "Ingen frokost":
            connection.execute("""
                INSERT INTO final_order_choices (date, employee_id, employee_name, meal)
                VALUES (?, ?, ?, ?)
            """, (day, employee_id, name, meal))


def finalize_due_orders(connection, now, first_day=None, last_day=None):
    start_text = connection.execute("SELECT start_date FROM order_history WHERE id = 1").fetchone()[0]
    start = date.fromisoformat(start_text)
    first_day = max(start, first_day or start)
    tomorrow = now.date() + timedelta(days=1)
    last_day = min(tomorrow, last_day or tomorrow)
    saved_days = {row[0] for row in connection.execute(
        "SELECT date FROM final_orders WHERE date BETWEEN ? AND ?",
        (first_day.isoformat(), last_day.isoformat()),
    )}

    for ordinal in range(first_day.toordinal(), last_day.toordinal() + 1):
        day = date.fromordinal(ordinal)
        day_text = day.isoformat()
        if day.weekday() < 5 and day_text not in saved_days and is_order_locked(day, now):
            save_final_order(connection, day_text)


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


@app.get("/menu")
@app.get("/menu/<int:slot>")
def get_menu(slot=1):
    if not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    with closing(connect_db()) as connection:
        row = connection.execute(
            "SELECT filename, content_type, content, rotation FROM menu WHERE id = ?", (slot,)
        ).fetchone()
    if row is None:
        return {"error": "Der er ingen uploadet menu"}, 404

    filename, content_type, content, rotation = row
    response = send_file(BytesIO(content), mimetype=content_type, download_name=filename)
    response.headers["X-Menu-Rotation"] = str(rotation)
    return response


@app.get("/menus")
def list_menus():
    with closing(connect_db()) as connection:
        rows = connection.execute("SELECT id, content_type FROM menu ORDER BY id").fetchall()
    return [{"id": menu_id, "content_type": content_type} for menu_id, content_type in rows]


def is_valid_menu(content, content_type):
    if content_type == "image/jpeg":
        try:
            with Image.open(BytesIO(content), formats=["JPEG"]) as image:
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            return False
        return True
    return re.match(rb"%PDF-[12]\.[0-9][\r\n]", content) is not None and content.rstrip().endswith(b"%%EOF")


@app.put("/menu")
@app.put("/menu/<int:slot>")
@app.post("/menus")
def save_menu(slot=1):
    append = request.method == "POST"
    if not append and not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    # Begræns også selve forespørgslen med plads til multipart-headerne.
    request.max_content_length = MAX_MENU_BYTES + 64 * 1024
    size_error = {"error": "Menufilen er for stor"}, 413
    try:
        files = request.files
    except RequestEntityTooLarge:
        return size_error

    uploads = files.getlist("file")
    if len(uploads) != 1 or len(files) != 1:
        return {"error": "Upload én menufil i feltet file"}, 400

    upload = uploads[0]
    filename = Path((upload.filename or "").replace("\\", "/")).name
    content_type = MENU_TYPES.get(Path(filename).suffix.lower())
    if content_type is None or any(ord(char) < 32 or ord(char) == 127 for char in filename):
        return {"error": "Menuen skal være en JPEG- eller PDF-fil"}, 400

    content = upload.read(MAX_MENU_BYTES + 1)
    if len(content) > MAX_MENU_BYTES:
        return size_error
    if not is_valid_menu(content, content_type):
        return {"error": "Menufilen er tom eller ugyldig"}, 400

    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        current = None if append else connection.execute(
            "SELECT content_type FROM menu WHERE id = ?", (slot,)
        ).fetchone()
        if current is None or current[0] != content_type:
            count = connection.execute(
                "SELECT COUNT(*) FROM menu WHERE content_type = ?", (content_type,)
            ).fetchone()[0]
            if count >= MAX_MENU_IMAGES:
                message = "Du kan højst tilføje 4 billeder. Slet et billede for at tilføje et nyt."
                if content_type == "application/pdf":
                    message = "Du kan højst tilføje 4 PDF-filer."
                return {"error": message}, 409

        if append:
            result = connection.execute(
                "INSERT INTO menu (filename, content_type, content) VALUES (?, ?, ?)",
                (filename, content_type, content),
            )
            menu_id = result.lastrowid
        else:
            connection.execute("""
                INSERT INTO menu (id, filename, content_type, content)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET filename = excluded.filename,
                    content_type = excluded.content_type, content = excluded.content, rotation = 0
            """, (slot, filename, content_type, content))

    if append:
        return {"id": menu_id, "filename": filename, "content_type": content_type}, 201
    return {"filename": filename, "content_type": content_type}


@app.delete("/menu/<int:slot>")
def delete_menu(slot):
    if not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    with closing(connect_db()) as connection, connection:
        result = connection.execute("DELETE FROM menu WHERE id = ?", (slot,))
        if result.rowcount == 0:
            return {"error": "Menufilen findes ikke"}, 404
    return "", 204


@app.patch("/menu/<int:slot>")
def rotate_menu(slot):
    if not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404

    data = request.get_json(silent=True)
    angle = data.get("angle") if isinstance(data, dict) else None
    if type(angle) is not int or angle not in (-90, 90):
        return {"error": "Vælg en rotation på 90 grader"}, 400

    with closing(connect_db()) as connection, connection:
        result = connection.execute("""
            UPDATE menu SET rotation = (rotation + ? + 360) % 360
            WHERE id = ? AND content_type = 'image/jpeg'
        """, (angle, slot))
        if result.rowcount == 0:
            return {"error": "Der er intet menubillede på den plads"}, 404
    return "", 204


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

    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        finalize_due_orders(connection, datetime.now(COPENHAGEN))
        result = connection.execute("INSERT INTO employees (name) VALUES (?)", (name,))
        employee_id = result.lastrowid

    return {"id": employee_id, "name": name}, 201


@app.delete("/employees/<int:employee_id>")
def remove_employee(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return {"error": "Medarbejderen findes ikke"}, 404

    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if not employee_is_active(connection, employee_id):
            return {"error": "Medarbejderen findes ikke"}, 404
        finalize_due_orders(connection, datetime.now(COPENHAGEN))
        connection.execute("UPDATE employees SET active = 0 WHERE id = ?", (employee_id,))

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

        finalize_due_orders(connection, datetime.now(COPENHAGEN))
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
    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        preferences = read_preferences(connection, employee_id)
        if preferences is None:
            return {"error": "Medarbejderen findes ikke"}, 404

        now = datetime.now(COPENHAGEN)
        finalize_due_orders(connection, now, first_day, last_day)
        final_meals = dict(connection.execute("""
            SELECT final_orders.date, COALESCE(final_order_choices.meal, 'Ingen frokost')
            FROM final_orders
            LEFT JOIN final_order_choices ON final_order_choices.date = final_orders.date
                AND final_order_choices.employee_id = ?
            WHERE final_orders.date BETWEEN ? AND ?
        """, (employee_id, first_day.isoformat(), last_day.isoformat())))
        saved_meals = dict(connection.execute("""
            SELECT date, meal FROM daily_choices
            WHERE employee_id = ? AND date BETWEEN ? AND ?
        """, (employee_id, first_day.isoformat(), last_day.isoformat())))

    days = []
    for day in range(1, last_day.day + 1):
        current_date = first_day.replace(day=day)
        if current_date.weekday() < 5:
            date_text = current_date.isoformat()
            locked = date_text in final_meals or is_order_locked(current_date, now)
            if locked:
                # Før historikstart kan kun gamle, udtrykkeligt gemte valg vises.
                meal = final_meals.get(date_text, saved_meals.get(date_text))
            else:
                meal = resolve_meal(
                    saved_meals.get(date_text), preferences["participation"], preferences["default_meal"]
                )
            days.append({"date": date_text, "meal": meal, "locked": locked})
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


@app.get("/orders/weeks/<week_start>")
def get_week_orders(week_start):
    try:
        monday = date.fromisoformat(week_start)
    except ValueError:
        return {"error": "Ugestart skal være en mandag i formatet YYYY-MM-DD"}, 400
    if monday.isoformat() != week_start or monday.weekday() != 0:
        return {"error": "Ugestart skal være en mandag i formatet YYYY-MM-DD"}, 400

    weekdays = [monday + timedelta(days=offset) for offset in range(5)]
    period = (week_start, weekdays[-1].isoformat())
    names = {}
    days = []
    meals_by_date = {}

    with closing(connect_db()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        now = datetime.now(COPENHAGEN)
        finalize_due_orders(connection, now, monday, weekdays[-1])
        active_employees = connection.execute("""
            SELECT employees.id, employees.name,
                   employee_preferences.participation, employee_preferences.default_meal
            FROM employees
            LEFT JOIN employee_preferences ON employee_preferences.employee_id = employees.id
            WHERE employees.active = 1
        """).fetchall()

        final_orders = {}
        for day, employee_id, name, meal in connection.execute("""
            SELECT final_orders.date, final_order_choices.employee_id,
                   final_order_choices.employee_name, final_order_choices.meal
            FROM final_orders
            LEFT JOIN final_order_choices ON final_order_choices.date = final_orders.date
            WHERE final_orders.date BETWEEN ? AND ?
        """, period):
            order = final_orders.setdefault(day, {})
            if employee_id is not None:
                order[employee_id] = (name, meal)

        saved_choices = {}
        for day, employee_id, name, meal in connection.execute("""
            SELECT daily_choices.date, employees.id, employees.name, daily_choices.meal
            FROM daily_choices
            JOIN employees ON employees.id = daily_choices.employee_id
            WHERE daily_choices.date BETWEEN ? AND ?
        """, period):
            saved_choices.setdefault(day, {})[employee_id] = (name, meal)

    for day in weekdays:
        day_text = day.isoformat()
        final_order = final_orders.get(day_text)
        locked = final_order is not None or is_order_locked(day, now)
        history_missing = locked and final_order is None
        choices = saved_choices.get(day_text, {})
        meals = {}

        if final_order is not None:
            for employee_id, (name, meal) in final_order.items():
                names[employee_id] = name
                meals[employee_id] = meal
        elif history_missing:
            for employee_id, name, _, _ in active_employees:
                names.setdefault(employee_id, name)
            for employee_id, (name, meal) in choices.items():
                names.setdefault(employee_id, name)
                meals[employee_id] = meal
        else:
            for employee_id, name, participation, default_meal in active_employees:
                names.setdefault(employee_id, name)
                _, saved_meal = choices.get(employee_id, (None, None))
                meals[employee_id] = resolve_meal(saved_meal, participation, default_meal)

        portions = {"Dagens ret": 0, "Vegetar": 0, "Pescetar": 0}
        for meal in meals.values():
            if meal in portions:
                portions[meal] += 1
        days.append({"date": day_text, "locked": locked, "history_missing": history_missing, "portions": portions})
        meals_by_date[day_text] = meals

    return {
        "week_start": week_start,
        "days": days,
        "employees": [
            {
                "id": employee_id,
                "name": name,
                "meals": {
                    day: meals.get(employee_id, "Ingen frokost" if day in final_orders else None)
                    for day, meals in meals_by_date.items()
                },
            }
            for employee_id, name in sorted(names.items())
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

        if is_order_locked(day):
            return {"error": "Bestillingsfristen er udløbet"}, 409

        connection.execute("""
            INSERT INTO daily_choices (employee_id, date, meal)
            VALUES (?, ?, ?)
            ON CONFLICT (employee_id, date) DO UPDATE SET meal = excluded.meal
        """, (employee_id, choice_date, meal))

    return {"meal": meal}
