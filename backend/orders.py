import csv
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from io import StringIO
from zoneinfo import ZoneInfo

from .employees import (
    DEFAULT_PREFERENCES,
    DEMO_EMPLOYEE_ID,
    DEMO_EMPLOYEE_NAME,
    read_preferences,
)

EXAMPLE_DATE = "2026-12-07"
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
MEALS = ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost")


class OrderLockedError(Exception):
    pass


def current_order_time() -> datetime:
    return datetime.now(COPENHAGEN)


def is_order_locked(day: date, now: datetime | None = None) -> bool:
    if now is None:
        now = current_order_time()
    elif now.utcoffset() is None:
        raise ValueError("Tidspunktet skal have en tidszone")

    local_now = now.astimezone(COPENHAGEN)
    if day <= local_now.date():
        return True

    deadline = datetime.combine(day - timedelta(days=1), time(14), tzinfo=COPENHAGEN)
    return local_now >= deadline


def first_order_day(now: datetime) -> date:
    # Historikken begynder ved den første hverdag, der stadig kan bestilles til.
    start = now.date()
    while start.weekday() >= 5 or is_order_locked(start, now):
        start += timedelta(days=1)
    return start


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
    employees = connection.execute(
        """
        SELECT employees.id, employees.name, daily_choices.meal,
               employee_preferences.participation, employee_preferences.default_meal
        FROM employees
        LEFT JOIN daily_choices ON daily_choices.employee_id = employees.id
            AND daily_choices.date = ?
        LEFT JOIN employee_preferences ON employee_preferences.employee_id = employees.id
        WHERE employees.active = 1
    """,
        (day,),
    ).fetchall()

    # Datoen markerer også en færdig bestilling på dage, hvor ingen bestiller frokost.
    connection.execute("INSERT INTO final_orders (date) VALUES (?)", (day,))
    for employee_id, name, saved_meal, participation, default_meal in employees:
        meal = resolve_meal(saved_meal, participation, default_meal)
        if meal != "Ingen frokost":
            connection.execute(
                """
                INSERT INTO final_order_choices (date, employee_id, employee_name, meal)
                VALUES (?, ?, ?, ?)
            """,
                (day, employee_id, name, meal),
            )


def finalize_due_orders(connection, now, first_day=None, last_day=None):
    start_text = connection.execute(
        "SELECT start_date FROM order_history WHERE id = 1"
    ).fetchone()[0]
    start = date.fromisoformat(start_text)
    first_day = max(start, first_day or start)
    tomorrow = now.date() + timedelta(days=1)
    last_day = min(tomorrow, last_day or tomorrow)
    saved_days = {
        row[0]
        for row in connection.execute(
            "SELECT date FROM final_orders WHERE date BETWEEN ? AND ?",
            (first_day.isoformat(), last_day.isoformat()),
        )
    }

    for ordinal in range(first_day.toordinal(), last_day.toordinal() + 1):
        day = date.fromordinal(ordinal)
        day_text = day.isoformat()
        if (
            day.weekday() < 5
            and day_text not in saved_days
            and is_order_locked(day, now)
        ):
            save_final_order(connection, day_text)


def get_employee_month(connection, employee_id, first_day):
    last_day = first_day.replace(day=monthrange(first_day.year, first_day.month)[1])
    preferences = read_preferences(connection, employee_id)
    if preferences is None:
        return None

    now = current_order_time()
    finalize_due_orders(connection, now, first_day, last_day)
    final_meals = dict(
        connection.execute(
            """
        SELECT final_orders.date, COALESCE(final_order_choices.meal, 'Ingen frokost')
        FROM final_orders
        LEFT JOIN final_order_choices ON final_order_choices.date = final_orders.date
            AND final_order_choices.employee_id = ?
        WHERE final_orders.date BETWEEN ? AND ?
    """,
            (employee_id, first_day.isoformat(), last_day.isoformat()),
        )
    )
    saved_meals = dict(
        connection.execute(
            """
        SELECT date, meal FROM daily_choices
        WHERE employee_id = ? AND date BETWEEN ? AND ?
    """,
            (employee_id, first_day.isoformat(), last_day.isoformat()),
        )
    )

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
                    saved_meals.get(date_text),
                    preferences["participation"],
                    preferences["default_meal"],
                )
            days.append({"date": date_text, "meal": meal, "locked": locked})
    return days


