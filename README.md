# Frokostordning

Frokostordning er et Python-eksamensprojekt, der samler medarbejdernes frokostvalg, ugens bestillinger og menuen i én app.

## Funktioner

| Side | Funktion |
| --- | --- |
| **Bestil mad** | Vælg en medarbejder, se månedsskemaet, og ret dagsvalg frem til bestillingsfristen. Her kan du også gemme standardvalg og administrere medarbejdere. |
| **Bestillinger** | Se ugens frokostvalg og portionstal. Download begge oversigter som CSV. |
| **Menu** | Upload JPEG eller PDF. Vis, drej og slet billeder enkeltvis. Menuen kan rumme op til fire billeder og åbnes også via **Se menu** på startsiden. |

Medarbejdere kan vælge **Fast med** eller **Tilmeld selv**. På åbne dage har et gemt dagsvalg forrang. Uden et dagsvalg får medarbejdere, der er fast med, deres standardportion, mens selvtilmeldere får **Ingen frokost**. Fristen er kl. 14.00 dansk tid kalenderdagen før. Derefter låses dagen, og ordningen bruger den endelige bestilling fra historikken, når den findes.

## Kør lokalt

Du skal have [uv](https://docs.astral.sh/uv/) installeret. Projektet bruger Python 3.13. Kør kommandoerne fra projektmappen.

Start Flask og Streamlit med én kommando.

```bash
uv run frokostordning
```

Streamlit åbner en fane i din standardbrowser, når appen er klar. Du kan også åbne [http://127.0.0.1:8501](http://127.0.0.1:8501) manuelt. Stop begge servere med Ctrl+C.

Se mulighederne med `uv run frokostordning --help`. Hvis portene er optaget, kan du fx køre `uv run frokostordning --api-port 5002 --streamlit-port 8502` og åbne [http://127.0.0.1:8502](http://127.0.0.1:8502). Du kan også sætte miljøvariablerne `FROKOST_API_PORT` og `STREAMLIT_SERVER_PORT`. Flagene har forrang.

### Start serverne separat ved fejlsøgning

Start Flask i den første terminal.

```bash
uv sync
uv run python backend.py
```

Start Streamlit i en anden terminal, mens Flask kører.

```bash
uv run streamlit run main.py
```

Åbn den lokale adresse, som Streamlit viser i terminalen. Streamlit bruger Flask på `http://127.0.0.1:5001` som standard. Hvis Flask kører på en anden adresse, kan du sætte `FROKOST_API_URL`, før du starter Streamlit.

### API-dokumentation med Swagger

Når Flask kører, kan du åbne [Swagger UI](http://127.0.0.1:5001/docs) og afprøve et kald med **Try it out**. Start fx med `GET /health`. Specifikationen kan også hentes som [OpenAPI-YAML](http://127.0.0.1:5001/openapi.yaml).

Swagger UI henter sine browserfiler fra unpkg og kræver internetadgang. Kald fra dokumentationen bruger den kørende Flask-app, så gemning, upload og sletning påvirker den database, appen er startet med.

## Kør med Docker Compose

Start Docker, og kør følgende fra projektmappen.

```bash
docker compose up --build
```

Åbn [Streamlit](http://127.0.0.1:8501) eller [Swagger UI](http://127.0.0.1:5001/docs). Hvis en port er optaget, kan du sætte `FROKOST_HOST_PORT` for Streamlit eller `FROKOST_API_PORT` for Swagger, før du starter Compose.

Compose kører Flask og Streamlit hver for sig. Streamlit bruger `FROKOST_API_URL` til at kontakte Flask via servicenavnet `flask`. Flask bruger `FROKOST_DB_PATH` til at gemme SQLite-filen i volumet `frokostdata`. Docker starter med sin egen database. Dagsvalg og menufiler overlever, at containerne genskabes. Brug `docker compose down` til at stoppe og fjerne containerne og beholde volumet.

## Installér fra en wheel

Byg og installér pakken fra projektmappen.

```bash
uv build --wheel
uv tool install --python 3.13 dist/frokostordning-0.1.0-py3-none-any.whl
```

Du kan nu køre `frokostordning` fra en anden mappe. Hvis terminalen ikke kan finde kommandoen, kan du køre `uv tool update-shell` og åbne en ny terminal.

Den installerede app gemmer som standard i `~/.frokostordning/frokostordning.sqlite3`. Når du kører fra kildekoden, ligger filen i projektmappen. Sæt `FROKOST_DB_PATH` til en anden filsti, hvis du vil vælge database selv.

Lokale `.env`-filer ignoreres af Git og holdes ude af Docker-imaget.

## Kør tests

Kør API-testene fra projektmappen.

```bash
uv run python -m unittest discover -s tests -v
```

Testene bruger Flasks testklient og en midlertidig SQLite-database. De tjekker `/health`, at et gemt dagsvalg vises i månedsskemaet, og at fristen kl. 14.00 afviser en ændring og bevarer det gemte valg.

Kør Ruff og Pyright fra projektmappen.

```bash
uv run ruff check .
uv run pyright
```

## Projektstruktur

- `main.py` indeholder Streamlit-brugerfladen. Den bruger HTTPX til at kalde Flask.
- `frokostordning.py` starter Flask og derefter Streamlit, når Flask svarer på `/health`.
- `backend.py` starter Flask-appen fra `backend/api.py`, som indeholder HTTP-ruterne.
- `backend/orders.py` indeholder dagsvalg, frister, historik, måneds- og ugeoversigter, portionstal og CSV.
- `backend/employees.py` indeholder medarbejderadministration og standardvalg.
- `backend/menu.py` validerer og håndterer menufiler.
- `backend/database.py` åbner SQLite-forbindelser og initialiserer tabellerne.
- `backend/openapi.yaml` beskriver API'et, som vises i Swagger UI.
- `tests/test_api.py` afprøver Flask-ruter og bestillingsfristen.
- `Dockerfile` og `compose.yaml` beskriver containerne og SQLite-volumet.
- `pyproject.toml` beskriver pakken og dens afhængigheder. `uv.lock` låser de konkrete versioner.
