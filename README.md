# containergen

Generate a production-ready Dockerfile, `.dockerignore`, and `docker-compose.yml` for your project in one command — no more copying a Dockerfile from a blog post and fixing it for an hour.

I kept hitting the same wall: every new side project needed a Dockerfile, and every time I wrote one from scratch I got something slightly wrong. One ran as root, another copied `node_modules` into the image, a third installed dependencies in the builder stage and then threw them away in the runtime stage. So I collected the patterns I actually use into presets and made the tool generate them properly: multi-stage builds, layer caching that survives a code edit, a non-root user, and a healthcheck that hits the real endpoint.

```
$ containergen generate ./my-api
containergen: wrote 3 file(s) to ./my-api (preset: node)
  Dockerfile
  .dockerignore
  docker-compose.yml

Next steps:
  docker build -t my-api ./my-api
  docker compose -f ./my-api/docker-compose.yml up --build
```

## What you get

- **Dockerfile** — multi-stage where it matters, dependencies installed before the source is copied (so a code change doesn't reinstall everything), non-root user, `HEALTHCHECK`, pinned base images.
- **.dockerignore** — `.git`, `.env`, `node_modules`, `__pycache__`, the usual suspects, plus preset-specific entries.
- **docker-compose.yml** — build, image name, port mapping, restart policy, and the same healthcheck, ready for `docker compose up --build`.

And a linter for the Dockerfile you already have:

```
$ containergen lint ./Dockerfile
5:warning: [pinned-tag] base image 'python' is unpinned — 'latest' moves under you. Fix: Pin a version, e.g. python:3.12-slim.
8:error: [runs-as-root] Container runs as root. Fix: Add a non-root user and switch with USER before the CMD.

2 issue(s): 1 error(s), 1 warning(s).
```

## Install

Python 3.9 or newer. No third-party dependencies — it's just the standard library.

```bash
pip install git+https://github.com/codewithkrrish/containergen.git
```

Or clone it and install from source:

```bash
git clone https://github.com/codewithkrrish/containergen.git
cd containergen
pip install -e .
```

## Usage

Point it at a project and it figures out the framework from the files already there — `package.json` means Node, `requirements.txt` means Python, `go.mod` means Go, `Cargo.toml` means Rust, `index.html` means a static site.

```bash
# auto-detect the framework and generate all three files
containergen generate ./my-api

# same thing — generate is the default command
containergen ./my-api

# be explicit
containergen generate --preset python --port 5000 --name my-api ./my-api

# preview without writing anything
containergen generate --dry-run ./my-api

# pass environment variables into the image and compose file
containergen generate --env NODE_ENV=production --env LOG_LEVEL=info ./my-api

# use a different runtime version or base image
containergen generate --preset python --version-tag 3.11 ./my-api
containergen generate --preset node --base node:22-bookworm-slim ./my-api

# write the files somewhere else, or skip the ones you don't want
containergen generate --out ./docker ./my-api
containergen generate --no-compose --no-dockerignore ./my-api

# overwrite files you already generated (it refuses by default)
containergen generate --force ./my-api

# no framework detected? answer three questions instead
containergen generate --interactive ./my-api
```

It also sniffs the entrypoint from your real files: a Node project with `"main": "src/index.js"` gets `node src/index.js`, a Flask project with gunicorn in its requirements gets `gunicorn --bind 0.0.0.0:5000 app:app`, a FastAPI project gets `uvicorn`. If it guesses wrong, `--preset` and a hand edit are the escape hatch — the generated files are yours to edit.

### Lint an existing Dockerfile

```bash
containergen lint ./Dockerfile
```

Checks for unpinned base images, running as root, missing `USER`/`HEALTHCHECK`/`WORKDIR`, `apt-get update` without cleaning the package lists in the same layer, `ADD` where `COPY` would do, and `.env` files copied into the image. Exits 1 when an error-level issue is found, 0 otherwise, so it drops into CI as-is.

### List presets

```bash
containergen presets
```

## An example, end to end

A Flask app with this layout:

```
my-api/
  app.py
  requirements.txt   # flask==3.0.3, gunicorn==22.0.0
```

`containergen generate ./my-api` writes this Dockerfile (trimmed here, the real one has comments explaining each choice):

```dockerfile
FROM python:3.12-slim AS builder
WORKDIR /app
COPY requirements.txt ./
RUN python -m venv /app/.venv
RUN /app/.venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY . .
ENV PATH="/app/.venv/bin:$PATH"
RUN useradd -u 10001 -m appuser && chown -R appuser:appuser /app
USER appuser
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/')"
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "app:app"]
```

Why the venv: a plain `pip install` in the builder puts packages in the builder image's site-packages, which the runtime stage never sees. Installing into a venv under `/app` means the runtime stage can copy the whole thing across. That one cost me a broken deploy before I learned it.

## Presets

| Preset | Detects | Default port | Notes |
| --- | --- | --- | --- |
| `node` | `package.json` | 3000 | `npm ci` with a lockfile, `npm install` without one |
| `python` | `requirements.txt`, `pyproject.toml` | 8000 | venv-based, so deps survive the stage split; gunicorn/uvicorn sniffed |
| `go` | `go.mod` | 8080 | static binary (`CGO_ENABLED=0`), tiny Alpine final image |
| `rust` | `Cargo.toml` | 8080 | release build, binary name read from `Cargo.toml` |
| `static` | `index.html` | 8080 | nginx, running as the unprivileged `nginx` user |

## Project structure

```
containergen/
  containergen/
    cli.py       # argument parsing, prompts, exit codes — no business logic
    presets.py   # the five framework recipes, as data
    detect.py    # framework detection + entrypoint sniffing
    render.py    # Dockerfile / .dockerignore / compose generation
    lint.py      # Dockerfile checks
    writer.py    # overwrite guard + atomic writes
    errors.py    # typed errors with human messages
  tests/
    test_detect.py  test_render.py  test_lint.py
    test_writer.py  test_cli.py
  examples/
    node-app/  python-app/  go-app/  rust-app/  static-site/
```

## Limitations

- The generated files are a starting point, not a review: I haven't run `docker build` against every preset on every machine, and your app might need a system library the preset doesn't install. Read the Dockerfile once before you ship it.
- Detection is file-name based. A monorepo with `package.json` at the root and a Python service in a subfolder will be read as Node unless you pass `--preset`.
- The linter catches the common mistakes, not all of them — it won't tell you your healthcheck endpoint 404s, or that your image is 2 GB because of a stray `COPY`.
- `pyproject.toml`-only Python projects get `pip install .`, which works for flat single-file apps but won't guess the right entrypoint for a `src/`-layout package.
- The static preset serves whatever is in the project directory, so keep build output out of it or add it to the `.dockerignore` yourself.

## License

MIT — see [LICENSE](LICENSE).

## Author

Built by [Krrish](https://github.com/codewithkrrish) — I make small tools that fix annoyances I keep running into, mostly around Discord bots, Python CLIs, and web apps.
