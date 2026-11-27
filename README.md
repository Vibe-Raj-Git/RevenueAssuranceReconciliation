# Skylo | Part 2: Revenue Assurance Reconciliation

## Purpose

This project independently checks whether wholesale usage captured by the network is fully and correctly carried through mediation, rating and the DCH's TAP OUT daily summary. It reports both operational defects and their signed financial effects. It is a take-home demonstration, not a production billing engine.

## Run locally

Requires Python 3.10 or newer. No third-party packages or internet connection are needed. From the project folder:

```bash
python generate_sample_data.py
python reconcile.py
python -m unittest discover -s tests -v
```

On Windows, use `py` instead of `python` if necessary. Generated inputs and reports are already included. To use different input files: `python reconcile.py --data path/to/data --reports path/to/reports`. The generator overwrites its sample files. Tests assume the original generated fixture remains available.

## Inputs and assumptions

- `network_usage.csv`: session_id, imsi, partner_id, start_utc, duration_s, bytes_total. Core source of truth. One complete record per globally unique session; partial CDRs would need a composite event identifier and correlation rules in production.
- `mediated.csv`: identical columns, with injected drops, duplicates and volume changes.
- `rated.csv`: session_id, partner_id, rated_volume_mb, rate, amount, currency. The rated date comes from the source session's UTC start, or the unique mediated date for a session absent from source. If no date can be established, the run fails explicitly rather than inventing a date.
- `dch_tap_out_summary.csv`: partner_id, day, record_count, charge_total_usd. This represents the DCH's reported count and value for the same usage day and population, not a cash receipt or confirmed invoice. A zero count is an explicit report; an absent report is unknown.
- `iot_rates.json`: flat inter-operator tariff per partner, in USD per billing MB. One billing MB is 1,048,576 bytes (technically MiB), matching the earlier project assumption. This is a contractual choice, not a universal telecom billing unit. All tariffs and values are synthetic. No currency conversion, periodic fees, annual discounts or tiered rates are applied in this demonstration.

The sample uses 31 days (October 2026), 15 fictional partners and 10,000 sessions. A fixed random seed creates repeatable values, including low-volume IoT payloads. Each session is assigned to its UTC start day; cross-midnight allocation is outside scope. Charges are rounded half up to six decimal USD places per record; usage is not rounded before rating. DCH summaries must use the same precision and population. All input tariffs and currencies must be valid; duplicate source sessions and duplicate DCH summary keys fail explicitly. No real subscriber data is included.

`injected_defects.csv` is a separate test oracle: 20 drops, 15 mediated duplicates, 20 volume changes, 10 unrated events, 15 wrong tariffs and 10 DCH omissions. Seven duplicates are intercepted before rating and eight propagate. The reconciliation never reads this oracle. Aggregate DCH evidence cannot establish the exact omitted session; the oracle is only for synthetic ground truth.

## How it works

```text
Network source + tariff master
          | expected charges
          v
Compare network -> mediated (all occurrences)
          | theoretical mediated value
          v
Compare mediated -> rated (volume, tariff, charge)
          | actual rated value
          v
Compare rated -> DCH daily summaries (union of keys)
          |
          v
Issue details + daily balances + category/partner reports + top 10
```

The algorithm indexes session records in dictionaries, matches occurrences and groups totals by partner and usage day. It does not repeatedly scan entire datasets for individual IDs. When duplicates occur, matching prefers the same identity and volume and then stable input order; without a record sequence, attribution among conflicting duplicate occurrences is an estimate. The report preserves actual values at each stage. An independent assertion checks that the sum of issue impacts equals each stage's monetary variance for every partner/day.

### Financial interpretation

Positive stage delta = upstream expected/theoretical value minus downstream value (potential undercharging or reversal of excess). Negative stage delta = downstream excess (potential overcharging or recovery of an upstream omission). These are movements, not separately collectible losses. A duplicate worth $1 that is added by mediation and removed before rating creates -$1 and +$1, with zero net financial discrepancy. A volume error followed by a tariff error is decomposed into incremental volume, rate and amount effects so the same dollar is not counted twice.

For days with a DCH summary:

```
Network expected - DCH reported
 = (Network expected - Mediation theoretical)
 + (Mediation theoretical - Rated actual)
 + (Rated actual - DCH reported)
```

Gross positive and negative stage deltas in category/partner reports include offsets and should not be presented as gross realized leakage. The monthly JSON separately reports positive and negative **net partner/day** differences. Even these can hide offsetting session-level errors, and DCH acceptance does not establish cash loss or recoverability. Missing DCH summaries leave the end-to-end variance blank for those days; the summary shows known-day variance and rated value at risk, not an invented zero DCH total. A count shortage is labelled `not_sent_to_dch` to meet the assignment, but could represent delay, rejection or a reporting error. Record-level acknowledgements are required to confirm its cause. Excess counts and value-only differences are separately classified.

## Reports

