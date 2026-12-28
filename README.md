<img src="mandos-logo.png" alt="Mandos logo" width="265">

# Mandos

![Build Status](https://img.shields.io/github/actions/workflow/status/ccmpbll/mandos/docker.yml?label=build) ![Tests](https://img.shields.io/github/actions/workflow/status/ccmpbll/mandos/tests.yml?label=tests) ![Docker Image Size](https://img.shields.io/docker/image-size/ccmpbll/mandos/latest) ![Docker Pulls](https://img.shields.io/docker/pulls/ccmpbll/mandos.svg?cacheSeconds=3600) ![License](https://img.shields.io/badge/License-MIT-blue.svg)

> **An experiment for my own homelab.** I built Mandos for my own setup and it may not be useful for anyone else. It is very
> experimental: expect breaking changes to the checks file, the API, settings and the database between any two releases,
> with no migration path promised. You are welcome to read it or borrow from it, but please don't depend on it.

Mandos looks at your [Prometheus](https://prometheus.io) and [LogLook](https://github.com/ccmpbll/loglook) data every few minutes,
shows what needs you on one page, and sends a Pushover message when a problem starts and when it clears. It watches and reports;
it doesn't change anything.

- **Checks** are Prometheus queries in one file, `checks.yaml`. Every series a query returns is a problem once it has lasted long
  enough. Mute the ones you don't care about.
- **Logs** need no setup: Mandos learns how many errors each source normally writes (this takes a week) and shows the ones far
  above that. Logs never send a message.
- **A local model** (optional) puts an unusual log line into a plain sentence. It never decides what is a problem.

## Run it

```bash
docker run -d --name mandos -p 8080:8080 -v /path/to/appdata/mandos:/data -e TZ=America/New_York ccmpbll/mandos:latest
```

Open the page, create the account, and fill in Settings: Prometheus, LogLook, Pushover and, if you want it, a model server (any
OpenAI-compatible `/v1`, such as llama-swap or Ollama). An environment variable wins over the Settings page (see `env.example`).

Mandos expects one reverse proxy in front and takes the client's address from its `X-Forwarded-For`, so the login's wrong-password
limit is per client. Exposed directly with no proxy, set `MANDOS_PROXY_HOPS=0`.

## Checks

```yaml
checks:
  - name: "{path} on {host} is almost full"
    query: max by (host, path) (disk_used_percent) > 90
    detail: "{value:.0f}% used"
    for: 30m
    severity: warning
```

Edit `/data/checks.yaml` on the Settings page, on disk or through the API; a change counts from the next round. A file with a
mistake is refused, or, when it was edited on disk, ignored in favour of the last good one. `examples/checks.yaml` explains every field.

## API

Make a token on Settings → Account, then send `Authorization: Bearer <token>`.

| Call | What |
|---|---|
| `GET /api/v1/status` | what the page shows |
| `POST /api/v1/run` | run the checks now |
| `GET`, `PUT /api/v1/checks` | read or replace `checks.yaml` |
| `GET`, `PATCH /api/v1/settings` | settings (secrets only as set or not); `null` clears one |

## Development

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Releases are date tags (`2026.11.25`, `2026.11.25b`). A tag builds `ccmpbll/mandos:<tag>` and `:latest` for amd64 and arm64.
