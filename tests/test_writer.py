"""Tests for atomic writes and the overwrite guard."""

import pytest

from containergen.errors import FileExistsError_
from containergen.writer import plan_writes, write_atomic


def test_write_atomic_creates_file(tmp_path):
    target = tmp_path / "Dockerfile"
    write_atomic(target, "FROM x\n")
    assert target.read_text() == "FROM x\n"
    # No temp files left behind.
    assert list(tmp_path.iterdir()) == [target]


def test_write_atomic_replaces_existing_file(tmp_path):
    target = tmp_path / "Dockerfile"
    target.write_text("old\n")
    write_atomic(target, "new\n")
    assert target.read_text() == "new\n"


def test_plan_writes_refuses_existing_without_force(tmp_path):
    (tmp_path / "Dockerfile").write_text("existing\n")
    with pytest.raises(FileExistsError_) as exc:
        plan_writes(tmp_path, {"Dockerfile": "new\n"}, force=False)
    assert "Dockerfile" in str(exc.value)
    # The existing file is untouched.
    assert (tmp_path / "Dockerfile").read_text() == "existing\n"


def test_plan_writes_allows_force(tmp_path):
    (tmp_path / "Dockerfile").write_text("existing\n")
    assert plan_writes(tmp_path, {"Dockerfile": "new\n"}, force=True)


def test_plan_writes_ok_when_nothing_exists(tmp_path):
    assert plan_writes(tmp_path, {"Dockerfile": "x\n"}, force=False) == []
