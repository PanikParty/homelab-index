"""Regression tests for the /api/status key scheme.

collect_status() used to key every probe result as "host:port". g9 carries two
catalog rows on port 8009 (the homelab map and the file share), so whichever
probe finished last silently overwrote the other row and /api/status exported
one row fewer than the catalog contains.

Run: python3 -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402


class StatusKeyTests(unittest.TestCase):
    def setUp(self):
        self._orig_probe = server.probe
        server.probe = lambda url: ("up", "stub")  # no network in tests
        server._cache["at"], server._cache["data"] = 0.0, None

    def tearDown(self):
        server.probe = self._orig_probe
        server._cache["at"], server._cache["data"] = 0.0, None

    def _collect(self):
        return server.collect_status(force=True)["results"]

    def test_one_result_per_catalog_row(self):
        sites = server.load_sites()
        expected = sum(len(h["services"]) for h in sites)
        self.assertEqual(len(self._collect()), expected)

    def test_rows_sharing_a_port_stay_distinct(self):
        results = self._collect()
        keys = [k for k in results if k.startswith("g9:8009:")]
        self.assertEqual(len(keys), 2, keys)
        self.assertEqual(
            sorted(results[k]["name"] for k in keys),
            ["HOMELAB MAP (resource guide)", "Hermes File Share"],
        )

    def test_every_result_names_its_row(self):
        for key, row in self._collect().items():
            self.assertTrue(row["host"], key)
            self.assertTrue(row["name"], key)
            self.assertEqual(row["port"], int(key.split(":")[1]), key)
            self.assertIn(row["state"], {"up", "auth", "redirect", "down", "n/a"}, key)


if __name__ == "__main__":
    unittest.main()
