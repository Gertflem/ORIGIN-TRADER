"""Mechanical safety guard: no trading, and MetaTrader5 only inside its adapter.

These tests read the source code of the package. They fail the build if any
file other than the MT5 adapter imports MetaTrader5, if the adapter uses a
function outside a fixed read-only list, or if any file mentions trade-placing
functions. This is how "OBSERVE-only" is enforced in code, not just in prose.
"""

import ast
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "origin_trader"
ADAPTER_FILE = "mt5_adapter.py"
MT5_MODULE = "MetaTrader5"
MT5_ALIAS = "mt5"

ALLOWED_MT5_NAMES = {
    "initialize",
    "shutdown",
    "last_error",
    "terminal_info",
    "account_info",
    "symbol_select",
    "symbol_info",
    "symbol_info_tick",
    "copy_rates_from_pos",
    "TIMEFRAME_M5",
    "TIMEFRAME_H1",
    "ACCOUNT_TRADE_MODE_DEMO",
}

FORBIDDEN_TEXT = (
    "order_send",
    "ordersend",
    "order_check",
    "ordercheck",
    "order_calc",
    "trade_action",
    "trade_request",
)


def find_violations(file_name: str, source: str) -> list[str]:
    """Return a list of rule violations for one source file."""

    problems = []
    lowered = source.lower()
    for token in FORBIDDEN_TEXT:
        if token in lowered:
            problems.append(f"{file_name}: mentions forbidden trading name {token!r}")

    tree = ast.parse(source)
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    is_adapter = file_name == ADAPTER_FILE
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == MT5_MODULE:
                    if not is_adapter:
                        problems.append(f"{file_name}: imports {MT5_MODULE} outside the adapter")
                    elif alias.asname != MT5_ALIAS:
                        problems.append(f"{file_name}: must use 'import {MT5_MODULE} as {MT5_ALIAS}'")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == MT5_MODULE:
                problems.append(f"{file_name}: 'from {MT5_MODULE} import' is not allowed")
        elif is_adapter and isinstance(node, ast.Name) and node.id == MT5_ALIAS:
            parent = parents.get(node)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                problems.append(
                    f"{file_name}: '{MT5_ALIAS}' must only be used as '{MT5_ALIAS}.<name>'"
                )
            elif parent.attr not in ALLOWED_MT5_NAMES:
                problems.append(
                    f"{file_name}: uses {MT5_ALIAS}.{parent.attr}, which is not on the read-only list"
                )
    return problems


class GuardTests(unittest.TestCase):

    def test_package_source_is_found(self):
        files = list(PACKAGE_ROOT.rglob("*.py"))
        self.assertGreaterEqual(len(files), 4, "guard is not scanning the real package")
        self.assertTrue((PACKAGE_ROOT / "market" / ADAPTER_FILE).exists())

    def test_package_obeys_the_read_only_rules(self):
        problems = []
        for path in sorted(PACKAGE_ROOT.rglob("*.py")):
            # utf-8-sig drops the byte-order mark some Windows editors add.
            source = path.read_text(encoding="utf-8-sig")
            problems.extend(find_violations(path.name, source))
        self.assertEqual(problems, [])

    def test_the_guard_catches_violations(self):
        self.assertTrue(find_violations("other.py", "import MetaTrader5 as mt5\n"))
        self.assertTrue(
            find_violations("other.py", "from MetaTrader5 import copy_rates_from_pos\n")
        )
        self.assertTrue(find_violations("other.py", "x = 'order_send'\n"))
        self.assertTrue(
            find_violations(ADAPTER_FILE, "import MetaTrader5 as mt5\nmt5.positions_get()\n")
        )
        dynamic = "import MetaTrader5 as mt5\nf = getattr(mt5, 'x')\n"
        self.assertTrue(find_violations(ADAPTER_FILE, dynamic))
        wrong_alias = "import MetaTrader5 as m\n"
        self.assertTrue(find_violations(ADAPTER_FILE, wrong_alias))

    def test_the_guard_accepts_clean_adapter_code(self):
        clean = "import MetaTrader5 as mt5\nmt5.initialize()\nx = mt5.TIMEFRAME_M5\n"
        self.assertEqual(find_violations(ADAPTER_FILE, clean), [])


if __name__ == "__main__":
    unittest.main()