| File | Contents |
| --- | --- |
| daily_reconciliation.csv | Four-stage counts and USD amounts, three signed stage deltas and net discrepancy by partner/day |
| issues_detail.csv | Session or aggregate key, partner/day, stage, classification, signed impact and evidence |
| leakage_by_category.csv | Issue count, unknown count, positive/negative stage movements and net contribution |
| leakage_by_partner.csv | Same measures grouped by partner |
| top_10_issues.csv | Ten largest quantified stage issues by absolute impact, not necessarily ten distinct sessions |
| reconciliation_summary.json | Monthly counts, expected/rated/DCH amounts, net differences and unknown-summary exposure |
| test_results.txt | Recorded automated validation run |

## Sample results

Expected network revenue: $27,139.040085; rated: $27,105.662798; DCH reported: $27,083.927877. Net discrepancy: $55.112208. Positive net partner/day discrepancies total $121.706204 and negative net partner/day discrepancies total $66.593996. All 465 partner/day summaries are present. The 90 injected defects yield 97 stage issues because seven intercepted duplicates also produce offsetting corrections. These are synthetic amounts, not Skylo revenue.

## Daily operation at one billion records/month

At 30 days this is about 33.3 million source records/day or 386/sec on average. Use a provisional 10x peak assumption (about 3,860/sec), then benchmark actual volumes, file sizes, skew and replay load. At an illustrative 200 bytes per source record, one stage alone is roughly 200 GB/month before compression and metadata; three record-level stages and retention multiply that footprint. The local Python program is an executable reference, not a benchmark or production-scale implementation.

Use immutable object storage with Parquet, partitioned by usage date and clustered by partner/session. In BigQuery (or Spark if already deployed), ingest each stage incrementally, preserve raw file hashes and record counts, and publish a manifest identifying which partner/day batches are complete. Use set-based joins and pre-aggregated occurrence counts rather than row-by-row scans. Keep original bytes and use fixed decimal types. Version tariffs by agreement, service and event effective time. Reconcile current partitions hourly for early warnings and finalize a daily run after agreed arrival cut-offs. Maintain a rolling late-data window (initially seven days, configurable) and explicitly reopen older partitions when corrections arrive. Never overwrite a finalized financial result without keeping its prior version.

Persist daily balances and issues with a stable key (partner, usage day, event or summary identifier, stage, category), run ID, evidence references, tariff version and open/resolved state. Use idempotent merge operations and checkpoint manifests so retrying a run does not create duplicate issues. Alert clearing operations for overdue summaries, billing for missing rates, and Finance/RA for material differences. Zero unexplained variance is the control objective; thresholds determine priority, not whether a defect is ignored. Restrict access to IMSI, mask it in support views, encrypt records and follow contractual retention. Reconcile accepted clearing records to invoices and ERP separately; this assignment ends at DCH reporting.

Before deployment, test with representative 33M-record daily partitions, large partner skew, replay, malformed files and missing inputs; measure runtime, scanned bytes, cost, recovery time and agreed daily completion SLA. Validate independent SQL results against the Python reference and run parallel reconciliation before operational sign-off.

## Known boundaries

Flat USD tariffs, complete session CDRs, one charge per occurrence, a common usage-day definition, no BCE/NRTRDE reconciliation in this TAP-specific exercise. Missing rated dates without source or mediated evidence are treated as input errors. The project intentionally uses standard-library Python to make financial precision and the execution path easy to explain in the panel.

## Validation and test evidence

The solution was executed and independently validated using
Python 3.11.9 on Windows.

| Validation activity | Result |
| --- | --- |
| Automated unit and integration tests | 23/23 passed |
| Independent financial validations | 6/6 passed |
| Fresh fault injection scenarios | 5/5 passed |
| Isolated dataset baseline comparison | Passed |
| Post-injection baseline restoration | Passed |

The independent financial validations recalculate expected
charges directly from source records and agreed tariffs,
without invoking the reconciliation engine.

Five additional fault injection scenarios were executed
against an isolated copy of the original dataset:

- FI01: Missing DCH daily summary
- FI02: Incorrect wholesale tariff
- FI03: Duplicate rated record
- FI04: Incorrect rated amount
- FI05: Overlapping volume, tariff and amount defects

All scenarios produced the expected classifications and
signed financial impacts.

In FI05, three overlapping defects produced incremental
financial impacts of -16.17 USD, -32.34 USD and -5.00 USD.
Their combined impact of -53.51 USD exactly matched the
independent expected-versus-rated charge calculation.

Detailed validation methodology, reproduction instructions
and observed results are documented in
[Validation Summary](validation/VALIDATION_SUMMARY.md).

The original dataset and baseline reconciliation reports
are preserved. Fault injection reports are stored separately
under the validation directory.

These results establish correctness for the tested synthetic
scenarios. Production-scale performance, live TAP file
processing and actual clearing-house integration have not
been tested.