def get_example_week(connection):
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


def get_week_orders(connection, monday):
    week_start = monday.isoformat()
    weekdays = [monday + timedelta(days=offset) for offset in range(5)]
    period = (week_start, weekdays[-1].isoformat())
    names = {}
    days = []
    meals_by_date = {}

    now = current_order_time()
    finalize_due_orders(connection, now, monday, weekdays[-1])
    active_employees = connection.execute("""
        SELECT employees.id, employees.name,
               employee_preferences.participation, employee_preferences.default_meal
        FROM employees
        LEFT JOIN employee_preferences ON employee_preferences.employee_id = employees.id
        WHERE employees.active = 1
    """).fetchall()

    final_orders = {}
    for day, employee_id, name, meal in connection.execute(
        """
        SELECT final_orders.date, final_order_choices.employee_id,
               final_order_choices.employee_name, final_order_choices.meal
        FROM final_orders
        LEFT JOIN final_order_choices ON final_order_choices.date = final_orders.date
        WHERE final_orders.date BETWEEN ? AND ?
    """,
        period,
    ):
        order = final_orders.setdefault(day, {})
        if employee_id is not None:
            order[employee_id] = (name, meal)

    saved_choices = {}
    for day, employee_id, name, meal in connection.execute(
        """
        SELECT daily_choices.date, employees.id, employees.name, daily_choices.meal
        FROM daily_choices
        JOIN employees ON employees.id = daily_choices.employee_id
        WHERE daily_choices.date BETWEEN ? AND ?
    """,
        period,
    ):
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
                meals[employee_id] = resolve_meal(
                    saved_meal, participation, default_meal
                )

        portions = {"Dagens ret": 0, "Vegetar": 0, "Pescetar": 0}
        for meal in meals.values():
            if meal in portions:
                portions[meal] += 1
        days.append(
            {
                "date": day_text,
                "locked": locked,
                "history_missing": history_missing,
                "portions": portions,
            }
        )
        meals_by_date[day_text] = meals

    return {
        "week_start": week_start,
        "days": days,
        "employees": [
            {
                "id": employee_id,
                "name": name,
                "meals": {
                    day: meals.get(
                        employee_id, "Ingen frokost" if day in final_orders else None
                    )
                    for day, meals in meals_by_date.items()
                },
            }
            for employee_id, name in sorted(names.items())
        ],
    }


def save_daily_choice(connection, employee_id, day, meal):
    if meal not in MEALS:
        raise ValueError("Ugyldigt frokostvalg")
    if is_order_locked(day):
        raise OrderLockedError("Bestillingsfristen er udløbet")

    connection.execute(
        """
        INSERT INTO daily_choices (employee_id, date, meal)
        VALUES (?, ?, ?)
        ON CONFLICT (employee_id, date) DO UPDATE SET meal = excluded.meal
    """,
        (employee_id, day.isoformat(), meal),
    )
    return {"meal": meal}


def employee_orders_csv(days, employees):
    csv_file = StringIO(newline="")
    writer = csv.writer(csv_file)
    writer.writerow(["Medarbejder", *days])
    for employee in employees:
        writer.writerow(
            [employee["name"], *(employee["meals"].get(day) for day in days)]
        )
    return csv_file.getvalue()


def portion_orders_csv(headings, portions):
    csv_file = StringIO(newline="")
    writer = csv.DictWriter(csv_file, fieldnames=["Portion", *headings])
    writer.writeheader()
    writer.writerows(portions)
    return csv_file.getvalue()
