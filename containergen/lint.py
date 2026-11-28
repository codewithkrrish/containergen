"""Lint an existing Dockerfile for the mistakes I keep seeing in reviews.

This is a small, honest checker, not a full static analyser: each check is
one pattern I can explain in a sentence, with a severity and a fix. It
exists because generating a good Dockerfile is only half the job — most
projects already have one, and it is usually the one that needs help.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Finding:
    """One lint result: where it is, how bad it is, and what to do."""

    line: int
    severity: str  # "error" or "warning"
    code: str
    message: str
    fix: str

    def format(self) -> str:
        return (
            f"{self.line}:{self.severity}: [{self.code}] {self.message} "
            f"Fix: {self.fix}"
        )


def lint_dockerfile(text: str) -> list[Finding]:
    """Check ``text`` and return every finding, in line order."""
    findings: list[Finding] = []
    lines = text.splitlines()
    seen_user = False
    seen_from = False
    seen_healthcheck = False
    seen_workdir = False

    for index, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        upper = line.upper()

        if upper.startswith("FROM "):
            seen_from = True
            # FROM [--platform=...] <image> [AS <stage>]
            tokens = [t for t in line.split()[1:] if not t.startswith("--")]
            image = tokens[0] if tokens else ""
            if image.endswith(":latest") or ":" not in image:
                findings.append(
                    Finding(
                        index,
                        "warning",
                        "pinned-tag",
                        f"base image '{image}' is unpinned — 'latest' moves under you.",
                        "Pin a version, e.g. python:3.12-slim.",
                    )
                )
        elif upper.startswith("USER "):
            seen_user = True
            if line.split(None, 1)[1].strip().lower() == "root":
                findings.append(
                    Finding(
                        index,
                        "error",
                        "runs-as-root",
                        "Container runs as root.",
                        "Add a non-root user and switch with USER before the CMD.",
                    )
                )
        elif upper.startswith("HEALTHCHECK"):
            seen_healthcheck = True
        elif upper.startswith("WORKDIR"):
            seen_workdir = True
        elif upper.startswith("RUN ") and "apt-get update" in line:
            # apt-get update without a matching cleanup in the same layer
            # leaves the package lists in the image, sometimes 10s of MB.
            if "rm -rf /var/lib/apt/lists" not in line:
                findings.append(
                    Finding(
                        index,
                        "warning",
                        "apt-cache",
                        "apt-get update without cleaning /var/lib/apt/lists in the same RUN.",
                        "Append '&& rm -rf /var/lib/apt/lists/*' to the same RUN.",
                    )
                )
        elif upper.startswith("ADD "):
            findings.append(
                Finding(
                    index,
                    "warning",
                    "add-vs-copy",
                    "ADD fetches remote URLs and unpacks archives — surprising behaviour.",
                    "Use COPY unless you actually need ADD's URL/archive handling.",
                )
            )
        elif upper.startswith("COPY ") and ".env" in line:
            findings.append(
                Finding(
                    index,
                    "error",
                    "env-in-image",
                    ".env file is copied into the image — secrets end up in the image layers.",
                    "Remove it from the COPY and pass secrets at runtime instead.",
                )
            )

    if seen_from and not seen_user:
        findings.append(
            Finding(
                len(lines),
                "warning",
                "no-user",
                "No USER instruction — the container runs as root by default.",
                "Create a user (useradd/adduser) and add 'USER <name>'.",
            )
        )
    if seen_from and not seen_healthcheck:
        findings.append(
            Finding(
                len(lines),
                "warning",
                "no-healthcheck",
                "No HEALTHCHECK — orchestrators cannot tell a hung app from a healthy one.",
                "Add a HEALTHCHECK that hits the app's real endpoint.",
            )
        )
    if seen_from and not seen_workdir:
        findings.append(
            Finding(
                len(lines),
                "warning",
                "no-workdir",
                "No WORKDIR — relative paths in later steps depend on the image default.",
                "Add 'WORKDIR /app' near the top.",
            )
        )
    return findings
