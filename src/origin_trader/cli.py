"""Command-line entry point for ORIGIN TRADER.

The OBSERVE startup preflight is side-effect free: it loads and validates
configuration, resolves and classifies the configured database path, prints a
status report, and returns an exit code. It never creates a database or
directory, never opens SQLite, never configures file logging, and never
connects to a broker.
"""

import os
import stat
import tomllib
from pathlib import Path

from . import __version__
from .core.config import (
    AppConfig,
    ConfigError,
    OperatingMode,
    load_config,
)

DEFAULT_CONFIG_PATH = Path("config/default.toml")


def _classify_config_error(exc: ConfigError) -> str:
    """Classify a configuration error for the startup report.

    The existing :func:`load_config` wraps :exc:`OSError` and
    :exc:`tomllib.TOMLDecodeError` in :exc:`ConfigError`, preserving the
    original exception as ``__cause__``. Invalid schema or setting errors are
    raised directly with no cause. This function inspects the cause where it
    permits reliable classification without modifying config.py.
    """

    cause = exc.__cause__

    if isinstance(cause, FileNotFoundError):
        # The configuration file does not exist.
        return "MISSING"

    if isinstance(cause, tomllib.TOMLDecodeError):
        # The configuration file is present but not valid TOML.
        return "INVALID"

    if isinstance(cause, OSError):
        # The configuration file exists but could not be read (for example a
        # permission error). Distinct from a missing file.
        return "UNREADABLE"

    # A ConfigError raised directly (invalid sections, keys, mode, log level,
    # or application name) has no chainable cause.
    return "INVALID"


def _resolve_and_classify_database_path(database_path: Path):
    """Resolve the database path against CWD and classify it with one stat().

    Returns ``(resolved_absolute_path, classification)`` where classification
    is one of ``PRESENT``, ``MISSING``, or ``UNAVAILABLE``.

    Raises :exc:`OSError` or :exc:`ValueError` if the path itself cannot be
    resolved; the caller treats that as an unexpected inspection failure
    (exit code 3).
    """

    resolved = database_path.resolve(strict=False)

    try:
        file_stat = os.stat(resolved)
    except FileNotFoundError:
        return str(resolved), "MISSING"
    except OSError:
        # The path exists but cannot be inspected (for example a permission
        # error on a parent directory) or resolution succeeded but the target
        # cannot be stat'd.
        return str(resolved), "UNAVAILABLE"

    if stat.S_ISREG(file_stat.st_mode):
        # A regular file, including a symlink resolving to a regular file.
        return str(resolved), "PRESENT"

    # A directory, socket, FIFO, device, or other non-regular object.
    return str(resolved), "UNAVAILABLE"


def _build_report(
    *,
    startup_result: str,
    config_result: str,
    app_name: str | None,
    version: str,
    mode: str | None,
    config_path: str | None,
    database_path: str | None,
    database_classification: str | None,
) -> str:
    """Build the human-readable startup report."""

    lines = [
        f"ORIGIN TRADER v{version}",
        "=" * 36,
        f"Startup result    : {startup_result}",
        f"Configuration result : {config_result}",
    ]

    if app_name is not None:
        lines.append(f"Application name  : {app_name}")

    if mode is not None:
        lines.append(f"Operating mode    : {mode}")

    if config_path is not None:
        lines.append(f"Configuration path: {config_path}")

    if database_path is not None:
        lines.append(f"Database path     : {database_path}")

    if database_classification is not None:
        lines.append(
            f"Database path classification : {database_classification}"
        )

    # The preflight never opens SQLite, so database health is never inspected.
    lines.append("Database health status : NOT INSPECTED")
    lines.append("Market connectivity    : NOT CONNECTED")
    lines.append("Order execution: DISABLED")
    lines.append("")

    return "\n".join(lines)


def main() -> int:
    """Run the OBSERVE startup preflight.

    Returns:
        0: valid OBSERVE configuration and path classification completed
           (database may be PRESENT, MISSING, or UNAVAILABLE).
        2: configuration missing, unreadable, invalid, or non-OBSERVE.
        3: unexpected path-resolution or filesystem-inspection failure.
    """

    version = __version__
    config_path_display = str(DEFAULT_CONFIG_PATH.resolve(strict=False))

    # Step 1-2: locate and load configuration using the existing mechanism.
    try:
        config: AppConfig = load_config(DEFAULT_CONFIG_PATH)
    except ConfigError as exc:
        report = _build_report(
            startup_result="FAIL",
            config_result=_classify_config_error(exc),
            app_name=None,
            version=version,
            mode=None,
            config_path=config_path_display,
            database_path=None,
            database_classification=None,
        )
        print(report)
        return 2

    # Step 3: operating mode is OBSERVE. load_config() already rejects every
    # other mode, so a successfully loaded config is guaranteed to be OBSERVE.
    mode_display = f"{config.operating_mode.value} (read-only)"

    # Step 4-5: resolve the database path against CWD and classify it.
    try:
        database_path_display, database_classification = (
            _resolve_and_classify_database_path(config.database_path)
        )
    except (OSError, ValueError) as exc:
        # Unexpected path-resolution or inspection failure that cannot be
        # safely classified: fail closed.
        report = _build_report(
            startup_result="FAIL",
            config_result="VALID",
            app_name=config.app_name,
            version=version,
            mode=mode_display,
            config_path=config_path_display,
            database_path=str(config.database_path),
            database_classification=None,
        )
        print(report)
        return 3

    # Step 6-7: report and exit successfully.
    report = _build_report(
        startup_result="PASS",
        config_result="VALID",
        app_name=config.app_name,
        version=version,
        mode=mode_display,
        config_path=config_path_display,
        database_path=database_path_display,
        database_classification=database_classification,
    )
    print(report)
    return 0
