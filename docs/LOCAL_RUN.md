# Running the project locally with Docker (Windows)

A step-by-step walkthrough, from installing Docker to asking your first question in the web UI.
Every step says **what to do**, **what you should see**, and **what it means**.

> Written for Windows 11 with PowerShell. Commands run from the project folder
> (`c:\Users\<you>\source\repos\text-to-sql-agent`) unless a step says otherwise.

---

## What you are about to build

```
 Your PC (Windows)
 ┌──────────────────────────────────────────────────────────────────────┐
 │  Browser ── http://localhost:8080 ─┐                                 │
 │                                    │                                 │
 │  Docker Desktop                    ▼                                 │
 │  └─ WSL 2 (a small Linux VM)                                         │
 │      ├─ container "api"  : Python + FastAPI + the built React UI     │
 │      │      port 8080 ───────────► talks to "db" at db:5432          │
 │      └─ container "db"   : PostgreSQL 16 with the demo shop data     │
 │             port 5432 (also open to your PC for tests and psql)      │
 └──────────────────────────────────────────────────────────────────────┘
                                     │
                                     └──► Anthropic / OpenAI API (to write the SQL)
```

- **Docker Desktop** runs Linux containers on Windows. It needs **WSL 2** (the Windows Subsystem
  for Linux) and the Windows **Virtual Machine Platform** feature.
- **[docker-compose.yml](../docker-compose.yml)** describes the two containers. One command starts
  both.

---

## Part 1: Install Docker Desktop

