# 9. The architecture, explained

**Architecture** means: what the main parts are, what each one is responsible for, and how they
talk to each other. You have already met every part in earlier chapters. This one puts them on a
single map and explains **why** the project is shaped this way.

## The system on one page

```mermaid
flowchart LR
    U[You, in a browser] --> UI[React web page<br/>frontend/]
    X[Another program<br/>curl, a script] --> API
    UI -->|HTTP + JSON| API[FastAPI service<br/>api/app/]
    API -->|question + table descriptions| LLM[Claude or GPT<br/>on the internet]
    LLM -->|SQL text| API
    API -->|checked SQL| DB[(PostgreSQL<br/>db/init/)]
    DB -->|rows| API
```

There are four parts:

| Part | Where it runs | Its one job | It never |
|---|---|---|---|
| **React UI** | Your browser | Show a form and display the answer | Talks to the database or the LLM |
| **FastAPI service** | A Python process, port 8080 | Coordinate everything and enforce the rules | Trusts the SQL it gets from the LLM |
| **LLM** (Claude or GPT) | The provider's servers | Turn a question into SQL text | Connects to the database |
| **PostgreSQL** | A container or your PC, port 5432 | Store the data and run queries | Accepts writes from the API's user |

The most important thing on this map is a line that **isn't there**: nothing connects the LLM to the
database. The LLM only returns text. The API decides whether that text is ever run.

## Inside the API: layers

The Python code is split so that each file has one responsibility:

```
 HTTP layer         main.py, schemas.py, security.py     receive requests, check the key, shape JSON
      │
 Decision layer     agent.py                             the loop: retrieve → generate → check → run → repair
      │
 Specialists        retriever.py   which tables matter?
      │             prompts.py     what do we say to the LLM?
      │             sql_guard.py   is this SQL allowed?
      │
 Outside world      llm.py  → Claude / GPT
                    db.py   → PostgreSQL

 Shared by all      config.py (settings), logging_config.py (logs), schema_catalog.py (table facts)
```

`agent.py` knows nothing about HTTP, and `main.py` knows nothing about how SQL is checked. So you
can change one without breaking the other, and test each on its own.

## One question, in order

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant L as LLM
    participant P as PostgreSQL
    B->>A: POST /v1/query + X-API-Key
    A->>A: Check size, key and rate limit
    A->>A: Pick the relevant tables
    A->>L: Rules + tables + examples + question
    L-->>A: SQL text
    A->>A: SQL guard: is it read-only?
    A->>P: Run it, read-only, 5 s limit
    alt Postgres reports an error
        P-->>A: Error message + hint
        A->>L: That failed, here is why. Fix it.
        L-->>A: Corrected SQL
        A->>A: SQL guard again
        A->>P: Run the corrected SQL
    end
    P-->>A: Rows (at most 200)
    A-->>B: SQL, rows, attempts, timing
```

[Chapter 4](04-life-of-a-request.md) walks through the same path line by line.

**What is prepared once, and what happens every time?** At startup the API reads the database
structure, builds the search index and creates the LLM client. Each question reuses those. That is
why a changed table needs `POST /v1/schema/refresh` (or a restart) before the agent sees it.

## Why is it built this way?

Every design is a set of choices. Each row gives the choice, the alternative, and what it costs.

| Choice | Instead of | Why | The price |
|---|---|---|---|
| A fixed loop with at most 3 LLM calls | An agent that chooses its own next step | Predictable cost and time; every path can be tested | Less flexible on unusual questions |
| Send only relevant tables to the LLM | Send every table | Cheaper, and less to confuse the model | Retrieval can miss a table, so it adds bridge tables and falls back to all tables if nothing matches |
| Keyword search (BM25) to find tables | AI embeddings | Free, instant, same answer every time | Misses unusual wording; the glossary and comments fill the gap |
| Refuse unsafe SQL | Ask the LLM to repair it | A `DELETE` should stop, not be reworded until it passes | A harmless question is occasionally refused |
| Check SQL but never edit it | Add a `LIMIT` automatically | What is logged is exactly what ran | Rows are capped while reading instead |
| Business rules in database comments | Rules written in Python | They sit next to the data, and the LLM reads them | You must keep the comments up to date |
| One container for UI and API | Two separate deployments | One thing to run, and no cross-site (CORS) setup | They are released together |

[ARCHITECTURE.md](../ARCHITECTURE.md#4-key-design-decisions) covers these in more technical depth.

## What happens when something breaks?

| If this fails | What the user sees | Why |
|---|---|---|
| The LLM is down, or its key is wrong | `503`, "The language model is unavailable" | There is no SQL without it |
| The database is down at startup | The API does not start | It must read the table structure first |
| The database goes down later | `/ready` returns `503`; questions fail | `/health` still says `ok`, because the process itself is alive |
| The LLM writes broken SQL | Usually nothing: it gets repaired | After 3 failed tries you get `422` with every attempt |
| The LLM writes dangerous SQL | `400`, status `refused` | It is blocked before reaching the database |
| The UI was never built | `404` at `/` with instructions | The API still works for other clients |

## Where to make a change

| I want to... | Look in |
|---|---|
| Change how the page looks | `frontend/src/` |
| Add an endpoint | `api/app/main.py`, plus its JSON shape in `api/app/schemas.py` |
| Change the instructions given to the LLM | `api/app/prompts.py` |
| Teach it a new business word | `api/app/data/glossary.yaml`, or a comment in `db/init/01_schema.sql` |
| Block another SQL function | `api/app/sql_guard.py` |
| Add a table | `db/init/`, see [chapter 6](06-database.md#change-the-database) |
| Add a setting | `api/app/config.py` and `.env.example` |

## Check yourself

1. Which part of the system decides whether SQL is run?
2. Why can't the LLM delete data, even if it wants to?
3. You add a new table while the API is running. What must happen before the agent can use it?

<details><summary>Answers</summary>

1. The API: first the SQL guard, then the read-only database settings.
2. It isn't connected to the database. It returns text, the guard refuses anything that writes, and
   the API's database user has no permission to write.
3. `analyst_ro` needs `SELECT` on it, and the API must re-read the structure
   (`POST /v1/schema/refresh` or a restart).

</details>

Next: [10. Security, explained](10-security.md)
