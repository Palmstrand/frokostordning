from datetime import date
from io import BytesIO

from flask import Flask, render_template, request, send_file, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge

from . import employees, menu, orders
from .database import MAX_SQLITE_ID, open_db

app = Flask(__name__)

PREFERENCES_ROUTE = "/employees/<int:employee_id>/preferences"


def employee_not_found():
    return {"error": "Medarbejderen findes ikke"}, 404


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/docs")
def swagger_ui():
    return render_template("swagger.html")


@app.get("/openapi.yaml")
def openapi_spec():
    return send_from_directory(app.root_path, "openapi.yaml", mimetype="application/yaml")


@app.get("/menu")
@app.get("/menu/<int:slot>")
def get_menu(slot=1):
    if not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    with open_db() as connection:
        row = menu.get_menu(connection, slot)
    if row is None:
        return {"error": "Der er ingen uploadet menu"}, 404

    filename, content_type, content, rotation = row
    response = send_file(
        BytesIO(content), mimetype=content_type, download_name=filename
    )
    response.headers["X-Menu-Rotation"] = str(rotation)
    return response


@app.get("/menus")
def list_menus():
    with open_db() as connection:
        return menu.list_menus(connection)


@app.put("/menu")
@app.put("/menu/<int:slot>")
@app.post("/menus")
def save_menu(slot=1):
    append = request.method == "POST"
    if not append and not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    # Begræns også selve forespørgslen med plads til multipart-headerne.
    request.max_content_length = menu.MAX_MENU_BYTES + 64 * 1024
    size_error = {"error": "Menufilen er for stor"}, 413
    try:
        files = request.files
    except RequestEntityTooLarge:
        return size_error

    uploads = files.getlist("file")
    if len(uploads) != 1 or len(files) != 1:
        return {"error": "Upload én menufil i feltet file"}, 400

    upload = uploads[0]
    try:
        filename, content_type = menu.menu_metadata(upload.filename)
    except ValueError as error:
        return {"error": str(error)}, 400

    content = upload.read(menu.MAX_MENU_BYTES + 1)
    if len(content) > menu.MAX_MENU_BYTES:
        return size_error
    if not menu.is_valid_menu(content, content_type):
        return {"error": "Menufilen er tom eller ugyldig"}, 400

    try:
        with open_db(immediate=True) as connection:
            menu_id = menu.save_menu(
                connection, None if append else slot, filename, content_type, content
            )
    except menu.MenuLimitError as error:
        return {"error": str(error)}, 409

    if append:
        return {"id": menu_id, "filename": filename, "content_type": content_type}, 201
    return {"filename": filename, "content_type": content_type}


@app.delete("/menu/<int:slot>")
def delete_menu(slot):
    if not 1 <= slot <= MAX_SQLITE_ID:
        return {"error": "Menufilen findes ikke"}, 404
    with open_db() as connection:
        deleted = menu.delete_menu(connection, slot)
    if not deleted:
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

    with open_db() as connection:
        rotated = menu.rotate_menu(connection, slot, angle)
    if not rotated:
        return {"error": "Der er intet menubillede på den plads"}, 404
    return "", 204


@app.get("/employees")
def get_employees():
    with open_db() as connection:
        return employees.get_employees(connection)


@app.post("/employees")
def create_employee():
    data = request.get_json(silent=True)
    try:
        name = employees.clean_name(
            data.get("name") if isinstance(data, dict) else None
        )
    except ValueError as error:
        return {"error": str(error)}, 400

    with open_db(immediate=True) as connection:
        orders.finalize_due_orders(connection, orders.current_order_time())
        employee = employees.create_employee(connection, name)
    return employee, 201


@app.delete("/employees/<int:employee_id>")
def remove_employee(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return employee_not_found()

    with open_db(immediate=True) as connection:
        if not employees.employee_is_active(connection, employee_id):
            return employee_not_found()
        orders.finalize_due_orders(connection, orders.current_order_time())
        employees.remove_employee(connection, employee_id)
    return "", 204


@app.get(PREFERENCES_ROUTE)
def get_preferences(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return employee_not_found()

    with open_db() as connection:
        preferences = employees.read_preferences(connection, employee_id)
    if preferences is None:
        return employee_not_found()
    return preferences


@app.put(PREFERENCES_ROUTE)
def save_preferences(employee_id):
    if employee_id > MAX_SQLITE_ID:
        return employee_not_found()

    data = request.get_json(silent=True)
    with open_db(immediate=True) as connection:
        if not employees.employee_is_active(connection, employee_id):
            return employee_not_found()
        try:
            participation, default_meal = employees.validate_preferences(data)
        except (TypeError, ValueError) as error:
            return {"error": str(error)}, 400

        orders.finalize_due_orders(connection, orders.current_order_time())
        return employees.save_preferences(
            connection, employee_id, participation, default_meal
        )


@app.get("/employees/<int:employee_id>/months/<month>")
def get_employee_month(employee_id, month):
    try:
        first_day = date.fromisoformat(f"{month}-01")
    except ValueError:
        return {"error": "Måneden skal være en gyldig måned i formatet YYYY-MM"}, 400
    if employee_id > MAX_SQLITE_ID:
        return employee_not_found()

    with open_db(immediate=True) as connection:
        days = orders.get_employee_month(connection, employee_id, first_day)
    if days is None:
        return employee_not_found()
    return days


@app.get("/weeks/2026-12-07")
def get_example_week():
    with open_db() as connection:
        return orders.get_example_week(connection)


@app.get("/orders/weeks/<week_start>")
def get_week_orders(week_start):
    error = {"error": "Ugestart skal være en mandag i formatet YYYY-MM-DD"}, 400
    try:
        monday = date.fromisoformat(week_start)
    except ValueError:
        return error
    if monday.isoformat() != week_start or monday.weekday() != 0:
        return error

    with open_db(immediate=True) as connection:
        return orders.get_week_orders(connection, monday)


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
        return employee_not_found()

    data = request.get_json(silent=True)
    meal = data.get("meal") if isinstance(data, dict) else None

    try:
        with open_db(immediate=True) as connection:
            if not employees.employee_is_active(connection, employee_id):
                return employee_not_found()
            return orders.save_daily_choice(connection, employee_id, day, meal)
    except orders.OrderLockedError as error:
        return {"error": str(error)}, 409
    except ValueError as error:
        return {"error": str(error)}, 400
