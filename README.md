# Chat client for Android + fixed server

```
scripts/       the Python server (your project, fixed)
ChatClient/    the Android Studio project (Java + XML, no third-party libraries)
```

## 1. Run the server
```
cd scripts
docker compose up -d                 # postgres on :5433 (creates the tables the first time)
pip install -r requirements.txt
ollama serve                         # model from .env (LLM_MODEL)
python server.py                     # listens on 0.0.0.0:8000
```
If your Postgres volume already exists, run `databaseSetup.sql` once by hand (it is now idempotent).
Windows firewall: allow inbound TCP 8000 if you test on a real phone.

## 2. Run the app
Open `ChatClient/` in Android Studio, let Gradle sync, press Run.
If your Android Studio is old and refuses the Gradle files: create an "Empty Views Activity" project
(package `tn.rnu.isi.chatclient`) and copy over `app/src/main/java`, `app/src/main/res`,
`AndroidManifest.xml`; the only dependency needed is appcompat.

Server address (menu > Settings, then "Test connection"):
- Android Studio emulator: `http://10.0.2.2:8000` (default)
- Genymotion: `http://10.0.3.2:8000`
- real phone: `http://<PC LAN IP>:8000`, same Wi-Fi

## Using it
- Hamburger icon: conversation list. Long press a conversation: Rename / Delete.
- "New chat" starts blank; the conversation is created on the first message and titled from it.
- Long press a bubble: Copy. Send turns into Stop while the answer streams.
- Menu: Refresh, Settings.

## TP concepts used
| App part | TP |
|---|---|
| Activity lifecycle, Log in onCreate/onStart/onStop | A1 |
| ListView + ArrayAdapter / BaseAdapter, ProgressBar, Handler + Thread | A2 |
| AlertDialog (OK, Yes/No, with input), Toast | A2.1 |
| Option menu (XML) and context menus (`registerForContextMenu`) | A2.2 |
| Toolbar + DrawerLayout + `include` | A2.3 |
| Intent, extras, `startActivityForResult` / `setResult`, Serializable | A4 |
| HttpURLConnection in a Thread, INTERNET permission | A5.2 |

## Server API (what the app uses)
`GET /health` · `GET/POST /conversations` · `PUT/DELETE /conversations/{id}` · `GET /conversations/{id}/messages`
`POST /conversations/{id}/chat` -> NDJSON stream, one event per line: `status`, `token`, `message_end`, `tool_result`, `ping`, then `turn_complete` / `stopped` / `error`.
`POST /conversations/{id}/stop`. The WebSocket `/ws/agent/{id}` still works with the same events.
