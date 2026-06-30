"""Command line entry point for the JSON-RPC latency probe."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .probe import DEFAULT_METHOD, ProbeError, block_lag, load_endpoints, probe_endpoint, store_samples


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Measure JSON-RPC latency and block freshness across endpoints.",
    )
    parser.add_argument("endpoints", help="file with 'name url' lines")
    parser.add_argument("--samples", type=int, default=5, help="requests per endpoint (default: 5)")
    parser.add_argument("--method", default=DEFAULT_METHOD, help="JSON-RPC method to call")
    parser.add_argument("--timeout", type=float, default=5.0, help="per-request timeout in seconds")
    parser.add_argument("--json", dest="json_path", help="write the full report to this path")
    parser.add_argument("--db", help="append raw samples to this sqlite database")
    return parser


def format_table(reports, lags) -> str:
    header = f"{'endpoint':<16}{'median_ms':>10}{'fail':>6}{'block':>10}{'lag':>6}"
    lines = [header]
    for report in reports:
        median = "-" if report.median_ms is None else f"{report.median_ms:.1f}"
        block = "-" if report.block is None else str(report.block)
        lag = lags.get(report.endpoint.name)
        lag_text = "-" if lag is None else str(lag)
        lines.append(f"{report.endpoint.name:<16}{median:>10}{report.failures:>6}{block:>10}{lag_text:>6}")
    return "\n".join(lines)


def report_payload(reports, lags) -> dict:
    return {
        "generated_at": int(time.time()),
        "endpoints": [
            {
                "name": report.endpoint.name,
                "url": report.endpoint.url,
                "median_ms": None if report.median_ms is None else round(report.median_ms, 2),
                "failures": report.failures,
                "block": report.block,
                "lag": lags.get(report.endpoint.name),
                "samples": [
                    {
                        "ok": sample.ok,
                        "latency_ms": round(sample.latency_ms, 2),
                        "block": sample.block,
                        "error": sample.error,
                    }
                    for sample in report.samples
                ],
            }
            for report in reports
        ],
    }


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be at least 1")
    try:
        endpoints = load_endpoints(args.endpoints)
    except (ProbeError, OSError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2
    reports = [
        probe_endpoint(endpoint, samples=args.samples, method=args.method, timeout=args.timeout)
        for endpoint in endpoints
    ]
    lags = block_lag(reports)
    print(format_table(reports, lags))
    payload = report_payload(reports, lags)
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.db:
        store_samples(args.db, reports, payload["generated_at"])
    if all(report.median_ms is None for report in reports):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
