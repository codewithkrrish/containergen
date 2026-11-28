"""Command-line interface — thin on purpose.

All real work lives in detect.py, render.py, lint.py and writer.py. This
module only parses flags, asks the user the occasional question, and turns
errors into one-line messages on stderr with the right exit code.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from . import __version__
from .detect import detect_preset, rust_binary_name, sniff_entrypoint
from .errors import ContainerGenError, InvalidOptionError
from .lint import lint_dockerfile
from .presets import get_preset, list_presets
from .render import (
    RenderOptions,
    render_compose,
    render_dockerfile,
    render_dockerignore,
)
from .writer import plan_writes, write_atomic

SUBCOMMANDS = ("generate", "lint", "presets")

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_ENV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def _sanitise_name(raw: str) -> str:
    """Turn a directory name into a valid image/service name."""
    name = raw.strip().lower().replace(" ", "-").replace("_", "-")
    name = re.sub(r"[^a-z0-9_.-]", "", name).strip(".-")
    return name or "app"


def _parse_env(pairs: list[str]) -> dict[str, str]:
    """Parse --env KEY=VALUE pairs, rejecting anything malformed."""
    env: dict[str, str] = {}
    for pair in pairs:
        match = _ENV_RE.match(pair)
        if not match:
            raise InvalidOptionError(
                f"bad --env value '{pair}': expected KEY=VALUE, "
                "with KEY starting with a letter or underscore"
            )
        env[match.group(1)] = match.group(2)
    return env


def _prompt(text: str, default: str) -> str:
    """Ask one question, accepting Enter for the default."""
    answer = input(f"{text} [{default}]: ").strip()
    return answer or default


def _interactive_preset() -> str:
    """Let the user pick a preset by number."""
    presets = list_presets()
    print("No framework detected. Pick one:")
    for index, preset in enumerate(presets, start=1):
        print(f"  {index}. {preset.name} — {preset.description}")
    while True:
        choice = input("Preset number: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(presets):
            return presets[int(choice) - 1].name
        print(f"Enter a number between 1 and {len(presets)}.")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="containergen",
        description=(
            "Generate a production-ready Dockerfile, .dockerignore and "
            "docker-compose.yml for your project."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    gen = sub.add_parser(
        "generate",
        help="Generate Docker files for a project (the default command)",
        description="Generate Dockerfile, .dockerignore and docker-compose.yml.",
    )
    gen.add_argument(
        "path", nargs="?", default=".",
        help="project directory (default: current directory)",
    )
    gen.add_argument("--preset", help="framework preset: node, python, go, rust, static")
    gen.add_argument("--port", type=int, help="port the app listens on (default: preset default)")
    gen.add_argument("--name", help="image and service name (default: project directory name)")
    gen.add_argument("--version-tag", dest="version", metavar="VERSION",
                     help="runtime version, e.g. --version-tag 3.11 for Python")
    gen.add_argument("--base", help="override the base image for both stages")
    gen.add_argument("--env", action="append", default=[],
                     metavar="KEY=VALUE",
                     help="environment variable to bake in (repeatable)")
    gen.add_argument("--out", help="write files here instead of the project directory")
    gen.add_argument("--force", action="store_true",
                     help="overwrite existing Dockerfile / compose / dockerignore")
    gen.add_argument("--dry-run", action="store_true",
                     help="print the files instead of writing them")
    gen.add_argument("--no-compose", action="store_true",
                     help="skip docker-compose.yml")
    gen.add_argument("--no-dockerignore", action="store_true",
                     help="skip .dockerignore")
    gen.add_argument("--interactive", action="store_true",
                     help="ask for preset, port and name instead of detecting")

    lint = sub.add_parser(
        "lint",
        help="Check an existing Dockerfile for common mistakes",
        description="Check an existing Dockerfile for common mistakes.",
    )
    lint.add_argument("dockerfile", help="path to the Dockerfile to check")

    sub.add_parser(
        "presets",
        help="List the available framework presets",
        description="List the available framework presets.",
    )
    return parser


def _generate(args: argparse.Namespace) -> int:
    project_dir = Path(args.path)
    if not project_dir.is_dir():
        raise ContainerGenError(
            f"'{project_dir}' does not exist or is not a directory"
        )

    if args.preset:
        preset = get_preset(args.preset)
        detected = False
    elif args.interactive:
        preset = get_preset(_interactive_preset())
        detected = False
    else:
        try:
            preset = detect_preset(project_dir)
            detected = True
        except ContainerGenError:
            if sys.stdin.isatty():
                preset = get_preset(_interactive_preset())
                detected = False
            else:
                raise

    port = args.port if args.port is not None else preset.port
    if args.interactive and args.port is None:
        port = int(_prompt("Port the app listens on", str(preset.port)))
    if not 1 <= port <= 65535:
        raise InvalidOptionError(f"port {port} is out of range (1-65535)")

    image_name = args.name or _sanitise_name(project_dir.resolve().name)
    if args.interactive and args.name is None:
        image_name = _sanitise_name(
            _prompt("Image / service name", image_name)
        )
    if not _NAME_RE.match(image_name):
        raise InvalidOptionError(
            f"name '{image_name}' is not a valid image name: use lowercase "
            "letters, digits, '.', '_' or '-', starting with a letter or digit"
        )

    env = _parse_env(args.env)
    start = sniff_entrypoint(project_dir, preset, port)
    existing_manifests = {
        name for name in preset.manifest_files if (project_dir / name).is_file()
    }
    opts = RenderOptions(
        port=port,
        image_name=image_name,
        version=args.version,
        base_image=args.base,
        env=env,
        start_command=start,
        existing_manifests=existing_manifests,
        binary_name=rust_binary_name(project_dir) if preset.name == "rust" else None,
    )

    files: dict[str, str] = {"Dockerfile": render_dockerfile(preset, opts)}
    if not args.no_dockerignore:
        files[".dockerignore"] = render_dockerignore(preset)
    if not args.no_compose:
        files["docker-compose.yml"] = render_compose(preset, opts)

    out_dir = Path(args.out) if args.out else project_dir

    if args.dry_run:
        print(f"# containergen: preset '{preset.name}'"
              + (" (detected)" if detected else ""))
        for name, content in files.items():
            print(f"\n# --- {name} (would write to {out_dir / name}) ---")
            print(content, end="")
        return 0

    plan_writes(out_dir, files, args.force)
    for name, content in files.items():
        write_atomic(out_dir / name, content)

    print(f"containergen: wrote {len(files)} file(s) to {out_dir} "
          f"(preset: {preset.name})")
    for name in files:
        print(f"  {name}")
    print()
    print("Next steps:")
    print(f"  docker build -t {image_name} {out_dir}")
    if not args.no_compose:
        print(f"  docker compose -f {out_dir / 'docker-compose.yml'} up --build")
    return 0


def _lint(args: argparse.Namespace) -> int:
    path = Path(args.dockerfile)
    if not path.is_file():
        raise ContainerGenError(f"'{path}' does not exist or is not a file")
    findings = lint_dockerfile(path.read_text(encoding="utf-8"))
    if not findings:
        print(f"{path}: clean — no issues found.")
        return 0
    errors = 0
    for finding in findings:
        print(finding.format())
        if finding.severity == "error":
            errors += 1
    print(f"\n{len(findings)} issue(s): {errors} error(s), "
          f"{len(findings) - errors} warning(s).")
    return 1 if errors else 0


def _presets(_args: argparse.Namespace) -> int:
    for preset in list_presets():
        print(f"{preset.name}")
        print(f"  {preset.description}")
        print(f"  Detects: {', '.join(preset.markers)} — default port {preset.port}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns the process exit code."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    # `generate` is the default command: `containergen .` means generate.
    if args_list and args_list[0] not in SUBCOMMANDS + ("-h", "--help", "--version"):
        args_list.insert(0, "generate")

    parser = _build_parser()
    args = parser.parse_args(args_list)

    try:
        if args.command == "lint":
            return _lint(args)
        if args.command == "presets":
            return _presets(args)
        return _generate(args)
    except ContainerGenError as exc:
        print(f"containergen: error: {exc}", file=sys.stderr)
        return exc.exit_code
    except ValueError as exc:
        # int() on a bad --port value lands here via argparse's type=, but
        # a bad interactive port answer can also surface as ValueError.
        print(f"containergen: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
