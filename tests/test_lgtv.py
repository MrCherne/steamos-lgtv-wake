"""Run with: python3 -m unittest discover tests"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lgtv


def sc2026(buttons, report=0x42):
    return struct.pack("<BBI", report, 1, buttons).ljust(54, b"\0")


def sc2015(buttons):
    return struct.pack("<BBBBIQ", 1, 0, 1, 60, 7, buttons).ljust(64, b"\0")


class ParseReport(unittest.TestCase):
    def test_2026_steam_button(self):
        for product in lgtv.SC_2026:
            for report in (0x42, 0x45, 0x47):
                self.assertEqual(lgtv.parse_report(product, sc2026(0x10000, report)), "down")
                self.assertEqual(lgtv.parse_report(product, sc2026(0xFFFEFFFF, report)), "up")

    def test_2026_connection(self):
        for report in (0x46, 0x79):
            self.assertEqual(lgtv.parse_report(0x1304, bytes([report, 2])), "connect")
            self.assertIsNone(lgtv.parse_report(0x1304, bytes([report, 1])))

    def test_2015(self):
        self.assertEqual(lgtv.parse_report(0x1142, sc2015(0x2000)), "down")
        self.assertEqual(lgtv.parse_report(0x1142, sc2015(0x80)), "up")
        self.assertEqual(lgtv.parse_report(0x1142, bytes([1, 0, 3, 1, 2]).ljust(64, b"\0")), "connect")

    def test_ignores_other_and_short_reports(self):
        for data in (b"", b"\x42", b"\x42\x01\x00", b"\x43" * 20, b"\x01\x00\x03"):
            for product in (0x1304, 0x1142):
                self.assertIsNone(lgtv.parse_report(product, data))


if __name__ == "__main__":
    unittest.main()
