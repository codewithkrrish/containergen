"""Errors specific to containergen.

Every failure the user can hit gets its own type so the CLI can print a
plain-English message and exit with the right code instead of a traceback.
"""


class ContainerGenError(Exception):
    """Base class for errors we know how to explain to the user."""

    exit_code = 1


class ProjectNotFoundError(ContainerGenError):
    """The target directory does not exist or is not a directory."""


class PresetNotFoundError(ContainerGenError):
    """No preset matches the name (or detection found nothing)."""

    exit_code = 2


class NothingDetectedError(ContainerGenError):
    """Auto-detection found no recognisable project files."""

    exit_code = 2


class FileExistsError_(ContainerGenError):
    """An output file already exists and --force was not given.

    Named with a trailing underscore so it never shadows the builtin
    FileExistsError, which would be confusing in tracebacks.
    """


class InvalidOptionError(ContainerGenError):
    """A flag value is malformed (bad --env pair, bad port, ...)."""

    exit_code = 2
