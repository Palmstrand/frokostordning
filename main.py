import os
from datetime import datetime, timedelta
from html import escape
from io import BytesIO
from zoneinfo import ZoneInfo

import httpx
import streamlit as st
from PIL import Image, ImageOps
from werkzeug.http import parse_options_header

from backend.orders import employee_orders_csv, portion_orders_csv

FLASK_URL = os.environ.get("FROKOST_API_URL", "http://127.0.0.1:5001")
MEALS = ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost")
MEAL_LABELS = {
    "Dagens ret": "🔵 Dagens ret",
    "Vegetar": "🟢 Vegetar",
    "Pescetar": "🟣 Pescetar",
    "Ingen frokost": "🔴 Ingen frokost",
}
PARTICIPATION_OPTIONS = ("Fast med", "Tilmeld selv")
DEFAULT_MEALS = ("Dagens ret", "Vegetar", "Pescetar")
MAX_MONTH_OFFSET = 3
MAX_MENU_IMAGES = 4
MENU_IMAGE_LIMIT_MESSAGE = (
    "Du kan højst tilføje 4 billeder. Slet et billede for at tilføje et nyt."
)

st.title("Frokostordning")

with st.bottom:
    if st.button("Test forbindelsen til Flask"):
        try:
            response = httpx.get(f"{FLASK_URL}/health", timeout=3.0)
            response.raise_for_status()
        except httpx.HTTPError:
            st.error(
                f"Kunne ikke hente svar fra Flask. Tjek, at serveren kører på {FLASK_URL}."
            )
        else:
            st.success(f"Flask svarer: {response.json()['status']}")


