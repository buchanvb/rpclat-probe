"""Tests for endpoint parsing, block decoding, lag maths, and storage."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rpclat import probe


class EndpointFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, text):
        path = self.dir / "endpoints.txt"
        path.write_text(text, encoding="utf-8")
        return path

    def test_skips_comments_and_blank_lines(self):
        path = self.write("# local nodes\n\nlocal http://127.0.0.1:8545\nbackup http://127.0.0.1:9545\n")
        names = [endpoint.name for endpoint in probe.load_endpoints(path)]
        self.assertEqual(names, ["local", "backup"])

    def test_rejects_single_column_line(self):
        with self.assertRaises(probe.ProbeError):
            probe.load_endpoints(self.write("local\n"))

    def test_rejects_file_without_entries(self):
        with self.assertRaises(probe.ProbeError):
            probe.load_endpoints(self.write("# nothing configured\n"))


class ParseBlockTest(unittest.TestCase):
    def test_hex_quantity(self):
        self.assertEqual(probe.parse_block("0x1f4"), 500)

    def test_plain_integer(self):
        self.assertEqual(probe.parse_block(42), 42)

    def test_rejects_text(self):
        with self.assertRaises(probe.ProbeError):
            probe.parse_block("latest")


class ProbeEndpointTest(unittest.TestCase):
    def test_mixes_success_and_failure(self):
        endpoint = probe.Endpoint("local", "http://127.0.0.1:8545")
        replies = iter(["0x10", probe.ProbeError("boom"), "0x12"])
        ticks = iter([0.0, 0.05, 1.0, 1.2, 2.0, 2.4])

        def fake_call(url, method, timeout, request_id):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        with mock.patch.object(probe, "rpc_call", side_effect=fake_call):
            report = probe.probe_endpoint(endpoint, samples=3, clock=ticks.__next__)

        self.assertEqual(report.failures, 1)
        self.assertEqual(report.block, 18)
        self.assertAlmostEqual(report.median_ms, 225.0)
        self.assertEqual(len(report.samples), 3)

    def test_median_is_none_without_successes(self):
        endpoint = probe.Endpoint("dead", "http://127.0.0.1:8545")
        with mock.patch.object(probe, "rpc_call", side_effect=probe.ProbeError("refused")):
            report = probe.probe_endpoint(endpoint, samples=2)
        self.assertIsNone(report.median_ms)
        self.assertIsNone(report.block)


class BlockLagTest(unittest.TestCase):
    def test_compares_against_freshest_head(self):
        fresh = probe.EndpointReport(
            probe.Endpoint("fresh", "http://127.0.0.1:8545"), [probe.Sample(True, 10.0, 900)]
        )
        stale = probe.EndpointReport(
            probe.Endpoint("stale", "http://127.0.0.1:9545"), [probe.Sample(True, 10.0, 897)]
        )
        dead = probe.EndpointReport(
            probe.Endpoint("dead", "http://127.0.0.1:10545"), [probe.Sample(False, 10.0, None, "refused")]
        )
        lag = probe.block_lag([fresh, stale, dead])
        self.assertEqual(lag, {"fresh": 0, "stale": 3, "dead": None})

    def test_all_dead_returns_none(self):
        dead = probe.EndpointReport(
            probe.Endpoint("dead", "http://127.0.0.1:8545"), [probe.Sample(False, 1.0, None, "refused")]
        )
        self.assertEqual(probe.block_lag([dead]), {"dead": None})


class StoreSamplesTest(unittest.TestCase):
    def test_appends_rows_across_runs(self):
        report = probe.EndpointReport(
            probe.Endpoint("local", "http://127.0.0.1:8545"),
            [probe.Sample(True, 12.5, 700)],
        )
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "probes.sqlite"
            probe.store_samples(db, [report], created_at=1700000000)
            probe.store_samples(db, [report], created_at=1700000060)
            with sqlite3.connect(db) as conn:
                count, latency = conn.execute("SELECT COUNT(*), MAX(latency_ms) FROM samples").fetchone()
        self.assertEqual(count, 2)
        self.assertAlmostEqual(latency, 12.5, places=2)


if __name__ == "__main__":
    unittest.main()
