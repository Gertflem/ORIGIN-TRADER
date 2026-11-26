"""Tests for the side-effect-free OBSERVE startup preflight.

Tests use isolated temporary directories and manipulate the current working
directory because ``main()`` locates configuration via the default relative
path ``config/default.toml``.
"""

import os
import stat
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from origin_trader import __version__
from origin_trader.cli import DEFAULT_CONFIG_PATH, main
from origin_trader.core.config import ConfigError

VALID_CONFIG = (
    '[application]\nname = "ORIGIN TRADER"\nmode = "OBSERVE"\n'
    "\n[logging]\nlevel = \"INFO\"\n"
    "\n[storage]\ndatabase = \"data/origin_trader.sqlite3\"\n"
)


class StartupTests(unittest.TestCase):

    def setUp(self):
        self._original_cwd = os.getcwd()
        self._tempdir = TemporaryDirectory()
        os.chdir(self._tempdir.name)

    def tearDown(self):
        os.chdir(self._original_cwd)
        self._tempdir.cleanup()

    def _write_config(self, content: str, name: str = "default.toml") -> Path:
        config_dir = Path(self._tempdir.name) / "config"
        config_dir.mkdir(parents=True, exist_ok=True)
        path = config_dir / name
        path.write_text(content, encoding="utf-8")
        return path

    def _run_main(self):
        output = StringIO()
        with redirect_stdout(output):
            result = main()
        return result, output.getvalue()

    def test_version(self):
        self.assertEqual(__version__, "0.1.0")

    def test_valid_observe_configuration_passes(self):
        self._write_config(VALID_CONFIG)

        result, output = self._run_main()

        self.assertEqual(result, 0)
        self.assertIn("PASS", output)
        self.assertIn("VALID", output)
        self.assertIn("OBSERVE (read-only)", output)
        self.assertIn("NOT CONNECTED", output)
        self.assertIn("Order execution: DISABLED", output)
        self.assertIn("NOT INSPECTED", output)

    def test_missing_configuration_fails(self):
        # No config/default.toml exists in the isolated directory.
        result, output = self._run_main()

        self.assertEqual(result, 2)
        self.assertIn("FAIL", output)
        self.assertIn("MISSING", output)

    def test_unreadable_configuration_fails(self):
        self._write_config(VALID_CONFIG)

        # Deterministic exception injection; does not rely on Windows file
        # permissions, which make a genuine unreadable-file test unreliable.
        with mock.patch("pathlib.Path.open", side_effect=PermissionError("unreadable")):
            result, output = self._run_main()

        self.assertEqual(result, 2)
        self.assertIn("FAIL", output)
        self.assertIn("UNREADABLE", output)

    def test_invalid_toml_fails(self):
        self._write_config("not valid toml [[[")

        result, output = self._run_main()

        self.assertEqual(result, 2)
        self.assertIn("FAIL", output)
        self.assertIn("INVALID", output)

    def test_non_observe_mode_fails_closed(self):
        self._write_config(
            '[application]\nname = "X"\nmode = "LIVE"\n'
            "\n[logging]\nlevel = \"INFO\"\n"
            "\n[storage]\ndatabase = \"x.sqlite3\"\n"
        )

        result, output = self._run_main()

        self.assertEqual(result, 2)
        self.assertIn("FAIL", output)
        self.assertIn("INVALID", output)

    def test_invalid_required_settings_fail(self):
        self._write_config(
            '[application]\nname = "X"\nmode = "OBSERVE"\n'
            "\n[logging]\nlevel = \"BOGUS\"\n"
            "\n[storage]\ndatabase = \"x.sqlite3\"\n"
        )

        result, output = self._run_main()

        self.assertEqual(result, 2)
        self.assertIn("FAIL", output)
        self.assertIn("INVALID", output)

    def test_present_database_path_classified_present(self):
        self._write_config(VALID_CONFIG)
        database = Path(self._tempdir.name) / "data" / "origin_trader.sqlite3"
        database.parent.mkdir(parents=True, exist_ok=True)
        database.write_bytes(b"\x00" * 16)

        result, output = self._run_main()

        self.assertEqual(result, 0)
        self.assertIn("PASS", output)
        self.assertIn("PRESENT", output)
        self.assertIn("NOT INSPECTED", output)

    def test_missing_database_path_classified_missing(self):
        self._write_config(VALID_CONFIG)

        result, output = self._run_main()

        self.assertEqual(result, 0)
        self.assertIn("PASS", output)
        self.assertIn("MISSING", output)
        self.assertIn("NOT INSPECTED", output)

    def test_directory_at_database_path_classified_unavailable(self):
        self._write_config(
            '[application]\nname = "ORIGIN TRADER"\nmode = "OBSERVE"\n'
            "\n[logging]\nlevel = \"INFO\"\n"
            "\n[storage]\ndatabase = \"data\"\n"
        )
        (Path(self._tempdir.name) / "data").mkdir(parents=True, exist_ok=True)

        result, output = self._run_main()

        self.assertEqual(result, 0)
        self.assertIn("PASS", output)
        self.assertIn("UNAVAILABLE", output)
        self.assertIn("NOT INSPECTED", output)

    def test_relative_database_path_resolved_against_cwd(self):
        self._write_config(VALID_CONFIG)
        database = Path(self._tempdir.name) / "data" / "origin_trader.sqlite3"

        result, output = self._run_main()

        self.assertEqual(result, 0)
        self.assertIn(str(database), output)

    def test_reported_paths_are_absolute(self):
        self._write_config(VALID_CONFIG)

        result, output = self._run_main()

        self.assertEqual(result, 0)
        config_path_line = [line for line in output.splitlines()
                            if line.startswith("Configuration path:")]
        database_path_line = [line for line in output.splitlines()
                              if line.startswith("Database path     :")]
        self.assertTrue(config_path_line)
        self.assertTrue(database_path_line)
        config_value = config_path_line[0].split(":", 1)[1].strip()
        database_value = database_path_line[0].split(":", 1)[1].strip()
        self.assertTrue(Path(config_value).is_absolute())
        self.assertTrue(Path(database_value).is_absolute())

    def test_no_file_or_directory_creation(self):
        self._write_config(VALID_CONFIG)

        before = {
            entry.relative_to(self._tempdir.name)
            for entry in Path(self._tempdir.name).rglob("*")
        }

        result, output = self._run_main()

        after = {
            entry.relative_to(self._tempdir.name)
            for entry in Path(self._tempdir.name).rglob("*")
        }

        self.assertEqual(result, 0)
        self.assertEqual(before, after)

    def test_no_sqlite_connection_or_constructor_invocation(self):
        self._write_config(VALID_CONFIG)

        with mock.patch("sqlite3.connect") as connect_mock, mock.patch(
            "origin_trader.storage.sqlite_store.SQLiteStore"
        ) as store_mock:
            result, output = self._run_main()

        self.assertEqual(result, 0)
        connect_mock.assert_not_called()
        store_mock.assert_not_called()

    def test_no_file_logging_or_log_directory_creation(self):
        self._write_config(VALID_CONFIG)

        with mock.patch(
            "origin_trader.core.logging.configure_logging"
        ) as logging_mock:
            result, output = self._run_main()

        self.assertEqual(result, 0)
        logging_mock.assert_not_called()
        self.assertFalse((Path(self._tempdir.name) / "logs").exists())

    def test_stable_output_and_exit_codes(self):
        self._write_config(VALID_CONFIG)

        first_result, first_output = self._run_main()
        second_result, second_output = self._run_main()

        self.assertEqual(first_result, second_result)
        self.assertEqual(first_output, second_output)


if __name__ == "__main__":
    unittest.main()
