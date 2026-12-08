import httpx
import streamlit as st

FLASK_URL = "http://127.0.0.1:5001"
DEMO_EMPLOYEE_ID = 1
DATE = "2026-12-07"
MEALS = ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost")
PARTICIPATION_OPTIONS = ("Fast med", "Tilmeld selv")
DEFAULT_MEALS = ("Dagens ret", "Vegetar", "Pescetar")

st.title("Frokostordning")

if st.button("Test forbindelsen til Flask"):
    try:
        response = httpx.get(f"{FLASK_URL}/health", timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Kunne ikke hente svar fra Flask. Tjek, at serveren kører på port 5001.")
    else:
        st.success(f"Flask svarer: {response.json()['status']}")


def save_meal():
    meal = st.session_state.meal
    try:
        response = httpx.put(
            f"{FLASK_URL}/employees/{DEMO_EMPLOYEE_ID}/choices/{DATE}",
            json={"meal": meal},
            timeout=3.0,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        st.session_state.meal = st.session_state.confirmed_meal
        st.session_state.meal_saved = False
    else:
        st.session_state.confirmed_meal = meal
        st.session_state.meal_saved = True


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

if employee_id != DEMO_EMPLOYEE_ID:
    st.session_state.pop("meal", None)
    st.stop()

st.write(f"{employee_names[employee_id]} · {DATE}")

if "meal" not in st.session_state:
    try:
        response = httpx.get(f"{FLASK_URL}/weeks/{DATE}", timeout=3.0)
        response.raise_for_status()
        meal = response.json()["choices"][0]["meal"]
        if meal not in MEALS:
            raise ValueError("Ukendt frokostvalg")
    except httpx.HTTPStatusError as error:
        st.error(f"Kunne ikke indlæse frokostvalget (HTTP {error.response.status_code}).")
        st.stop()
    except httpx.RequestError:
        st.error("Kunne ikke få svar fra Flask. Tjek, at serveren kører på port 5001.")
        st.stop()
    except (ValueError, KeyError, IndexError, TypeError):
        st.error("Flask returnerede et ugyldigt frokostvalg.")
        st.stop()

    st.session_state.confirmed_meal = meal
    st.session_state.meal = meal

st.selectbox("Frokostvalg", MEALS, key="meal", on_change=save_meal)

meal_saved = st.session_state.pop("meal_saved", None)
if meal_saved is True:
    st.success("Gemt")
elif meal_saved is False:
    st.error("Kunne ikke gemme frokostvalget. Det senest bekræftede valg vises igen.")
