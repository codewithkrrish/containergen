"""Framework presets.

A preset is just data: which base images to use, which files mark a project
as that framework, how the build and run steps look, and what the healthcheck
hits. Keeping it data means adding a framework is a dict entry, not a code
change — and the renderer stays dumb.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# The user inside the final image. 10001 is arbitrary but fixed, so the
# same project always builds the same image.
APP_USER = "appuser"
APP_UID = 10001


@dataclass
class Preset:
    """One framework's Dockerfile recipe."""

    name: str
    description: str
    # Files whose presence marks a project as this framework, in priority order.
    markers: list[str]
    builder_image: str
    runtime_image: str
    # Default port the app listens on.
    port: int
    # Commands run in the builder stage (after copying dependency manifests).
    build_commands: list[str] = field(default_factory=list)
    # Files copied before the build step, so Docker layer caching works:
    # changing app code does not re-install dependencies.
    manifest_files: list[str] = field(default_factory=list)
    # Command that starts the app in the final image.
    start_command: list[str] = field(default_factory=list)
    # Extra files to copy into the final image (beyond the app source).
    extra_copies: list[str] = field(default_factory=list)
    # HEALTHCHECK command, run inside the container.
    healthcheck: str = ""
    # Commands run in the final image before switching to the app user
    # (e.g. installing a healthcheck tool the base image lacks).
    final_setup_commands: list[str] = field(default_factory=list)
    # Extra .dockerignore entries beyond the common set.
    ignore_extra: list[str] = field(default_factory=list)
    # Does the builder stage need the full source, or just the manifests?
    needs_source_in_builder: bool = False


PRESETS: dict[str, Preset] = {
    "node": Preset(
        name="node",
        description="Node.js app (Express, Fastify, plain Node) — npm ci, multi-stage, runs as non-root",
        markers=["package.json"],
        builder_image="node:20-alpine",
        runtime_image="node:20-alpine",
        port=3000,
        manifest_files=["package.json", "package-lock.json"],
        build_commands=["npm ci --omit=dev"],
        start_command=["node", "server.js"],
        healthcheck="wget -q -O /dev/null http://127.0.0.1:${PORT}/ || exit 1",
        ignore_extra=["node_modules", "npm-debug.log"],
    ),
    "python": Preset(
        name="python",
        description="Python app (Flask, FastAPI, plain script) — pip install, slim image, runs as non-root",
        markers=["requirements.txt", "pyproject.toml"],
        builder_image="python:3.12-slim",
        runtime_image="python:3.12-slim",
        port=8000,
        manifest_files=["requirements.txt", "pyproject.toml"],
        build_commands=["pip install --no-cache-dir -r requirements.txt"],
        start_command=["python", "app.py"],
        healthcheck="python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/')\"",
        ignore_extra=["__pycache__", "*.pyc", ".venv", "venv"],
    ),
    "go": Preset(
        name="go",
        description="Go service — static binary built in one stage, tiny Alpine final image",
        markers=["go.mod"],
        builder_image="golang:1.22-alpine",
        runtime_image="alpine:3.19",
        port=8080,
        manifest_files=["go.mod", "go.sum"],
        build_commands=["CGO_ENABLED=0 go build -trimpath -ldflags '-s -w' -o /app/server ."],
        start_command=["/app/server"],
        healthcheck="wget -q -O /dev/null http://127.0.0.1:${PORT}/ || exit 1",
        ignore_extra=[],
        needs_source_in_builder=True,
    ),
    "rust": Preset(
        name="rust",
        description="Rust binary — cargo build --release in one stage, slim Debian final image",
        markers=["Cargo.toml"],
        builder_image="rust:1.75-slim",
        runtime_image="debian:bookworm-slim",
        port=8080,
        manifest_files=["Cargo.toml", "Cargo.lock"],
        build_commands=["cargo build --release"],
        start_command=["/app/server"],
        # bookworm-slim ships neither curl nor wget, so install curl for the
        # healthcheck and clean the apt cache in the same layer.
        final_setup_commands=[
            "apt-get update && apt-get install -y --no-install-recommends curl "
            "&& rm -rf /var/lib/apt/lists/*"
        ],
        healthcheck="curl -fsS http://127.0.0.1:${PORT}/ || exit 1",
        ignore_extra=["target"],
        needs_source_in_builder=True,
    ),
    "static": Preset(
        name="static",
        description="Static site — served by nginx, no build step, cache headers left to nginx defaults",
        markers=["index.html"],
        builder_image="",
        runtime_image="nginx:alpine",
        port=8080,
        start_command=[],
        healthcheck="wget -q -O /dev/null http://127.0.0.1:${PORT}/ || exit 1",
        ignore_extra=[],
    ),
}


def list_presets() -> list[Preset]:
    """All presets in a stable order."""
    return [PRESETS[name] for name in ("node", "python", "go", "rust", "static")]


def get_preset(name: str) -> Preset:
    """Look a preset up by name, case-insensitively."""
    preset = PRESETS.get(name.lower())
    if preset is None:
        from .errors import PresetNotFoundError

        known = ", ".join(sorted(PRESETS))
        raise PresetNotFoundError(
            f"unknown preset '{name}'. Known presets: {known}"
        )
    return preset
