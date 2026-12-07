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

