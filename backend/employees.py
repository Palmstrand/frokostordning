DEMO_EMPLOYEE_ID = 1
DEMO_EMPLOYEE_NAME = "Rasmus"
DEFAULT_PREFERENCES = {"participation": "Tilmeld selv", "default_meal": "Dagens ret"}


def employee_is_active(connection, employee_id):
    return (
        connection.execute(
            "SELECT 1 FROM employees WHERE id = ? AND active = 1", (employee_id,)
        ).fetchone()
        is not None
    )


def get_employees(connection):
    rows = connection.execute(
        "SELECT id, name FROM employees WHERE active = 1 ORDER BY id"
    ).fetchall()

    return [{"id": employee_id, "name": name} for employee_id, name in rows]


def clean_name(name):
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        raise ValueError("Navn skal være tekst og må ikke være tomt")
    return name


def create_employee(connection, name):
    result = connection.execute("INSERT INTO employees (name) VALUES (?)", (name,))
    return {"id": result.lastrowid, "name": name}


def remove_employee(connection, employee_id):
    connection.execute("UPDATE employees SET active = 0 WHERE id = ?", (employee_id,))


def read_preferences(connection, employee_id):
    row = connection.execute(
        """
        SELECT preferences.participation, preferences.default_meal
        FROM employees
        LEFT JOIN employee_preferences AS preferences ON preferences.employee_id = employees.id
        WHERE employees.id = ? AND employees.active = 1
    """,
        (employee_id,),
    ).fetchone()
    if row is None:
        return None
    if row[0] is None:
        return DEFAULT_PREFERENCES
    return {"participation": row[0], "default_meal": row[1]}


def validate_preferences(data):
    if not isinstance(data, dict):
        raise TypeError("Standardvalgene skal sendes som JSON")
    participation = data.get("participation")
    default_meal = data.get("default_meal")
    if participation not in ("Fast med", "Tilmeld selv"):
        raise ValueError("Ugyldigt valg for participation")
    if default_meal not in ("Dagens ret", "Vegetar", "Pescetar"):
        raise ValueError("Ugyldigt valg for default_meal")
    return participation, default_meal


def save_preferences(connection, employee_id, participation, default_meal):
    connection.execute(
        """
        INSERT INTO employee_preferences (employee_id, participation, default_meal)
        VALUES (?, ?, ?)
        ON CONFLICT (employee_id) DO UPDATE SET
            participation = excluded.participation,
            default_meal = excluded.default_meal
    """,
        (employee_id, participation, default_meal),
    )
    return {"participation": participation, "default_meal": default_meal}
