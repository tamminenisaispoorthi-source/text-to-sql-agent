# 8. Docker, CI and deployment

This chapter explains the four files that package, check and ship the app.

```
your code ──► GitHub push ──► GitHub Actions (ci.yml): lint, tests, oracle benchmark, docker build
                                     │
                                     └─► Google Cloud Build (cloudbuild.yaml): test → build → push → deploy
                                                                                          │
                                                                                          ▼
                                                                              Cloud Run (container from Dockerfile)
locally:  docker compose up (docker-compose.yml) = Postgres container + API container
```

---

## `Dockerfile`: how the app becomes an image

[Open file](../../Dockerfile)

The Dockerfile has **two stages**. The first uses a Node.js image to build the React UI; the
second is the real image, and it copies in only the finished UI files. Node, `node_modules` and the
UI source never reach the final image, which keeps it small.

```dockerfile
# Stage 1: build the UI
FROM node:24-slim AS ui
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci                            # exact versions from package-lock.json
COPY frontend/ ./
RUN npm run build                     # writes /build/api/app/static

# Stage 2: the API
FROM python:3.12-slim                 # start from a small official Python image
ENV PYTHONDONTWRITEBYTECODE=1 \       # don't write .pyc files
    PYTHONUNBUFFERED=1 \              # print logs immediately (important for containers)
    PIP_NO_CACHE_DIR=1 \              # smaller image
    PORT=8080
WORKDIR /srv
COPY api/requirements.txt .
RUN pip install -r requirements.txt   # install libraries first...
COPY api/app ./app                    # ...then copy the code
COPY --from=ui /build/api/app/static ./app/static   # the built UI from stage 1
RUN useradd --create-home --uid 10001 appuser
USER appuser                          # don't run as root
EXPOSE 8080
CMD ["sh", "-c", "uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers --no-server-header"]
```

Why each choice:

| Choice | Reason |
|---|---|
| `slim` base image | Fewer packages = smaller download and fewer security vulnerabilities |
| Copy `requirements.txt` **before** the code | Docker caches each step. If only your code changed, the slow `pip install` step is reused |
| Only `api/app/` is copied | Tests, docs, benchmark and `.env` are not in the image ([.dockerignore](../../.dockerignore) also excludes them). **Secrets are never baked into the image** |
| Multi-stage build | Build tools (Node) are used and thrown away; only the output is kept |
| `package.json` + lock copied before the UI source | Same caching trick as `requirements.txt`: `npm ci` is skipped when only UI code changed |
| Non-root user | If an attacker somehow got code execution, they wouldn't be root in the container |
| `--host 0.0.0.0` | Listen on all network interfaces, so traffic from outside the container reaches it |
| `${PORT}` | Cloud Run tells the container which port to use through `$PORT` |
| `--proxy-headers` | Trust `X-Forwarded-For` from Cloud Run's load balancer to see real client IPs |
| `--no-server-header` | Don't advertise "uvicorn" to attackers |

Build and run it on its own:

```powershell
docker build -t text-to-sql-agent .
docker run --rm -p 8080:8080 --env-file .env text-to-sql-agent
```

