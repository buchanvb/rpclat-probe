"""Tests for the rpclat command line wrapper."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rpclat import cli, probe


def make_report(name="local", block=100, latencies=(40.0, 60.0), failures=0):
    endpoint = probe.Endpoint(name, "http://127.0.0.1:8545")
    samples = [probe.Sample(True, value, block) for value in latencies]
    samples += [probe.Sample(False, 5.0, None, "timeout") for _ in range(failures)]
    return probe.EndpointReport(endpoint=endpoint, samples=samples)


class TableTest(unittest.TestCase):
    def test_header_and_row(self):
        table = cli.format_table([make_report()], {"local": 0})
        lines = table.splitlines()
        self.assertEqual(lines[0].split(), ["endpoint", "median_ms", "fail", "block", "lag"])
        self.assertIn("local", lines[1])
        self.assertTrue(lines[1].rstrip().endswith("0"))


class PayloadTest(unittest.TestCase):
    def test_rounds_median_and_keeps_lag(self):
        payload = cli.report_payload([make_report(latencies=(40.0, 61.0))], {"local": 3})
        endpoint = payload["endpoints"][0]
        self.assertEqual(endpoint["median_ms"], 50.5)
        self.assertEqual(endpoint["lag"], 3)
        self.assertEqual(len(endpoint["samples"]), 2)


class MainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.endpoints = self.dir / "endpoints.txt"
        self.endpoints.write_text("local http://127.0.0.1:8545\n", encoding="utf-8")

    def test_missing_file_exits_two(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(cli.main([str(self.dir / "absent.txt")]), 2)

    def test_writes_json_report(self):
        target = self.dir / "report.json"
        with mock.patch.object(cli, "probe_endpoint", return_value=make_report()), mock.patch(
            "sys.stdout", new_callable=io.StringIO
        ):
            code = cli.main([str(self.endpoints), "--samples", "2", "--json", str(target)])
        self.assertEqual(code, 0)
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["endpoints"][0]["name"], "local")

    def test_all_failures_exit_three(self):
        report = probe.EndpointReport(
            endpoint=probe.Endpoint("local", "http://127.0.0.1:8545"),
            samples=[probe.Sample(False, 1.0, None, "refused")],
        )
        with mock.patch.object(cli, "probe_endpoint", return_value=report), mock.patch(
            "sys.stdout", new_callable=io.StringIO
        ):
            self.assertEqual(cli.main([str(self.endpoints)]), 3)


if __name__ == "__main__":
    unittest.main()
