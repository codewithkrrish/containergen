"""Write generated files safely.

Two rules: never overwrite a file the user already has unless they said
--force, and never leave a half-written file behind if something fails
mid-write. Both are handled here so the CLI never has to think about it.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .errors import FileExistsError_


def plan_writes(
    out_dir: Path, files: dict[str, str], force: bool
) -> list[Path]:
    """Check which files would be written, and refuse to clobber any.

    Returns the list of paths that already exist (empty when nothing is
    in the way). Callers print these in the error message.
    """
    existing = [out_dir / name for name in files if (out_dir / name).exists()]
    if existing and not force:
        raise FileExistsError_(
            "refusing to overwrite existing file(s): "
            + ", ".join(p.name for p in existing)
            + ". Re-run with --force to replace them, or --dry-run to preview."
        )
    return existing


def write_atomic(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` via a temp file + rename.

    A crash mid-write leaves the old file (or nothing) in place, never a
    half-written Dockerfile.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
