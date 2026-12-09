from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import streamlit as st

FLASK_URL = "http://127.0.0.1:5001"
MEALS = ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost")
PARTICIPATION_OPTIONS = ("Fast med", "Tilmeld selv")
DEFAULT_MEALS = ("Dagens ret", "Vegetar", "Pescetar")
MAX_MONTH_OFFSET = 3

st.title("Frokostordning")

if st.button("Test forbindelsen til Flask"):
    try:
        response = httpx.get(f"{FLASK_URL}/health", timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Kunne ikke hente svar fra Flask. Tjek, at serveren kører på port 5001.")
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
        if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 409:
            message = "Bestillingsfristen er udløbet"
        else:
            message = f"Kunne ikke gemme frokostvalget for {choice_date}."
    else:
        message = None
    st.session_state.meal_feedback = (employee_id, choice_date, message)


def show_preferences(employee_id):
    st.subheader("Standardvalg")
    url = f"{FLASK_URL}/employees/{employee_id}/preferences"

    if st.session_state.get("preferences_employee_id") != employee_id:
        try:
            response = httpx.get(url, timeout=3.0)
            response.raise_for_status()
            preferences = response.json()
            participation = preferences["participation"]
            default_meal = preferences["default_meal"]
            if participation not in PARTICIPATION_OPTIONS or default_meal not in DEFAULT_MEALS:
                raise ValueError("Ukendte standardvalg")
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            st.session_state.pop("preferences_employee_id", None)
            st.error("Kunne ikke indlæse standardvalg.")
            return

        st.session_state.preferences_participation = participation
        st.session_state.preferences_default_meal = default_meal
        st.session_state.preferences_employee_id = employee_id

    with st.form(f"preferences_{employee_id}"):
        participation = st.selectbox("Deltagelse", PARTICIPATION_OPTIONS, key="preferences_participation")
        default_meal = st.selectbox("Standardportion", DEFAULT_MEALS, key="preferences_default_meal")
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
        response = httpx.post(f"{FLASK_URL}/employees", json={"name": name.strip()}, timeout=3.0)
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
        st.button("Forrige måned", on_click=change_month, args=(-1,), disabled=offset == 0)
        st.button("Næste måned", on_click=change_month, args=(1,), disabled=offset == MAX_MONTH_OFFSET)

    feedback = st.session_state.pop("meal_feedback", None)
    if feedback is not None:
        saved_employee, saved_date, error_message = feedback
        if saved_employee == employee_id and saved_date.startswith(f"{month}-"):
            if error_message is None:
                st.success("Gemt")
            else:
                st.error(error_message)

    try:
        response = httpx.get(f"{FLASK_URL}/employees/{employee_id}/months/{month}", timeout=3.0)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise ValueError("Ugyldigt månedsskema")
        choices = [(row["date"], row["meal"], row["locked"]) for row in rows]
        if any(
            not isinstance(day, str) or not isinstance(locked, bool)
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
            with meal_column, st.container(horizontal=True, gap="xsmall", vertical_alignment="center"):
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
            key=key,
            label_visibility="collapsed",
            on_change=save_meal,
            args=(employee_id, choice_date, key, meal),
        )


st.subheader("Medarbejdere")

if st.session_state.pop("employee_added", False):
    st.success("Medarbejderen er tilføjet.")

removed_name = st.session_state.pop("removed_employee_name", None)
if removed_name is not None:
    st.session_state.employee_id = None
    st.success(f"{removed_name} er fjernet.")

employee_id = None
try:
    response = httpx.get(f"{FLASK_URL}/employees", timeout=3.0)
    response.raise_for_status()
    employee_names = {employee["id"]: employee["name"] for employee in response.json()}
except (httpx.HTTPError, ValueError, KeyError, TypeError):
    st.error("Kunne ikke hente medarbejderlisten fra Flask.")
else:
    if employee_names:
        employee_id = st.selectbox(
            "Medarbejder",
            list(employee_names),
            index=None,
            placeholder="Vælg en medarbejder",
            format_func=lambda employee_id: employee_names[employee_id],
            key="employee_id",
        )
    else:
        st.info("Ingen medarbejdere")

with st.container(horizontal=True, gap="xsmall"):
    if st.button("Tilføj medarbejder"):
        st.session_state.show_employee_form = not st.session_state.get("show_employee_form", False)
    if st.button("Fjern medarbejder", key=f"remove_{employee_id}", disabled=employee_id is None):
        st.session_state.remove_employee_id = employee_id

if st.session_state.get("show_employee_form"):
    show_employee_creation()

if st.session_state.get("remove_employee_id") != employee_id:
    st.session_state.pop("remove_employee_id", None)

if employee_id is None:
    st.session_state.pop("preferences_employee_id", None)
else:
    show_employee_removal(employee_id, employee_names[employee_id])
    show_preferences(employee_id)
    show_month_schedule(employee_id)
