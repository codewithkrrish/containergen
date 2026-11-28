"""Tests for the Dockerfile linter."""

from containergen.lint import lint_dockerfile


def _codes(text):
    return {f.code for f in lint_dockerfile(text)}


def test_clean_dockerfile_passes():
    text = """FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -u 10001 -m appuser
USER appuser
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/')"
CMD ["python", "app.py"]
"""
    assert lint_dockerfile(text) == []


def test_latest_tag_flagged():
    findings = lint_dockerfile("FROM python:latest\n")
    assert "pinned-tag" in _codes("FROM python:latest\n")
    assert any(f.severity == "warning" for f in findings)


def test_untagged_image_flagged():
    assert "pinned-tag" in _codes("FROM python\n")


def test_root_user_is_an_error():
    findings = lint_dockerfile("FROM python:3.12-slim\nUSER root\n")
    by_code = {f.code: f for f in findings}
    assert by_code["runs-as-root"].severity == "error"


def test_missing_user_healthcheck_workdir_all_flagged():
    codes = _codes("FROM node:20-alpine\nCMD [\"node\", \"server.js\"]\n")
    assert {"no-user", "no-healthcheck", "no-workdir"} <= codes


def test_apt_without_cleanup_flagged():
    text = "FROM debian:bookworm-slim\nRUN apt-get update && apt-get install -y curl\n"
    assert "apt-cache" in _codes(text)


def test_apt_with_cleanup_passes():
    text = (
        "FROM debian:bookworm-slim\n"
        "RUN apt-get update && apt-get install -y curl "
        "&& rm -rf /var/lib/apt/lists/*\n"
    )
    assert "apt-cache" not in _codes(text)


def test_add_flagged():
    assert "add-vs-copy" in _codes("FROM alpine:3.19\nADD https://x/y.tar.gz /tmp/\n")


def test_env_copy_is_an_error():
    findings = lint_dockerfile("FROM node:20-alpine\nCOPY .env /app/.env\n")
    by_code = {f.code: f for f in findings}
    assert by_code["env-in-image"].severity == "error"


def test_empty_dockerfile_is_clean():
    assert lint_dockerfile("") == []


def test_stage_name_does_not_confuse_tag_check():
    # "FROM python:3.12-slim AS builder" is pinned; the AS part is not an image.
    assert "pinned-tag" not in _codes("FROM python:3.12-slim AS builder\n")
