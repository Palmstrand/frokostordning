# Frokostordning

Frokostordning er et Python-eksamensprojekt, der samler medarbejdernes frokostvalg, ugens bestillinger og menuen i én app.

## Funktioner

| Side | Funktion |
| --- | --- |
| **Bestil mad** | Vælg en medarbejder, og redigér frokostvalg for hverdage i månedsskemaet. Her kan du også gemme standardvalg og administrere medarbejdere. |
| **Bestillinger** | Se ugens frokostbestillinger, og hent en CSV-fil for den valgte uge. |
| **Menu** | Upload og se menubilleder. Du kan også åbne siden via **Se menu** på startsiden. |

Medarbejdere kan vælge **Fast med** eller **Tilmeld selv**. For medarbejdere, der er fast med, udfyldes hverdage med deres standardret. Et gemt valg for en bestemt dag har altid forrang.

## Kør lokalt

Du skal have [uv](https://docs.astral.sh/uv/) installeret. Projektet bruger Python 3.13. Kør kommandoerne fra projektmappen.

Start Flask og Streamlit med én kommando.

```bash
uv run frokostordning
```

Streamlit åbner en fane i din standardbrowser, når appen er klar. Du kan også åbne [http://127.0.0.1:8501](http://127.0.0.1:8501) manuelt. Stop begge servere med Ctrl+C.
Hvis en port er optaget, kan du vælge en anden med miljøvariablen `FROKOST_API_PORT` for Flask eller `STREAMLIT_SERVER_PORT` for Streamlit.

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

Åbn den lokale adresse, som Streamlit viser i terminalen.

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

## Kør tests

Kør API-testene fra projektmappen.

```bash
uv run python -m unittest discover -s tests -v
```

Testene bruger Flasks testklient og en midlertidig SQLite-database. De tjekker `/health`, at et gemt dagsvalg vises i månedsskemaet, og at fristen kl. 14.00 afviser en ændring og bevarer det gemte valg.

## Projektstruktur

- `main.py` indeholder Streamlit-brugerfladen. Den bruger HTTPX til at kalde Flask.
- `frokostordning.py` starter Flask og derefter Streamlit, når Flask svarer på `/health`.
- `backend.py` starter Flask-appen fra `backend/api.py`, som indeholder HTTP-ruterne.
- `backend/orders.py` indeholder dagsvalg, frister, historik, måneds- og ugeoversigter, portionstal og CSV.
- `backend/employees.py` indeholder medarbejderadministration og standardvalg.
- `backend/menu.py` validerer og håndterer menufiler.
- `backend/database.py` åbner SQLite-forbindelser og initialiserer tabellerne.
- `pyproject.toml` beskriver projektet og dets afhængigheder.

## UI/UX-polering

På branchen `UI/UX_polish` er sidenavigationen implementeret. **Bestil mad** er startsiden, og **Bestillinger** og **Menu** har egne links i sidebaren.

- [ ] Vis den valgte medarbejder med en stor overskrift over månedsskemaet.
- [ ] Giv hvert frokostvalg sin egen farve i dropdownen og ved det valgte måltid.
- [ ] Saml op til fire billeder under én menu. Tilføj sletning pr. billede, og vis en besked, når grænsen er nået.
