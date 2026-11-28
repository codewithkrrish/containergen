"""Tests for the Dockerfile / .dockerignore / compose rendering."""

from containergen.presets import get_preset
from containergen.render import (
    RenderOptions,
    render_compose,
    render_dockerfile,
    render_dockerignore,
)


def _opts(preset_name, **kwargs):
    kwargs.setdefault("port", get_preset(preset_name).port)
    return RenderOptions(**kwargs)


def test_node_dockerfile_is_multistage_and_non_root():
    text = render_dockerfile(
        get_preset("node"),
        _opts("node", existing_manifests={"package.json", "package-lock.json"}),
    )
    assert "FROM node:20-alpine AS builder" in text
    assert "npm ci --omit=dev" in text
    assert "USER appuser" in text
    assert "HEALTHCHECK" in text
    assert "EXPOSE 3000" in text


def test_node_without_lockfile_uses_npm_install():
    text = render_dockerfile(
        get_preset("node"), _opts("node", existing_manifests={"package.json"})
    )
    assert "npm install --omit=dev" in text
    assert "package-lock.json" not in text  # COPY of a missing file fails builds


def test_python_uses_venv_so_deps_survive_the_stage_split():
    text = render_dockerfile(
        get_preset("python"),
        _opts("python", existing_manifests={"requirements.txt"}),
    )
    assert "python -m venv /app/.venv" in text
    assert "/app/.venv/bin/pip install --no-cache-dir -r requirements.txt" in text
    assert "COPY --from=builder /app/.venv /app/.venv" in text
    assert 'ENV PATH="/app/.venv/bin:$PATH"' in text


def test_python_pyproject_only_installs_the_project():
    text = render_dockerfile(
        get_preset("python"),
        _opts("python", existing_manifests={"pyproject.toml"}),
    )
    assert "/app/.venv/bin/pip install --no-cache-dir ." in text
    assert "requirements.txt" not in text


def test_go_builds_static_binary():
    text = render_dockerfile(
        get_preset("go"), _opts("go", existing_manifests={"go.mod"})
    )
    assert "CGO_ENABLED=0 go build" in text
    assert "COPY --from=builder /app/server /app/server" in text
    assert 'CMD ["/app/server"]' in text


def test_rust_copies_the_real_binary_name():
    text = render_dockerfile(
        get_preset("rust"),
        _opts("rust", existing_manifests={"Cargo.toml"}, binary_name="my_api"),
    )
    assert "COPY --from=builder /app/target/release/my_api /app/server" in text
    assert "cargo build --release" in text
    # bookworm-slim has no curl, so the Dockerfile must install it.
    assert "apt-get install -y --no-install-recommends curl" in text
    assert "rm -rf /var/lib/apt/lists/*" in text


def test_static_runs_nginx_as_non_root_on_app_port():
    text = render_dockerfile(get_preset("static"), _opts("static", port=8080))
    assert "FROM nginx:alpine" in text
    assert "USER nginx" in text
    assert "EXPOSE 8080" in text
    assert "listen 8080;" in text


def test_exec_cmd_never_contains_unexpanded_port_variable():
    # ${PORT} in an exec-form CMD would be passed literally to the app.
    for name in ("node", "python", "go", "rust"):
        text = render_dockerfile(
            get_preset(name),
            _opts(name, existing_manifests=set(), start_command=["run", "--port", "5000"]),
        )
        assert "${PORT}" not in text.split("CMD")[-1]
        assert "5000" in text


def test_version_override_rewrites_the_tag():
    text = render_dockerfile(
        get_preset("python"),
        _opts("python", version="3.11", existing_manifests={"requirements.txt"}),
    )
    assert "FROM python:3.11-slim AS builder" in text
    assert "FROM python:3.11-slim" in text


def test_base_override_wins_over_everything():
    text = render_dockerfile(
        get_preset("node"),
        _opts("node", base_image="node:22-bookworm-slim",
              existing_manifests={"package.json"}),
    )
    assert "FROM node:22-bookworm-slim AS builder" in text
    # Debian base, so the user must be created with useradd, not adduser.
    assert "useradd -u 10001" in text
    assert "adduser" not in text


def test_alpine_base_uses_adduser():
    text = render_dockerfile(
        get_preset("go"), _opts("go", existing_manifests={"go.mod"})
    )
    assert "adduser -D -u 10001 appuser" in text


def test_env_vars_are_baked_in():
    text = render_dockerfile(
        get_preset("node"),
        _opts("node", existing_manifests={"package.json"},
              env={"NODE_ENV": "production"}),
    )
    assert "ENV NODE_ENV=production" in text
    assert "ENV PORT=3000" in text


def test_dockerignore_covers_git_env_and_venv():
    text = render_dockerignore(get_preset("python"))
    for entry in (".git", ".env", ".venv", "__pycache__", "Dockerfile"):
        assert entry in text
    assert "node_modules" not in text  # python preset has no node entries


def test_dockerignore_node_entries():
    text = render_dockerignore(get_preset("node"))
    assert "node_modules" in text


def test_compose_has_healthcheck_and_env():
    text = render_compose(
        get_preset("node"),
        _opts("node", image_name="my-api", env={"NODE_ENV": "production"}),
    )
    assert "image: my-api:latest" in text
    assert '"3000:3000"' in text
    assert "restart: unless-stopped" in text
    assert 'NODE_ENV: "production"' in text
    assert "healthcheck:" in text


def test_compose_without_env_has_no_environment_block():
    text = render_compose(get_preset("static"), _opts("static", port=8080))
    assert "environment:" not in text


def test_compose_healthcheck_is_valid_yaml_flow_scalar():
    # The Python healthcheck contains double quotes; a naive "..." wrap
    # would produce invalid YAML. The test line must parse as JSON (YAML
    # flow scalars share JSON's quoting rules).
    import json

    text = render_compose(get_preset("python"), _opts("python"))
    test_line = next(
        line.strip() for line in text.splitlines() if line.strip().startswith("test:")
    )
    parsed = json.loads(test_line[len("test: "):])
    assert parsed[0] == "CMD-SHELL"
    assert parsed[1] == (
        "python -c \"import urllib.request; "
        "urllib.request.urlopen('http://127.0.0.1:8000/')\""
    )
