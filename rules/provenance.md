# Reproducing the V0 table

Run this from the root of an original V0 checkout with Python 3.11 or newer
and a SQLite build that supports `Connection.deserialize`.

```sh
python -IB tools/verify_counts.py
```

The [verifier](../tools/verify_counts.py) reads the pinned public
[AFDB v6 development archive](../benchmark/dev.tar.gz) directly. It checks
the archive and index SHA-256 values before loading the index into memory.
No predictor, Docker daemon, external database or network connection is needed.
See [data attribution](../benchmark/ATTRIBUTION.md) and the
[original rule description](../submission/RULES.md).

## Which 420 examples were used?

The Phase 2 pilot used 980 of the 1,000 development examples. For each length
group below, sort identifiers by the raw SHA-256 digest of the ASCII string
`42:<id>` in ascending order. Retain the final N identifiers in each group.
These quotas come from the original length-stratified split.

| Length | Public examples | N retained |
| --- | ---: | ---: |
| 50–99 | 152 | 149 |
| 100–149 | 261 | 256 |
| 150–250 | 587 | 575 |

The pilot inserted the resulting 980 rows in ascending ID order. Its original
query used `LIMIT 420` without an explicit sort. To avoid depending on SQLite
scan order, the verifier sorts the retained IDs explicitly, takes the first
420, appends one LF to each relative reference path and hashes the concatenated
bytes. The digest matches the independently recorded value in rule R001.

```text
34317a10ec1971f03920798cd62db77e1366a216a32e6c917f66904a08d67ab8
```

The source index digest reported by this verifier belongs to the full public
index. R001 separately records the historical 980-row index digest. The
verifier reproduces the ordered selection without rebuilding that database.

## What is verified?

Each of the 420 reference files is checked against the source index. The
verifier independently applies the documented classification and aggregation
to the public examples. It compares all 780 integers in the table, across
three classes, thirteen offsets and twenty residue types.

| Checked item | V0 result |
| --- | --- |
| Centers | 67,661 |
| H, E, C totals | 26,793 / 12,864 / 28,004 |
| Matching entries | 780 / 780 |
| Table SHA-256 | `70912a8e97802a515e50f4e575bffd6fae8ed7660280b4d42ebc109132a15b20` |

This is an audit of V0. A new table needs its own independent evidence.
Development scores can include examples used to produce these counts.
