"""Detect which framework a project uses, from the files in its directory.

Detection is deliberately boring: look for the marker files each preset
declares, in preset priority order. A project with both package.json and
requirements.txt is treated as Node — the caller can always override with
--preset, and --dry-run shows what was picked before anything is written.
"""

from __future__ import annotations

import json
from pathlib import Path

from .errors import NothingDetectedError, ProjectNotFoundError
from .presets import PRESETS, Preset


def detect_preset(project_dir: Path) -> Preset:
    """Guess the preset for ``project_dir`` from its files.

    Raises NothingDetectedError when nothing matches, listing what was
    looked for so the user can pick a preset by hand.
    """
    if not project_dir.is_dir():
        raise ProjectNotFoundError(
            f"'{project_dir}' does not exist or is not a directory"
        )

    for preset in PRESETS.values():
        if any((project_dir / marker).exists() for marker in preset.markers):
            return preset

    looked_for = sorted(
        marker for preset in PRESETS.values() for marker in preset.markers
    )
    raise NothingDetectedError(
        f"could not detect a framework in '{project_dir}'. "
        f"Looked for: {', '.join(looked_for)}. "
        "Pass --preset explicitly, e.g. --preset node."
    )


def sniff_entrypoint(project_dir: Path, preset: Preset, port: int) -> list[str] | None:
    """Refine the start command from the project's real files.

    Returns None when nothing more specific is known, in which case the
    preset's default start command stands. This is what keeps a Flask app
    from being started with a bare ``python app.py`` when gunicorn is
    already in its requirements, and a Node app from running ``server.js``
    when its package.json says the entry point is somewhere else.

    The port is baked in as a number: Dockerfile exec-form CMD does no
    shell expansion, so a literal ``${PORT}`` there would be passed to the
    app verbatim.
    """
    if preset.name == "node":
        package_json = project_dir / "package.json"
        try:
            data = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        main = data.get("main")
        if isinstance(main, str) and main:
            return ["node", main]
        scripts = data.get("scripts") or {}
        if isinstance(scripts, dict) and scripts.get("start"):
            return ["npm", "start"]
        return None

    if preset.name == "python":
        requirements = project_dir / "requirements.txt"
        text = ""
        if requirements.is_file():
            try:
                text = requirements.read_text(encoding="utf-8").lower()
            except OSError:
                text = ""
        # Pick the most specific runner that is actually installed.
        if "fastapi" in text:
            module = _python_module(project_dir)
            return ["uvicorn", f"{module}:app", "--host", "0.0.0.0", "--port", str(port)]
        if "flask" in text or "gunicorn" in text:
            module = _python_module(project_dir)
            return ["gunicorn", "--bind", f"0.0.0.0:{port}", f"{module}:app"]
        return None

    if preset.name == "go":
        # go build -o /app/server . in the builder already produces the
        # binary; nothing to sniff.
        return None

    return None


def _python_module(project_dir: Path) -> str:
    """Module name for the app file: app.py wins, then main.py, then wsgi.py."""
    for candidate in ("app.py", "main.py", "wsgi.py"):
        if (project_dir / candidate).is_file():
            return candidate[: -len(".py")]
    return "app"


def rust_binary_name(project_dir: Path) -> str | None:
    """Binary name produced by ``cargo build --release``.

    Prefers an explicit [[bin]] name, falls back to the package name.
    Returns None when Cargo.toml is missing or unparseable, and the
    renderer then falls back to ``server``.
    """
    cargo_toml = project_dir / "Cargo.toml"
    if not cargo_toml.is_file():
        return None
    try:
        import tomllib
    except ModuleNotFoundError:  # Python < 3.11
        return None
    try:
        with cargo_toml.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, ValueError):
        return None
    bins = data.get("bin")
    if isinstance(bins, list) and bins:
        first = bins[0]
        if isinstance(first, dict) and isinstance(first.get("name"), str):
            return first["name"]
    package = data.get("package")
    if isinstance(package, dict) and isinstance(package.get("name"), str):
        return package["name"].replace("-", "_")
    return None
