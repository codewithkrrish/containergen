"""End-to-end tests for the CLI: generate, lint, presets, and error paths."""

import json
import subprocess
import sys

import pytest

from containergen.cli import main


def _run(*argv):
    """Run main() with argv, capturing stdout/stderr via capsys in tests."""
    return main(list(argv))


def _node_project(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "demo", "main": "index.js"})
    )
    (tmp_path / "index.js").write_text("console.log('hi')\n")
    return tmp_path


def test_generate_writes_all_three_files(tmp_path, capsys):
    project = _node_project(tmp_path)
    assert _run("generate", str(project)) == 0
    assert (project / "Dockerfile").exists()
    assert (project / ".dockerignore").exists()
    assert (project / "docker-compose.yml").exists()
    dockerfile = (project / "Dockerfile").read_text()
    assert 'CMD ["node", "index.js"]' in dockerfile
    out = capsys.readouterr().out
    assert "docker build" in out


def test_generate_defaults_to_current_directory(tmp_path, monkeypatch):
    project = _node_project(tmp_path)
    monkeypatch.chdir(project)
    assert _run("generate") == 0
    assert (project / "Dockerfile").exists()


def test_generate_dry_run_writes_nothing(tmp_path, capsys):
    project = _node_project(tmp_path)
    assert _run("generate", "--dry-run", str(project)) == 0
    assert {p.name for p in project.iterdir()} == {"package.json", "index.js"}
    out = capsys.readouterr().out
    assert "FROM node:20-alpine AS builder" in out


def test_generate_refuses_to_overwrite_without_force(tmp_path, capsys):
    project = _node_project(tmp_path)
    assert _run("generate", str(project)) == 0
    assert _run("generate", str(project)) == 1
    err = capsys.readouterr().err
    assert "refusing to overwrite" in err


def test_generate_force_overwrites(tmp_path):
    project = _node_project(tmp_path)
    assert _run("generate", str(project)) == 0
    (project / "Dockerfile").write_text("hand-edited\n")
    assert _run("generate", "--force", str(project)) == 0
    assert "hand-edited" not in (project / "Dockerfile").read_text()


def test_generate_no_compose_and_no_dockerignore(tmp_path):
    project = _node_project(tmp_path)
    assert _run("generate", "--no-compose", "--no-dockerignore", str(project)) == 0
    assert (project / "Dockerfile").exists()
    assert not (project / "docker-compose.yml").exists()
    assert not (project / ".dockerignore").exists()


def test_generate_explicit_preset_and_port_and_env(tmp_path):
    project = tmp_path
    (project / "app.py").write_text("app = None\n")
    (project / "requirements.txt").write_text("flask==3.0.0\n")
    assert (
        _run(
            "generate", "--preset", "python", "--port", "5000",
            "--name", "my-api", "--env", "FLASK_ENV=production", str(project),
        )
        == 0
    )
    dockerfile = (project / "Dockerfile").read_text()
    assert "EXPOSE 5000" in dockerfile
    assert "ENV FLASK_ENV=production" in dockerfile
    assert "gunicorn" in dockerfile  # flask detected from requirements
    compose = (project / "docker-compose.yml").read_text()
    assert "my-api" in compose


def test_generate_unknown_preset_exits_2(tmp_path, capsys):
    assert _run("generate", "--preset", "cobol", str(tmp_path)) == 2
    assert "unknown preset" in capsys.readouterr().err


def test_generate_bad_env_exits_2(tmp_path, capsys):
    project = _node_project(tmp_path)
    assert _run("generate", "--env", "NOEQUALS", str(project)) == 2
    assert "bad --env" in capsys.readouterr().err


def test_generate_bad_port_exits_2(tmp_path, capsys):
    project = _node_project(tmp_path)
    assert _run("generate", "--port", "99999", str(project)) == 2
    assert "out of range" in capsys.readouterr().err


def test_generate_missing_directory_exits_1(tmp_path, capsys):
    assert _run("generate", str(tmp_path / "nope")) == 1
    assert "does not exist" in capsys.readouterr().err


def test_generate_undetectable_project_exits_2(tmp_path, capsys, monkeypatch):
    # Non-tty stdin so the CLI cannot fall back to interactive prompting.
    monkeypatch.setattr(sys, "stdin", open("/dev/null"))
    assert _run("generate", str(tmp_path)) == 2
    assert "could not detect" in capsys.readouterr().err


def test_generate_out_dir(tmp_path):
    project = _node_project(tmp_path)
    out = tmp_path / "docker"
    assert _run("generate", "--out", str(out), str(project)) == 0
    assert (out / "Dockerfile").exists()
    assert not (project / "Dockerfile").exists()


def test_lint_clean_exits_0(tmp_path, capsys):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(
        "FROM python:3.12-slim\nWORKDIR /app\nUSER appuser\n"
        "HEALTHCHECK CMD true\nCMD [\"python\", \"app.py\"]\n"
    )
    assert _run("lint", str(dockerfile)) == 0
    assert "clean" in capsys.readouterr().out


def test_lint_root_exits_1(tmp_path, capsys):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM python:3.12-slim\nUSER root\n")
    assert _run("lint", str(dockerfile)) == 1
    assert "runs-as-root" in capsys.readouterr().out


def test_lint_warnings_only_exits_0(tmp_path, capsys):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(
        "FROM python:latest\nWORKDIR /app\nUSER appuser\n"
        "HEALTHCHECK CMD true\nCMD [\"python\", \"app.py\"]\n"
    )
    assert _run("lint", str(dockerfile)) == 0
    assert "pinned-tag" in capsys.readouterr().out


def test_lint_missing_file_exits_1(tmp_path, capsys):
    assert _run("lint", str(tmp_path / "Dockerfile")) == 1
    assert "does not exist" in capsys.readouterr().err


def test_presets_lists_all(tmp_path, capsys):
    assert _run("presets") == 0
    out = capsys.readouterr().out
    for name in ("node", "python", "go", "rust", "static"):
        assert name in out


def test_bare_path_is_generate(tmp_path):
    project = _node_project(tmp_path)
    assert _run(str(project)) == 0
    assert (project / "Dockerfile").exists()


def test_version_flag(capsys):
    # argparse --version exits the process via SystemExit(0).
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "containergen" in capsys.readouterr().out
