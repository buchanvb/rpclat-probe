# rpclat-probe

A small probe that measures JSON-RPC latency and block freshness across a list
of endpoints, so you can tell a slow node from a node that is behind.

## What it does

- Reads endpoints from a text file, one `name url` pair per line.
- Calls `eth_blockNumber` (or `--method`) a fixed number of times per endpoint.
- Reports median latency, failure count, head block, and how far each head lags
  behind the freshest endpoint in the run.
- Can write the full sample set as JSON or append it to a sqlite table.

Blank lines and `#` comments in the endpoint file are ignored.

## Usage

```
$ cat endpoints.txt
local http://127.0.0.1:8545
backup http://127.0.0.1:9545

$ python -m rpclat.cli endpoints.txt --samples 5
endpoint          median_ms  fail     block   lag
local                  41.3     0     18342     0
backup                128.7     1     18340     2
```

The package also installs an `rpclat` console script with the same arguments.
Add `--json report.json` to keep the raw samples, or `--db probes.sqlite` to
append them for later comparison.

## Caveats

- Latency includes connection setup; keep-alive reuse is not implemented.
- Freshness compares the highest block seen in this run, not an external head.
- A failing endpoint still prints a row, with `fail` counting the errors.
- The `--db` table is named `samples` with columns `created_at`, `endpoint`,
  `ok`, `latency_ms`, `block`, and `error`.
- Exit code is 3 when every endpoint failed, 2 on bad input, 0 otherwise.

## Tests

```
python -m unittest discover -s tests
```

Source: https://github.com/buchanvb/rpclat-probe
