"""Latency and block freshness probes for JSON-RPC endpoints."""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_METHOD = "eth_blockNumber"


class ProbeError(RuntimeError):
    """Raised when an endpoint cannot answer a request."""


@dataclass(frozen=True)
class Endpoint:
    """A named JSON-RPC URL."""

    name: str
    url: str


@dataclass
class Sample:
    """One request attempt."""

    ok: bool
    latency_ms: float
    block: int | None = None
    error: str | None = None


@dataclass
class EndpointReport:
    """All samples collected for a single endpoint."""

    endpoint: Endpoint
    samples: list[Sample] = field(default_factory=list)

    @property
    def latencies(self) -> list[float]:
        return [sample.latency_ms for sample in self.samples if sample.ok]

    @property
    def failures(self) -> int:
        return sum(1 for sample in self.samples if not sample.ok)

    @property
    def median_ms(self) -> float | None:
        latencies = self.latencies
        return statistics.median(latencies) if latencies else None

    @property
    def block(self) -> int | None:
        blocks = [sample.block for sample in self.samples if sample.block is not None]
        return max(blocks) if blocks else None


def load_endpoints(path: str | Path) -> list[Endpoint]:
    """Parse ``name url`` lines, skipping blanks and ``#`` comments."""
    endpoints: list[Endpoint] = []
    text = Path(path).read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ProbeError(f"line {lineno}: expected 'name url', got {line!r}")
        endpoints.append(Endpoint(parts[0], parts[1]))
    if not endpoints:
        raise ProbeError("endpoint file lists no endpoints")
    return endpoints


def parse_block(value: object) -> int:
    """Accept hex quantities from nodes and plain integers from fixtures."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.startswith("0x"):
        return int(value, 16)
    raise ProbeError(f"unexpected block value: {value!r}")


def rpc_call(url: str, method: str, timeout: float, request_id: int) -> object:
    """Send one JSON-RPC request and return its result field."""
    body = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": []}).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("error"):
        raise ProbeError(str(payload["error"]))
    return payload.get("result")


def probe_endpoint(
    endpoint: Endpoint,
    samples: int = 5,
    method: str = DEFAULT_METHOD,
    timeout: float = 5.0,
    clock=time.perf_counter,
) -> EndpointReport:
    """Call the endpoint ``samples`` times, recording latency and head block."""
    report = EndpointReport(endpoint=endpoint)
    for index in range(samples):
        started = clock()
        try:
            result = rpc_call(endpoint.url, method, timeout, index + 1)
            elapsed = (clock() - started) * 1000.0
            report.samples.append(Sample(True, elapsed, parse_block(result)))
        except (ProbeError, ValueError, OSError, urllib.error.URLError) as exc:
            elapsed = (clock() - started) * 1000.0
            report.samples.append(Sample(False, elapsed, None, str(exc)))
    return report


def block_lag(reports: list[EndpointReport]) -> dict[str, int | None]:
    """Distance in blocks between each endpoint head and the freshest head."""
    heads = [report.block for report in reports if report.block is not None]
    if not heads:
        return {report.endpoint.name: None for report in reports}
    best = max(heads)
    lag: dict[str, int | None] = {}
    for report in reports:
        lag[report.endpoint.name] = None if report.block is None else best - report.block
    return lag


def store_samples(path: str | Path, reports: list[EndpointReport], created_at: int) -> None:
    """Append every sample to a sqlite table for later comparison."""
    rows = []
    for report in reports:
        for sample in report.samples:
            rows.append(
                (
                    created_at,
                    report.endpoint.name,
                    int(sample.ok),
                    round(sample.latency_ms, 2),
                    sample.block,
                    sample.error,
                )
            )
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS samples ("
            "created_at INTEGER NOT NULL, endpoint TEXT NOT NULL, ok INTEGER NOT NULL, "
            "latency_ms REAL NOT NULL, block INTEGER, error TEXT)"
        )
        conn.executemany("INSERT INTO samples VALUES (?, ?, ?, ?, ?, ?)", rows)