def save_meal(employee_id, choice_date, key, confirmed_meal):
    meal = st.session_state[key]
    try:
        response = httpx.put(
            f"{FLASK_URL}/employees/{employee_id}/choices/{choice_date}",
            json={"meal": meal},
            timeout=3.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        st.session_state[key] = confirmed_meal
        if (
            isinstance(error, httpx.HTTPStatusError)
            and error.response.status_code == 409
        ):
            message = "Bestillingsfristen er udløbet"
        else:
            message = f"Kunne ikke gemme frokostvalget for {choice_date}."
    else:
        message = None
    st.session_state.meal_feedback = (employee_id, choice_date, message)


def show_preferences(employee_id):
    st.subheader("Standardvalg")
    url = f"{FLASK_URL}/employees/{employee_id}/preferences"

    if (
        st.session_state.get("preferences_employee_id") != employee_id
        or "preferences_participation" not in st.session_state
        or "preferences_default_meal" not in st.session_state
    ):
        try:
            response = httpx.get(url, timeout=3.0)
            response.raise_for_status()
            preferences = response.json()
            participation = preferences["participation"]
            default_meal = preferences["default_meal"]
            if (
                participation not in PARTICIPATION_OPTIONS
                or default_meal not in DEFAULT_MEALS
            ):
                raise ValueError("Ukendte standardvalg")
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            st.session_state.pop("preferences_employee_id", None)
            st.error("Kunne ikke indlæse standardvalg.")
            return

        st.session_state.preferences_participation = participation
        st.session_state.preferences_default_meal = default_meal
        st.session_state.preferences_employee_id = employee_id

    with st.form(f"preferences_{employee_id}"):
        participation = st.selectbox(
            "Deltagelse", PARTICIPATION_OPTIONS, key="preferences_participation"
        )
        default_meal = st.selectbox(
            "Standardportion", DEFAULT_MEALS, key="preferences_default_meal"
        )
        submitted = st.form_submit_button("Gem standardvalg")

    if submitted:
        try:
            response = httpx.put(
                url,
                json={"participation": participation, "default_meal": default_meal},
                timeout=3.0,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            st.error("Kunne ikke gemme standardvalg. Prøv igen.")
        else:
            st.success("Gemt")


def show_employee_creation():
    st.markdown("#### Tilføj medarbejder")
    with st.form("new_employee", clear_on_submit=True):
        name = st.text_input("Navn")
        submitted = st.form_submit_button("Gem medarbejder")

    if not submitted:
        return
    if not name.strip():
        st.error("Skriv et navn.")
        return

    try:
        response = httpx.post(
            f"{FLASK_URL}/employees", json={"name": name.strip()}, timeout=3.0
        )
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Kunne ikke tilføje medarbejderen.")
    else:
        st.session_state.employee_added = True
        st.rerun()


def show_employee_removal(employee_id, name):
    if st.session_state.get("remove_employee_id") != employee_id:
        return

    st.warning(f"Vil du fjerne {name}?")
    if st.button("Annullér", key=f"cancel_remove_{employee_id}"):
        st.session_state.pop("remove_employee_id")
        st.rerun()

    if st.button("Bekræft fjernelse", key=f"confirm_remove_{employee_id}"):
        try:
            response = httpx.delete(f"{FLASK_URL}/employees/{employee_id}", timeout=3.0)
        except httpx.HTTPError:
            st.error("Kunne ikke fjerne medarbejderen.")
            return

        if response.status_code != 204:
            st.error("Kunne ikke fjerne medarbejderen.")
            return

        st.session_state.pop("remove_employee_id")
        st.session_state.removed_employee_name = name
        st.rerun()


def change_month(step):
    offset = st.session_state.month_offset + step
    st.session_state.month_offset = max(0, min(offset, MAX_MONTH_OFFSET))


def show_month_schedule(employee_id):
    st.subheader("Månedsskema")
    if "month_offset" not in st.session_state:
        st.session_state.month_offset = 0

    offset = st.session_state.month_offset
    browser_timezone = st.context.timezone
    today = datetime.now(ZoneInfo(browser_timezone) if browser_timezone else None)
    years, month_index = divmod(today.month - 1 + offset, 12)
    month = f"{today.year + years:04d}-{month_index + 1:02d}"
    st.write(month)

    with st.container(horizontal=True, gap="xsmall"):
        st.button(
            "Forrige måned", on_click=change_month, args=(-1,), disabled=offset == 0
        )
        st.button(
            "Næste måned",
            on_click=change_month,
            args=(1,),
            disabled=offset == MAX_MONTH_OFFSET,
        )

    feedback = st.session_state.pop("meal_feedback", None)
    if feedback is not None:
        saved_employee, saved_date, error_message = feedback
        if saved_employee == employee_id and saved_date.startswith(f"{month}-"):
            if error_message is None:
                st.success("Gemt")
            else:
                st.error(error_message)

    try:
        response = httpx.get(
            f"{FLASK_URL}/employees/{employee_id}/months/{month}", timeout=3.0
        )
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise TypeError("Ugyldigt månedsskema")
        choices = [(row["date"], row["meal"], row["locked"]) for row in rows]
        if any(
            not isinstance(day, str)
            or not isinstance(locked, bool)
            or (meal not in MEALS and not (locked and meal is None))
            for day, meal, locked in choices
        ):
            raise ValueError("Ugyldigt dagsvalg i månedsskemaet")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        st.error("Kunne ikke hente månedsskemaet.")
        return

    for choice_date, meal, locked in choices:
        date_column, meal_column = st.columns([1, 2], vertical_alignment="center")
        date_column.write(choice_date)
        if locked:
            with (
                meal_column,
                st.container(
                    horizontal=True, gap="xsmall", vertical_alignment="center"
                ),
            ):
                st.write("Historik mangler" if meal is None else meal)
                st.caption("Låst")
            continue

        key = f"meal_{employee_id}_{choice_date}"
        # Flask kan have beregnet et nyt valg efter en ændring af standardportionen.
        if st.session_state.get(key) != meal:
            st.session_state[key] = meal

        meal_column.selectbox(
            f"Frokostvalg for {choice_date}",
            MEALS,
            format_func=lambda meal: MEAL_LABELS[meal],
            key=key,
            label_visibility="collapsed",
            on_change=save_meal,
            args=(employee_id, choice_date, key, meal),
        )


def show_week_orders():
    st.subheader("Ugens bestillinger")
    today = datetime.now(ZoneInfo("Europe/Copenhagen")).date()
    selected_date = st.date_input(
        "Dato i ugen", value=today, format="DD-MM-YYYY", key="order_week_date"
    )
    monday = selected_date - timedelta(days=selected_date.weekday())
    friday = monday + timedelta(days=4)
    st.write(f"{monday.isoformat()} – {friday.isoformat()}")

    try:
        response = httpx.get(
            f"{FLASK_URL}/orders/weeks/{monday.isoformat()}", timeout=3.0
        )
        response.raise_for_status()
        week = response.json()
        day_rows = week["days"]
        days = [day["date"] for day in day_rows]
        if days != [
            (monday + timedelta(days=offset)).isoformat() for offset in range(5)
        ]:
            raise ValueError("Ugyldig ugeoversigt")

        missing_days = {day["date"] for day in day_rows if day["history_missing"]}
        headings = {day: f"{day} *" if day in missing_days else day for day in days}
        employees = []
        employee_csv = employee_orders_csv(days, week["employees"])
        for employee in week["employees"]:
            name = employee["name"]
            meals = [employee["meals"].get(day) for day in days]

            row = {"Medarbejder": name}
            for day, meal in zip(days, meals):
                if meal is None:
                    meal = "Historik mangler" if day in missing_days else "Intet valg"
                row[headings[day]] = meal
            employees.append(row)

        portions = [
            {
                "Portion": meal,
                **{headings[day["date"]]: day["portions"][meal] for day in day_rows},
            }
            for meal in DEFAULT_MEALS
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        st.error("Kunne ikke hente ugens bestillinger.")
        return

    if missing_days:
        st.warning(
            "Datoer markeret med (*) mangler historik. Portionstallene for de datoer kan være ufuldstændige."
        )

    st.markdown("**Portioner pr. dag**")
    st.dataframe(portions, hide_index=True)

    st.download_button(
        "Download CSV med portionstal",
        data=portion_orders_csv(headings.values(), portions),
        file_name=f"portionstal-{monday.isoformat()}.csv",
        mime="text/csv",
        on_click="ignore",
    )

    if employees:
        st.dataframe(employees, hide_index=True)
    else:
        st.info("Ingen medarbejdere på ugens bestillinger.")

    st.download_button(
        "Download CSV",
        data=employee_csv,
        file_name=f"bestillingsoversigt-{monday.isoformat()}.csv",
        mime="text/csv",
        on_click="ignore",
    )


def rotate_menu_image(slot, angle):
    try:
        response = httpx.patch(
            f"{FLASK_URL}/menu/{slot}", json={"angle": angle}, timeout=3.0
        )
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Kunne ikke dreje menubilledet.")
    else:
        st.rerun()


def show_menu_file(slot, menu, number):
    label = (
        f"Billede {number}"
        if menu.headers.get("Content-Type") == "image/jpeg"
        else f"PDF {number}"
    )
    st.markdown(f"**{label}**")
    if menu.headers.get("Content-Type") == "image/jpeg":
        try:
            angle = int(menu.headers.get("X-Menu-Rotation", "0"))
            with Image.open(BytesIO(menu.content), formats=["JPEG"]) as image:
                oriented = ImageOps.exif_transpose(image)
                st.image(oriented.rotate(-angle, expand=True), output_format="JPEG")
        except (OSError, ValueError):
            st.error("Kunne ikke vise menubilledet.")
        else:
            with st.container(horizontal=True, gap="xsmall"):
                if st.button("Drej til venstre", key=f"rotate_left_{slot}"):
                    rotate_menu_image(slot, -90)
                if st.button("Drej til højre", key=f"rotate_right_{slot}"):
                    rotate_menu_image(slot, 90)
    elif menu.headers.get("Content-Type") == "application/pdf":
        _, disposition = parse_options_header(
            menu.headers.get("Content-Disposition", "")
        )
        st.download_button(
            "Hent menu som PDF",
            data=menu.content,
            file_name=disposition.get("filename", "menu.pdf"),
            mime="application/pdf",
            on_click="ignore",
            key=f"menu_pdf_{slot}",
        )
    else:
        st.error("Kunne ikke vise menuen.")

    if st.button(f"Slet {label.lower()}", key=f"delete_menu_{slot}"):
        st.session_state.menu_to_delete = slot
    if st.session_state.get("menu_to_delete") != slot:
        return

    st.warning(f"Vil du slette {label.lower()}?")
    if st.button("Annullér sletning", key=f"cancel_menu_delete_{slot}"):
        st.session_state.pop("menu_to_delete")
        st.rerun()
    if st.button("Bekræft sletning", key=f"confirm_menu_delete_{slot}"):
        try:
            response = httpx.delete(f"{FLASK_URL}/menu/{slot}", timeout=3.0)
            response.raise_for_status()
        except httpx.HTTPError:
            st.error("Kunne ikke slette menufilen.")
        else:
            st.session_state.pop("menu_to_delete")
            st.rerun()


def show_menu():
    st.subheader("Menu")
    if st.session_state.pop("menu_saved", False):
        st.success("Menu gemt")

    menus = []
    try:
        response = httpx.get(f"{FLASK_URL}/menus", timeout=3.0)
        response.raise_for_status()
        for entry in response.json():
            slot = entry["id"]
            menu = httpx.get(f"{FLASK_URL}/menu/{slot}", timeout=3.0)
            if menu.status_code == 404:
                continue
            menu.raise_for_status()
            menus.append((slot, menu))
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        st.error("Kunne ikke hente menuen.")
        return

    image_count = sum(
        menu.headers.get("Content-Type") == "image/jpeg" for _, menu in menus
    )
    st.write(f"{image_count} af {MAX_MENU_IMAGES} billeder")
    if menus:
        for start in range(0, len(menus), 2):
            columns = st.columns(2)
            for index, (slot, menu) in enumerate(menus[start : start + 2]):
                with columns[index]:
                    show_menu_file(slot, menu, start + index + 1)
    else:
        st.info("Der er endnu ikke uploadet en menu")

    if image_count >= MAX_MENU_IMAGES:
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.button("Upload menu", disabled=True)
            st.write(MENU_IMAGE_LIMIT_MESSAGE)
        return

    selected_file = st.file_uploader(
        "Vælg en menufil", type=("jpg", "jpeg", "pdf"), key="menu_file"
    )
    if (
        st.button("Upload menu", disabled=selected_file is None)
        and selected_file is not None
    ):
        try:
            response = httpx.post(
                f"{FLASK_URL}/menus",
                files={
                    "file": (
                        selected_file.name,
                        selected_file.getvalue(),
                        selected_file.type,
                    )
                },
                timeout=3.0,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            try:
                problem = error.response.json()
            except ValueError:
                problem = None
            message = problem.get("error") if isinstance(problem, dict) else None
            st.error(
                message
                if isinstance(message, str) and message.strip()
                else "Kunne ikke uploade menuen."
            )
        except httpx.RequestError:
            st.error("Kunne ikke uploade menuen.")
        else:
            st.session_state.menu_saved = True
            st.rerun()


def show_food_ordering():
    if st.button("Se menu"):
        st.switch_page(menu_page)

    st.subheader("Vælg medarbejder")

    if st.session_state.pop("employee_added", False):
        st.success("Medarbejderen er tilføjet.")

    removed_name = st.session_state.pop("removed_employee_name", None)
    if removed_name is not None:
        st.session_state.employee_id = None
        st.session_state.employee_picker = None
        st.success(f"{removed_name} er fjernet.")

    employee_id = None
    employee_names = {}
    try:
        response = httpx.get(f"{FLASK_URL}/employees", timeout=3.0)
        response.raise_for_status()
        employee_names = {
            employee["id"]: employee["name"] for employee in response.json()
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        st.error("Kunne ikke hente medarbejderlisten fra Flask.")
    else:
        if employee_names:
            # Gem valget under en separat nøgle, så Streamlit kan genskabe widgetten efter sideskift.
            if "employee_picker" not in st.session_state:
                st.session_state.employee_picker = st.session_state.get("employee_id")
            if st.session_state.employee_picker not in employee_names:
                st.session_state.employee_picker = None

            employee_id = st.selectbox(
                "",
                list(employee_names),
                index=None,
                placeholder="Vælg en medarbejder",
                format_func=lambda employee_id: employee_names[employee_id],
                key="employee_picker",
            )
            st.session_state.employee_id = employee_id
        else:
            st.info("Ingen medarbejdere")

    with st.container(horizontal=True, gap="xsmall"):
        if st.button("Tilføj medarbejder"):
            st.session_state.show_employee_form = not st.session_state.get(
                "show_employee_form", False
            )
        if st.button(
            "Fjern medarbejder",
            key=f"remove_{employee_id}",
            disabled=employee_id is None,
        ):
            st.session_state.remove_employee_id = employee_id

    if st.session_state.get("show_employee_form"):
        show_employee_creation()

    if st.session_state.get("remove_employee_id") != employee_id:
        st.session_state.pop("remove_employee_id", None)

    if employee_id is None:
        st.session_state.pop("preferences_employee_id", None)
    else:
        show_employee_removal(employee_id, employee_names[employee_id])
        st.html(f"""
            <h2 style="margin: 0; padding: 0.75rem 1rem; border-radius: 0.5rem;
                       background: #166534; color: white; font-size: 2.25rem;
                       font-weight: 800; line-height: 1.2; overflow-wrap: anywhere;">
                {escape(employee_names[employee_id])}
            </h2>
        """)
        show_preferences(employee_id)
        show_month_schedule(employee_id)


menu_page = st.Page(show_menu, title="Menu", url_path="menu")
navigation = st.navigation(
    [
        st.Page(show_food_ordering, title="Bestil mad", default=True),
        st.Page(show_week_orders, title="Bestillinger", url_path="bestillinger"),
        menu_page,
    ]
)
navigation.run()
