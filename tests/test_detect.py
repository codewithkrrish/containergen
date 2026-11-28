"""Tests for framework detection and entrypoint sniffing."""

import json

import pytest

from containergen.detect import (
    detect_preset,
    rust_binary_name,
    sniff_entrypoint,
)
from containergen.errors import NothingDetectedError, ProjectNotFoundError
from containergen.presets import get_preset


def test_detect_node_from_package_json(tmp_path):
    (tmp_path / "package.json").write_text('{"name": "x"}')
    assert detect_preset(tmp_path).name == "node"


def test_detect_python_prefers_requirements(tmp_path):
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\n")
    assert detect_preset(tmp_path).name == "python"


def test_detect_go(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/x\n")
    assert detect_preset(tmp_path).name == "go"


def test_detect_rust(tmp_path):
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "x"\n')
    assert detect_preset(tmp_path).name == "rust"


def test_detect_static(tmp_path):
    (tmp_path / "index.html").write_text("<html></html>")
    assert detect_preset(tmp_path).name == "static"


def test_detect_node_wins_when_both_present(tmp_path):
    # A project with both is treated as Node; --preset overrides anyway.
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "requirements.txt").write_text("")
    assert detect_preset(tmp_path).name == "node"


def test_detect_empty_directory_errors(tmp_path):
    with pytest.raises(NothingDetectedError) as exc:
        detect_preset(tmp_path)
    assert "package.json" in str(exc.value)


def test_detect_missing_directory_errors(tmp_path):
    with pytest.raises(ProjectNotFoundError):
        detect_preset(tmp_path / "nope")


def test_sniff_node_main_from_package_json(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"main": "src/index.js"})
    )
    assert sniff_entrypoint(tmp_path, get_preset("node"), 3000) == [
        "node",
        "src/index.js",
    ]


def test_sniff_node_start_script(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"start": "node app.js"}})
    )
    assert sniff_entrypoint(tmp_path, get_preset("node"), 3000) == [
        "npm",
        "start",
    ]


def test_sniff_node_corrupt_package_json(tmp_path):
    (tmp_path / "package.json").write_text("{not json")
    assert sniff_entrypoint(tmp_path, get_preset("node"), 3000) is None


def test_sniff_flask_uses_gunicorn_with_real_port(tmp_path):
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\ngunicorn==21.2.0\n")
    (tmp_path / "app.py").write_text("app = None\n")
    assert sniff_entrypoint(tmp_path, get_preset("python"), 5000) == [
        "gunicorn",
        "--bind",
        "0.0.0.0:5000",
        "app:app",
    ]


def test_sniff_fastapi_uses_uvicorn(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi==0.110.0\n")
    (tmp_path / "main.py").write_text("app = None\n")
    assert sniff_entrypoint(tmp_path, get_preset("python"), 8000) == [
        "uvicorn",
        "main:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
    ]


def test_sniff_plain_python_returns_none(tmp_path):
    (tmp_path / "requirements.txt").write_text("requests==2.31.0\n")
    assert sniff_entrypoint(tmp_path, get_preset("python"), 8000) is None


def test_rust_binary_name_from_package(tmp_path):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "my-cool-service"\nversion = "0.1.0"\n'
    )
    # Cargo turns hyphens into underscores in the binary name.
    assert rust_binary_name(tmp_path) == "my_cool_service"


def test_rust_binary_name_prefers_explicit_bin(tmp_path):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "x"\n\n[[bin]]\nname = "worker"\npath = "src/main.rs"\n'
    )
    assert rust_binary_name(tmp_path) == "worker"


def test_rust_binary_name_missing_file(tmp_path):
    assert rust_binary_name(tmp_path) is None


def test_rust_binary_name_corrupt_file(tmp_path):
    (tmp_path / "Cargo.toml").write_text("this is [not valid")
    assert rust_binary_name(tmp_path) is None
