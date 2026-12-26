# Beginner's Guide to the Text-to-SQL Agent

This guide is for someone who is new to this project, and maybe new to some of the
technologies it uses (FastAPI, LLMs, PostgreSQL, Docker, pytest). It explains **what the project
does, why it is built this way, and how every piece of code fits together**, starting from zero.

You do not need to read the code first. The guide takes you through it.

## Reading order

Read the chapters in order. Each one builds on the one before.

| # | Chapter | What you will learn | Time |
|---|---|---|---|
| 1 | [The big picture](01-big-picture.md) | What the project does, in plain English, with an analogy | 10 min |
| 2 | [Concepts and vocabulary](02-concepts.md) | Every technical term used in this project, explained simply | 30 min |
| 3 | [Set up and run it](03-setup-and-run.md) | Install, start, and ask your first question (Windows-friendly) | 30 min |
| 4 | [Life of a request](04-life-of-a-request.md) | Follow one question through the code, step by step | 30 min |
| 5 | [Code tour, file by file](05-code-tour.md) | What every file and important function does | 45 min |
| 6 | [The database](06-database.md) | Setting it up, every table and column, the read-only user, making changes | 30 min |
| 7 | [Tests and the benchmark](07-tests-and-benchmark.md) | How the project proves it works and measures accuracy | 25 min |
| 8 | [Docker, CI and deployment](08-docker-ci-deployment.md) | How the app is packaged, checked automatically and deployed | 20 min |
| 9 | [The architecture, explained](09-architecture.md) | The main parts, how they talk, and why it is built this way | 20 min |
| 10 | [Security, explained](10-security.md) | What could go wrong, what stops it, and what is not covered | 25 min |
| 11 | [Exercises, FAQ and troubleshooting](11-exercises-faq.md) | Hands-on tasks to cement your understanding, and fixes for common problems | as long as you like |

> **Just want it running?** [LOCAL_RUN.md](../LOCAL_RUN.md) is a step-by-step walkthrough for
> Windows: install Docker, start the database, open the web UI.

## After this guide

The other documents in [docs/](../) are written for people who already know the basics. Once you
have finished this guide they will make sense:

- [ARCHITECTURE.md](../ARCHITECTURE.md): design decisions and trade-offs
- [SECURITY.md](../SECURITY.md): threat model, security layers, logging
- [BENCHMARK.md](../BENCHMARK.md): evaluation method in detail

## One-paragraph summary

You send the service a question in English, like *"What is the total revenue by product
category?"*. The service looks at the database to find which tables are relevant, writes a prompt
that describes those tables, and asks an AI model (Claude or GPT) to write a SQL query. It checks
that the SQL only **reads** data (never changes it), runs it on a PostgreSQL database using a
user account that is not allowed to change anything, and sends back the rows. If the SQL fails, it
shows the error to the AI and asks it to fix the query, up to two times. A separate benchmark of 61
questions measures how often the answers are correct.
