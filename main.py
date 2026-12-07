import httpx
import streamlit as st

st.title("Frokostordning")

if st.button("Test forbindelsen til Flask"):
    try:
        response = httpx.get("http://127.0.0.1:5001/health", timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Kunne ikke hente svar fra Flask. Tjek, at serveren kører på port 5001.")
    else:
        st.success(f"Flask svarer: {response.json()['status']}")


FLASK_URL = "http://127.0.0.1:5001"
DATE = "2026-12-07"
MEALS = ("Dagens ret", "Vegetar", "Pescetar", "Ingen frokost")


def save_meal():
    meal = st.session_state.meal
    try:
        response = httpx.put(
            f"{FLASK_URL}/employees/1/choices/{DATE}",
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


st.write(f"Rasmus · {DATE}")

if "confirmed_meal" not in st.session_state:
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
