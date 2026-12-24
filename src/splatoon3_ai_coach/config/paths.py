"""Resolve bundled and project-local paths without hardcoding the cwd."""

import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DIAGNOSTIC_ROOT_ENV = "S3_COACH_DIAGNOSTIC_ROOT"


def default_config_path() -> Path:
    """Return the default YAML config shipped with the repository."""
    return PROJECT_ROOT / "configs" / "default.yaml"


def resolve_config_path(path: Path | None = None) -> Path:
    """Resolve an explicit config path or fall back to the project default."""
    if path is None:
        return default_config_path()
    return path.expanduser().resolve()


def configured_diagnostic_root() -> Path | None:
    """Return the protected diagnostic root from the environment, if set.

    An empty value is treated as unset. Pipeline stages receive the resolved
    directory; they do not read the environment themselves.
    """
    value = os.environ.get(DIAGNOSTIC_ROOT_ENV, "").strip()
    if not value:
        return None
    return Path(value).expanduser()


def default_local_diagnostic_root() -> Path:
    """Return the approved local diagnostic directory.

    ``S3_COACH_DIAGNOSTIC_ROOT`` overrides the Mac-local default when set.
    The path is resolved here at the configuration boundary. Pipeline stages
    receive the directory; they do not discover the home directory themselves.
    """
    configured = configured_diagnostic_root()
    if configured is not None:
        return configured
    return Path.home() / "Library" / "Application Support" / "s3-coach" / "diagnostics"