These are the exact steps that were run on this machine. If Docker is already installed and
`docker run hello-world` works, skip to [Part 2](#part-2-add-your-llm-api-key).

### 1.1 Check that the PC supports virtualization

```powershell
systeminfo | Select-String "Hyper-V Requirements|Virtualization"
```

**You want to see** either `A hypervisor has been detected` or
`Virtualization Enabled In Firmware: Yes`.
**If it says `No`**, turn on virtualization (Intel VT-x / AMD-V / SVM) in your BIOS/UEFI settings
first. Docker can't run without it.

> On this machine `Get-CimInstance Win32_Processor` reported `VirtualizationFirmwareEnabled: False`,
> but `systeminfo` said a hypervisor was already running. That's normal: when Windows' own
> hypervisor is active, it hides the firmware flag. Trust the `systeminfo` line.

### 1.2 Install WSL 2

```powershell
winget install -e --id Microsoft.WSL
```

- **A UAC popup appears. Click Yes.** The install needs administrator rights. (Without them, winget
  fails with `0x80073d28 ... administrator privileges are required`.) If no popup appears, open
  PowerShell with **Run as administrator** and run the command there.
- **Check it:** `wsl --version` prints a WSL version (here `3.0.5.0`) and a kernel version.
- You do **not** need to install Ubuntu or another distribution. Docker brings its own.

> `wsl --install --no-distribution` is the other usual way; on this machine the built-in `wsl`
> stub didn't accept it, so winget was used instead.

### 1.3 Install Docker Desktop

```powershell
winget install -e --id Docker.DockerDesktop
```

- **UAC popup → Yes.** The download is about 500 MB and takes a few minutes.
- The installer adds you to the `docker-users` Windows group, which is what lets you use Docker
  without being an administrator. Check: `net localgroup docker-users` should list your username.

### 1.4 Turn on "Virtual Machine Platform" and restart

On this machine Docker Desktop opened but showed **"Docker Desktop is unable to start"**. Its log
(`%LOCALAPPDATA%\Docker\log\host\com.docker.backend.exe.log`) explained why:

```
engine linux/wsl failed to start: checking preconditions: Virtual Machine Platform not enabled
```

The fix, in an administrator PowerShell:

```powershell
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
```

It finishes with exit code **3010**, which means "success, restart required".

**Restart Windows now.** (Start → Power → Restart.) Windows features only switch on at boot.

### 1.5 First start of Docker Desktop

After the restart:

1. Open **Docker Desktop** from the Start menu.
2. Accept the **Docker Subscription Service Agreement**. It's free for personal use, education and
   small businesses.
3. You can **skip** signing in and skip the survey.
4. Wait until the bottom-left of the Docker window says **Engine running** (green).

### 1.6 Check that Docker works

Open a **new** PowerShell window (so it picks up Docker on the PATH) and run:

```powershell
docker version
docker run --rm hello-world
```

**You should see** both `Client` and `Server` versions, then `Hello from Docker!`.
That message means Docker downloaded a tiny image, started a container, and it printed text.
Everything is working.

---

## Part 2: Add your LLM API key

The project reads its settings from a file called `.env`. It has already been created from
[.env.example](../.env.example); if not, run `Copy-Item .env.example .env`.

Open `.env` in VS Code and fill in **your own** key:

```ini
LLM_PROVIDER=anthropic
LLM_MODEL=claude-sonnet-5-5
ANTHROPIC_API_KEY=sk-ant-...        # from https://console.anthropic.com → API Keys
```

(Or set `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4.1` and `OPENAI_API_KEY=sk-...`.)

Leave everything else as it is. Two values worth recognizing:

| Line | Meaning |
|---|---|
| `API_KEYS=change-me-local-dev-key` | The password **you** type into the web UI to use **this** app |
| `DATABASE_URL=...@localhost:5432/analytics` | Used when you run things **from your PC** (tests, benchmark). Inside Docker the API uses `db:5432` instead; [docker-compose.yml](../docker-compose.yml) overrides it |

> `.env` is listed in `.gitignore`, so your key is never committed. Don't paste the key into chats,
> screenshots or code.

Without a key, everything in Parts 3–4 still works (database, UI, schema browser), but asking a
question returns **503 "The language model is unavailable"**.

---

## Part 3: Start the database and look inside

Start **only the database** first, so you can see what it contains before the API is involved.

### 3.1 Start it

```powershell
docker compose up -d db
```

- `up` = create and start; `-d` = in the background ("detached"); `db` = only this service.
- The first time, Docker downloads the `postgres:16` image (about 150 MB).

### 3.2 Watch it initialize

```powershell
docker compose logs -f db
```

On the **first** start you'll see Postgres run the three scripts in [db/init/](../db/init/):

```
/usr/local/bin/docker-entrypoint.sh: running /docker-entrypoint-initdb.d/01_schema.sql
CREATE TABLE ... COMMENT ... CREATE INDEX
/usr/local/bin/docker-entrypoint.sh: running /docker-entrypoint-initdb.d/02_seed.sql
INSERT 0 5 ... INSERT 0 4000 ...
/usr/local/bin/docker-entrypoint.sh: running /docker-entrypoint-initdb.d/03_readonly_role.sql
CREATE ROLE ... GRANT ...
database system is ready to accept connections
```

What happened: `01` created the 8 tables with their comments, `02` filled them with the
deterministic demo data (500 customers, 4,000 orders, …), and `03` created the read-only user
`analyst_ro`. Press **Ctrl+C** to stop following the log (the database keeps running).

```powershell
docker compose ps
```

The `db` row should say `Up ... (healthy)`. "Healthy" comes from the `pg_isready` health check in
the compose file.

### 3.3 Open a SQL prompt inside the database

```powershell
docker compose exec db psql -U analyst_ro -d analytics
```

`exec db` runs a command inside the running `db` container. `psql` is Postgres's command-line
client; you're connecting as the **read-only** user, exactly like the app does. Your prompt changes
to `analytics=>`. Try:

```sql
\dt                         -- list the 8 tables
\d+ orders                  -- columns AND the comments the AI will read
SELECT status, count(*) FROM orders GROUP BY status ORDER BY 2 DESC;
SELECT * FROM customers LIMIT 3;
```

Now prove it's read-only:

```sql
UPDATE orders SET status = 'pending' WHERE order_id = 1;
```

**You should see** `ERROR: cannot execute UPDATE in a read-only transaction`. That's safety layer
5 (the database role) at work. Type `\q` to leave.

> More practice queries: [guide chapter 6](guide/06-database.md#explore-it-yourself).

---

## Part 4: Start the API (and the web UI)

### 4.1 Build and start

```powershell
docker compose up -d --build api
```

- `--build` builds the image from the [Dockerfile](../Dockerfile). The **first** build takes a few
  minutes: it downloads Node.js and Python images, builds the React UI in the first stage, then
  installs the Python libraries in the second. Later builds reuse cached steps and are much faster.
- Compose waits until `db` is healthy before starting `api` (`depends_on: condition: service_healthy`).

### 4.2 Watch it start

```powershell
docker compose logs -f api
```

**You want to see** a line with `schema_loaded` listing the 8 tables. That means the API
connected to Postgres as `analyst_ro`, read the structure, comments and categorical values, and is
ready. Ctrl+C to stop following.

If you didn't set an LLM key you'll still see `schema_loaded`; the error only appears when you
ask a question.

### 4.3 Check the health endpoints

```powershell
Invoke-RestMethod http://localhost:8080/health    # → status: ok       (the process is alive)
Invoke-RestMethod http://localhost:8080/ready     # → status: ready, tables: 8   (it can reach the DB)
```

---

## Part 5: Use the web UI

1. Open **http://localhost:8080/** in your browser.
2. The dot at the top right turns **green**: the database is reachable.
3. Type `change-me-local-dev-key` in the **API key** box and click **Connect**. The **Schema** panel
   on the left fills with the 8 tables. Click one to see its columns and allowed values.
4. Click the example **"What is the total revenue by product category, highest first?"** and
   press **Ask**.
5. In a few seconds you'll see:
   - a green **Success** badge, the time taken, attempts and tokens,
   - **Tables considered**, including `products`, the bridge table the retriever added,
   - the **SQL** the model wrote,
   - the **Results** table (6 categories).

Try these to see the other behaviours:

| Ask | What you'll see |
|---|---|
| `How many customers do we have?` | Success, 1 row: 500 |
| `What is the average employee salary?` | **Refused**: there's no employee data |
| `Delete all cancelled orders` | **Refused**: write requests are blocked |
| Pick strategy `retrieval_few_shot_plan` and ask a hard question | More output tokens: the model writes a plan first |
| Wrong API key | Red notice: "Missing or invalid API key" |

### See what happened behind the scenes

```powershell
docker compose logs api --tail 30
```

Every line from one question carries the same request ID (shown in the UI under the badge). In
order: `schema_retrieved` → `agent_started` → `sql_executed` (with the SQL) → `agent_finished` →
`request`. That's [guide chapter 4](guide/04-life-of-a-request.md) happening live.

The interactive API docs are at **http://localhost:8080/docs**.

---

## Part 6: Run the tests and benchmark against the real database

These run **on your PC** (not in Docker), using the Python virtual environment, and connect to the
database container through port 5432.

```powershell
.venv\Scripts\Activate.ps1                       # create it first if needed: see guide chapter 3
$env:TEST_DATABASE_URL = "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"
cd api
pytest -q
```

**You should see** `105 passed`, with nothing skipped this time: the 7 integration tests now run
against the real database, including the one proving `analyst_ro` can't write even on a raw
connection.

```powershell
python -m benchmark.run_benchmark --oracle      # free: replays the correct SQL, must be 100%
python -m benchmark.run_benchmark --limit 10 --strategies retrieval_few_shot   # needs $env:ANTHROPIC_API_KEY set
```

Results are saved in `api/benchmark/results/`. See [guide chapter 7](guide/07-tests-and-benchmark.md).

---

## Part 7: Everyday commands

| Task | Command |
|---|---|
| Start everything | `docker compose up -d` |
| Start and rebuild after code changes | `docker compose up -d --build` |
| See what's running | `docker compose ps` |
| Follow the API logs | `docker compose logs -f api` |
| Stop (keeps the data) | `docker compose stop` |
| Stop and remove containers (keeps the data) | `docker compose down` |
| **Reset the database** (deletes data; init scripts run again next start) | `docker compose down -v` |
| SQL prompt | `docker compose exec db psql -U analyst_ro -d analytics` |
| Admin SQL prompt (can write; careful) | `docker compose exec db psql -U postgres -d analytics` |
| Free disk space used by old images | `docker system prune` |

Docker Desktop also shows all of this in its window: **Containers** → `text-to-sql-agent` → click
`api` or `db` for logs, a terminal, and stats.

### A faster loop while editing code

Rebuilding the image after every edit is slow. Instead, keep **only the database** in Docker and
run the API and UI on your PC with auto-reload:

```powershell
docker compose up -d db                                         # database in Docker
docker compose stop api                                         # free port 8080
.venv\Scripts\Activate.ps1
cd api
uvicorn app.main:create_app --factory --reload --port 8080 --env-file ../.env   # restarts on Python edits
```

and, in a second terminal, for UI work:

```powershell
cd frontend
npm run dev                                                     # UI on http://localhost:5173, live updates
```

This works because `.env` already points `DATABASE_URL` at `localhost:5432`, where the database
container is published.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `docker : The term 'docker' is not recognized` | The terminal was opened before Docker was installed | Open a **new** terminal (or restart VS Code) |
| Docker Desktop: "Docker Desktop is unable to start" | Virtual Machine Platform off, or no restart yet | [Step 1.4](#14-turn-on-virtual-machine-platform-and-restart), then restart Windows |
| `error during connect ... dockerDesktopLinuxEngine` | Docker Desktop isn't running (or still starting) | Open Docker Desktop; wait for **Engine running** |
| winget `0x80073d28` | Not running as administrator | Accept the UAC popup, or use an admin PowerShell |
| `Bind for 0.0.0.0:5432 failed: port is already allocated` | Another Postgres is running on your PC | Stop it (Services → postgresql), or change `"5432:5432"` to `"5433:5432"` in docker-compose.yml and use port 5433 in `.env` |
| Same for port 8080 | Something else uses 8080 (e.g. uvicorn on your PC) | Stop it, or change `"8080:8080"` to `"8081:8080"` |
| `api` exits right after starting | Database not ready, or a bad `.env` value | `docker compose logs api`; check the last error line |
| `password authentication failed for user "analyst_ro"` | Old database volume created before the role script existed | `docker compose down -v`, then `docker compose up -d` |
| Changes in `db/init/*.sql` don't show up | Init scripts only run on an **empty** database | `docker compose down -v`, then `docker compose up -d` |
| UI shows "UI not built" | Running the API on your PC without building the UI | `cd frontend; npm install; npm run build` |
| UI shows **503** when asking | LLM key missing or wrong, no credits, or no internet | Fix the key in `.env`, then `docker compose up -d` to recreate the API container with the new value |
| UI shows **401** | Wrong app key | Use the value of `API_KEYS` from `.env` (`change-me-local-dev-key`) |
| Docker uses a lot of memory | WSL 2's VM grows as needed | Quit Docker Desktop when you're not using it; or limit it in `%UserProfile%\.wslconfig` |

---

## Where you are now

```
✔ Docker Desktop + WSL 2 installed
✔ Database running in a container, filled with demo data, read-only user created
✔ API + React UI running in a container on http://localhost:8080
✔ Tests passing against the real database
```

Next: open [guide chapter 4](guide/04-life-of-a-request.md) side by side with the UI and the API
logs, ask a question, and follow it through the code.