(For this to reach a database on your machine, `DATABASE_URL` would need
`host.docker.internal` instead of `localhost`. Inside a container, `localhost` means the container
itself. That's why Compose is easier.)

---

## `docker-compose.yml`: database + API together

[Open file](../../docker-compose.yml)

```yaml
services:
  db:
    image: postgres:16
    environment: {POSTGRES_DB: analytics, POSTGRES_USER: postgres, POSTGRES_PASSWORD: postgres}
    ports: ["5432:5432"]                              # so tools on your PC can connect too
    volumes:
      - ./db/init:/docker-entrypoint-initdb.d:ro      # the Postgres image runs these on first start
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d analytics"]

  api:
    build: .                                          # build from the Dockerfile
    env_file: .env                                    # your LLM key etc.
    environment:
      DATABASE_URL: postgresql://analyst_ro:analyst_ro_pw@db:5432/analytics   # host is "db"!
    ports: ["8080:8080"]
    depends_on:
      db: {condition: service_healthy}                # wait until Postgres is ready
```

Key ideas:
- **Service names are hostnames.** Inside the Compose network the API reaches Postgres at `db`,
  not `localhost`. That's why `DATABASE_URL` is overridden here.
- **`docker-entrypoint-initdb.d`**: the official Postgres image runs any `.sql` files in this
  folder, in alphabetical order, **only when the database is created for the first time**.
- **`healthcheck` + `depends_on: service_healthy`**: the API doesn't start until Postgres accepts
  connections. Otherwise the API's startup introspection would fail.
- **`ports: "5432:5432"`** maps the container's port to your PC, so you can run tests, the
  benchmark, or `psql` from your machine against the same database.

Useful commands:

```powershell
docker compose up --build        # start (rebuild the API image if code changed)
docker compose up -d             # start in the background
docker compose logs -f api       # follow API logs
docker compose ps                # what's running
docker compose down              # stop
docker compose down -v           # stop AND delete the database volume (re-runs init scripts next time)
```

---

## `.github/workflows/ci.yml`: automatic checks on GitHub

[Open file](../../.github/workflows/ci.yml)

Runs on every push to `main` and every pull request, on a fresh Ubuntu machine:

1. Starts a **Postgres 16 service container** next to the job.
2. Checks out the code and installs Python 3.12 + `api/requirements-dev.txt`. The Python steps below run in `api/`.
3. **Lint**: `ruff check .`
4. **Load the database**: runs the three `db/init/*.sql` scripts with `psql`.
5. **Tests**: `pytest -q`. `TEST_DATABASE_URL` is set, so the **integration tests run too**.
6. **Benchmark oracle**: `python -m benchmark.run_benchmark --oracle ...`. No LLM, no cost; proves
   the gold SQL and the scorer still agree.
7. **Docker build**: proves the image still builds.

If any step fails, GitHub marks the commit with a red ✗. This catches mistakes before they're
deployed.

---

## `cloudbuild.yaml`: deploy to Google Cloud Run

[Open file](../../cloudbuild.yaml)

**Cloud Run** runs containers for you: it scales up with traffic, down to zero when idle, and
you pay per use. **Cloud Build** runs build steps in Google Cloud.

The four steps:

1. **Test** (in `api/`): install, `ruff check .`, `pytest -q -m 'not integration'` (unit tests only, since
   there's no database in this step).
2. **Build** the Docker image, tagged with the commit hash (`$SHORT_SHA`).
3. **Push** it to Artifact Registry (Google's image storage).
4. **Deploy** to Cloud Run with:
   - `--no-allow-unauthenticated`: callers also need a Google identity (IAM), **on top of** the API
     key,
   - `LOG_FORMAT=json` (Cloud Logging reads JSON) and `ENABLE_DOCS=false` (no public `/docs`),
   - `--set-secrets`: `ANTHROPIC_API_KEY`, `API_KEYS` and `DATABASE_URL` come from **Secret
     Manager**, never from files.

`_REGION` and `_REPO` are substitution variables with defaults (`us-central1`, `apps`).

To use it you'd need a Google Cloud project, a Cloud SQL (or other) Postgres reachable from Cloud
Run, the three secrets created in Secret Manager, and a Cloud Build trigger connected to the repo.
None of that is needed to learn or run the project locally.

---

## Production checklist (simplified)

Before running this for real users (full list in [SECURITY.md](../SECURITY.md#production-checklist)):

- [ ] Long random `API_KEYS`
      (`python -c "import secrets; print(secrets.token_urlsafe(32))"`)
- [ ] `ENABLE_DOCS=false`, `LOG_FORMAT=json`
- [ ] Database user is read-only, ideally on a **read replica** (a copy of the database used only
      for reading), with a strong password from a secret manager
- [ ] Alerts on `sql_blocked` log events (someone tried something unsafe)
- [ ] Shared rate limiting (e.g. Redis) if more than one instance runs, because the built-in limiter
      only counts requests per instance

Next: [9. Exercises, FAQ and troubleshooting](09-exercises-faq.md)
