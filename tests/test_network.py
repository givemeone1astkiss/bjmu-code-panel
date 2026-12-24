"""Route change detection without modifying adapters or opening sockets."""

import ctypes as ct
import importlib.util
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/network.py"
spec = importlib.util.spec_from_file_location("network", SOURCE)
network = importlib.util.module_from_spec(spec)
spec.loader.exec_module(network)


class RouteTests(unittest.TestCase):
    def test_network_returns_with_unchanged_routes(self):
        watch = network.RouteMonitor()
        states = [True, False, None, True, True]
        with (
            patch.object(network, "_connected", side_effect=states),
            patch.object(network, "_routes", return_value={(0, 0, 1, 2, 10)}),
        ):
            self.assertEqual([watch.changed() for _ in states], [False, False, False, True, False])

    def test_disconnect_recovery_and_vpn_fallback(self):
        default = (0, 0, 1, 2, 10)
        vpn = (10, 255, 3, 4, 5)
        samples = [{default}, set(), set(), {default}, {vpn, default}, {default}, {default}]
        watch = network.RouteMonitor()
        with (
            patch.object(network, "_connected", return_value=None),
            patch.object(network, "_routes", side_effect=samples),
        ):
            self.assertEqual(
                [watch.changed() for _ in samples], [False, False, False, True, True, True, False]
            )

    def test_unavailable_table_keeps_last_baseline(self):
        default = {(0, 0, 1, 2, 10)}
        samples = [None, default, OSError(), default, None, {(0, 0, 1, 2, 20)}]
        watch = network.RouteMonitor()
        with (
            patch.object(network, "_connected", return_value=None),
            patch.object(network, "_routes", side_effect=samples),
        ):
            self.assertEqual(
                [watch.changed() for _ in samples], [False, False, False, False, False, True]
            )
        with patch.object(network, "os", SimpleNamespace(name="posix")):
            self.assertFalse(watch.changed())

    def test_windows_table_ignores_row_order_and_age(self):
        def row(interface, age):
            return struct.pack("<14I", 0, 0, 0, 7, interface, 4, 3, age, 0, 20, 0, 0, 0, 0)

        def read(buf, size, ordered):
            if buf is None:
                ct.cast(size, ct.POINTER(ct.c_uint32))[0] = 4 + len(rows)
                return 122
            buf.raw = struct.pack("<I", 2) + rows
            return 0

        api = Mock()
        api.iphlpapi.GetIpForwardTable.side_effect = read
        watch = network.RouteMonitor()
        with (
            patch.object(network, "os", SimpleNamespace(name="nt")),
            patch.object(network, "_connected", return_value=None),
            patch.object(ct, "windll", api, create=True),
        ):
            rows = row(1, 5) + row(2, 8)
            self.assertFalse(watch.changed())
            rows = row(2, 10) + row(1, 7)
            self.assertFalse(watch.changed())
            rows = row(2, 12) + row(3, 0)
            self.assertTrue(watch.changed())
