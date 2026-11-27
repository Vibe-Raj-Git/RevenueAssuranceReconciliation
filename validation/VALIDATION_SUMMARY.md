# Revenue Assurance Reconciliation: Validation Summary

## 1. Objective

The validation exercise establishes that the reconciliation engine correctly identifies wholesale billing discrepancies, calculates their signed financial impacts and maintains financial consistency across network usage, mediation, rating and DCH reporting.

Testing was performed using synthetic data. The original dataset was preserved throughout all fresh fault injection exercises.

## 2. Execution environment

| Parameter | Value |
| --- | --- |
| Python version | 3.11.9 |
| Operating environment | Windows |
| Dependencies | Python standard library |
| Network records | 10,000 |
| Fictional wholesale partners | 15 |
| Usage period | October 2026 |
| Partner/day combinations | 465 |
| Initially injected defects | 90 |
| Detected stage-level issues | 97 |

## 3. Validation results

| Validation activity | Executed | Passed | Failed |
| --- | ---: | ---: | ---: |
| Automated tests | 23 | 23 | 0 |
| Independent financial validations | 6 | 6 | 0 |
| Fresh fault injection tests | 5 | 5 | 0 |
| Total | 34 | 34 | 0 |

Additional reproducibility checks confirmed that the isolated dataset produced an identical reconciliation summary and that restoring the modified inputs reproduced the original baseline.

## 4. Baseline reconciliation

| Metric | Observed result |
| --- | ---: |
| Network records | 10,000 |
| Mediated records | 9,995 |
| Rated records | 9,978 |
| DCH-reported records | 9,968 |
| Expected network revenue (USD) | 27,139.040085 |
| Rated charges (USD) | 27,105.662798 |
| DCH-reported charges (USD) | 27,083.927877 |
| Positive net partner/day discrepancies (USD) | 121.706204 |
| Negative net partner/day discrepancies (USD) | 66.593996 |
| Net financial discrepancy (USD) | 55.112208 |
| Missing DCH summaries | 0 |

The net discrepancy is the difference between expected network revenue and DCH-reported charges. It should not be interpreted as confirmed cash loss.

## 5. Automated validation

Execute from the project root:

```bash
python -m unittest discover -s tests -v
```

All 23 tests completed successfully.

The test suite covers clean data, missing records, duplicate occurrences, intercepted duplicates, propagated duplicates, volume mismatches, wrong tariffs, incorrect amounts, missing tariffs, partner identity mismatches, overlapping defects, missing DCH summaries, excess DCH counts and charge-only discrepancies.

Small-payload financial precision and full monthly fixture reconciliation are also covered.

Evidence: [Automated test execution results](../reports/test_results.txt).

## 6. Independent financial validation

The following validations were performed using PowerShell and the original CSV and JSON inputs, independently of the Python reconciliation engine.

The agreed tariff was obtained directly from the tariff configuration. Expected charges were calculated using the source usage volume and contractual billing unit.

| Test | Category | Reference | Expected impact (USD) | Observed impact (USD) | Result |
| --- | --- | --- | ---: | ---: | --- |
| MV01 | Dropped record | S000001 | 3.28 | 3.28 | PASS |
| MV02 | Intercepted duplicate | S000028 | 0.00 | 0.00 | PASS |
| MV03 | Volume mismatch | S000043 | -18.34 | -18.34 | PASS |
| MV04 | Unrated record | S000058 | 27.44 | 27.44 | PASS |
| MV05 | Wrong tariff | S000073 | -8.12 | -8.12 | PASS |
| MV06 | DCH discrepancy | PART10, 2026-10-09 | 15.62 | 15.62 | PASS |

For session S000028, mediation introduced a duplicate worth 23.24 USD. The additional occurrence was intercepted before rating, producing offsetting stage impacts and zero net discrepancy.

For MV06, 22 rated records with a total charge of 254.54 USD were compared against 21 DCH-reported records totaling 238.92 USD.

The aggregate financial discrepancy was 15.62 USD. The exact missing session cannot be established from aggregate DCH evidence alone.

## 7. Fresh fault injection methodology

A separate copy of the original dataset was created. The original input data and baseline reports were not modified.

The reconciliation engine was executed against the isolated inputs using:

```bash
python reconcile.py --data data_manual_test --reports reports_manual_test
```

Before each independent scenario, the relevant modified files were restored from the original dataset.

### FI01: Missing DCH daily summary

Remove the DCH summary for PART01 on 2026-10-01.

Expected behaviour:

- Identify one missing DCH summary.
- Preserve the existing upstream dropped-record discrepancy.
- Report rated value pending DCH reconciliation.
- Leave the complete monthly financial discrepancy unknown.

Observed results:

| Metric | Result |
| --- | --- |
| Missing DCH summaries | 1 |
| Rated value with missing DCH evidence | 39.88 USD |
| Existing upstream discrepancy | 3.28 USD |
| Net discrepancy for known days | 51.832208 USD |
| Complete monthly net discrepancy | null |
| Test result | PASS |

Evidence: [FI01 reports](FI01/).

### FI02: Incorrect wholesale tariff

Modify session S000595 in rated.csv:

- Original volume: 147 MB
- Original tariff: 0.11 USD/MB
- Modified tariff: 0.22 USD/MB
- Original amount: 16.17 USD
- Modified amount: 32.34 USD

The DCH summary remains unchanged.

Expected classification: wrong_rate.

Observed signed financial impact: -16.17 USD.

Test result: PASS.

Evidence: [FI02 reports](FI02/).

### FI03: Duplicate rated record

Restore the original rated dataset and append an additional identical rated occurrence for session S000595.

Expected classification: duplicate.

| Metric | Observed result |
| --- | ---: |
| Rated occurrences for selected session | 2 |
| Total monthly rated records | 9,979 |
| Signed financial impact (USD) | -16.17 |
| PART10 daily rated record count | 23 |
| PART10 daily rated charges (USD) | 270.71 |

Test result: PASS.

Evidence: [FI03 reports](FI03/).

### FI04: Incorrect rated amount

Restore the original rated dataset and modify only the amount field for session S000595.

| Parameter | Original | Modified |
| --- | ---: | ---: |
| Rated volume | 147 MB | 147 MB |
| Applied tariff (USD/MB) | 0.11 | 0.11 |
| Rated amount (USD) | 16.17 | 20.00 |

Expected classification: amount_mismatch.

Observed signed financial impact: -3.83 USD.

Test result: PASS.

Evidence: [FI04 reports](FI04/).

### FI05: Overlapping billing defects

Restore the original mediated and rated datasets.

Modify session S000595 as follows:

| Parameter | Original | Modified |
| --- | ---: | ---: |
| Mediated bytes | 154140672 | 308281344 |
| Rated volume (MB) | 147 | 294 |
| Applied tariff (USD/MB) | 0.11 | 0.22 |
| Rated amount (USD) | 16.17 | 69.68 |

The application must identify the incremental effects of each defect without double-counting.

| Category | Expected impact (USD) | Observed impact (USD) |
| --- | ---: | ---: |
| Volume mismatch | -16.17 | -16.17 |
| Wrong tariff | -32.34 | -32.34 |
| Amount mismatch | -5.00 | -5.00 |
| Total | -53.51 | -53.51 |

Independent calculation:

```text
Expected original charge = 147 x 0.11 = 16.17 USD

Correct charge for modified volume = 294 x 0.11 = 32.34 USD

Charge at incorrect tariff = 294 x 0.22 = 64.68 USD

Actual modified charge = 69.68 USD

Net discrepancy = 16.17 - 69.68 = -53.51 USD
```

The application identified all three defects, and the sum of their signed impacts exactly matched the independent calculation.

The partner/day reconciliation also balanced:

```text
Network-to-mediation delta = -16.17 USD
Mediation-to-rating delta  = -37.34 USD
Rating-to-DCH delta        =  69.13 USD

End-to-end discrepancy     =  15.62 USD
```

Test result: PASS.

Evidence: [FI05 reports](FI05/).

## 8. Baseline restoration and reproducibility

After completing all five fault injection scenarios, the original input files were restored into the isolated test directory.

The reconciliation engine was executed again.

An exact textual comparison of the resulting reconciliation summary and the original baseline summary returned True.

This confirms that restoring the original inputs reproduced the original financial results.

## 9. Validation conclusions

The completed tests establish that the reconciliation engine:

- Detects all six mandatory discrepancy categories in the synthetic fixture.
- Distinguishes tariff, volume, duplicate and monetary calculation defects.
- Preserves signed financial contributions across processing stages.
- Avoids double-counting in the tested overlapping-defect scenario.
- Accounts for intercepted duplicates without presenting their offsetting movements as realized leakage.
- Distinguishes unavailable DCH evidence from confirmed financial discrepancies.
- Produces reproducible reports for identical inputs.

## 10. Validation boundaries

This validation establishes behaviour for the supplied synthetic fixture and the executed test scenarios.

It does not establish production readiness, throughput at one billion records per month, compatibility with actual TAP files or integration with live clearing-house systems.

DCH inputs contain aggregate counts and charges. Record-level clearing evidence would be necessary to establish the exact session affected by a DCH discrepancy.

Fresh fault injection scenarios intentionally retain the original DCH summaries, except when testing missing-summary behaviour. They validate stage-level discrepancy detection and accounting rather than actual partner settlement.
