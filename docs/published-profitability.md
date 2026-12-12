# Published profitability in six US equities

The historical test rejected the registered hypothesis. Across 55 eligible monthly observations, the mean correlation between profitability ranks and the following 21-session return ranks was **−0.140**. The funded portfolio beat equal weighting in **two of five** calendar years. The protocol required a positive correlation and at least four winning years. This result applies to six previously studied companies. [Registered protocol](../research/validation/published-profitability/protocol.json) · [Results and source identities](../research/validation/published-profitability/result.json)

| Year | Profitability portfolio | Equal weight | Difference | Mean 21-session rank correlation |
| --- | ---: | ---: | ---: | ---: |
| 2021 | +32.11% | +24.46% | +7.65 pp | +0.023 |
| 2022 | −7.60% | +5.27% | −12.87 pp | −0.117 |
| 2023 | +13.88% | +11.93% | +1.95 pp | −0.174 |
| 2024 | +4.77% | +19.25% | −14.48 pp | −0.366 |
| 2025 | +16.00% | +23.81% | −7.82 pp | −0.065 |

**Inspect a decision.** Start FES with `.\start-flagship.ps1`. In **Advanced research** select **Test published annual profitability**, choose **Six equities · SEC annual filings and adjusted closes**, and run the study. In **What was known at formation?**, choose a month and an issuer. The inspector shows the fiscal period, filing day, SEC accession, both reported amounts, the score, the rank and the selected names. The result tables include group exposures, turnover, forward labels and both account ledgers. **Export complete evidence** saves the inputs and source for offline replay.

## Timing and coverage

At the first observed close of each month, the factor divides annual net income by year-end assets from the same fiscal year and filing. Filing day itself is ineligible. A restatement can first change subsequent formations. The rule retains accession numbers, rejects conflicting facts and excludes fiscal periods older than 550 days. It ranks only eligible issuers, averages tied ranks and includes every issuer tied at the selection boundary. All 360 issuer-months had usable scores, with no ties in the observed trial. The regression cases cover missing and conflicting filings, stale periods, equal scores and late amendments. [Selection method](../apps/engine/qresearch/published_profitability.py) · [Boundary tests](../apps/engine/tests/test_published_profitability.py)

At the January 4, 2021 formation, Microsoft ranked sixth of six. Its July 30, 2020 filing reported net income of $44,281 million and assets of $301,311 million, giving 14.6961%. Microsoft and Coca-Cola were selected. The first orders used the January 5 close. The cohort includes four business groups represented by one issuer each. Only Coca-Cola and Walmart support a within-group comparison. [Microsoft's filed Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000156459020034944/msft-10k_20200630.htm) · [Issuer annual report](https://www.microsoft.com/investor/reports/ar20/index.html)

Mean rank correlations were −0.081 across 60 one-session labels, −0.116 across 60 five-session labels, and −0.140 across 55 twenty-one-session labels. Each return starts at the next eligible close. Five primary labels ran past the boundary of their annual fold and were excluded. FES estimated no transformation or threshold using future observations. Overlapping label windows and the small cohort limit statistical inference.

Each annual portfolio starts with $100,000. Profitability allocates 90% equally to the top third of eligible names. The comparator allocates the same 90% across all eligible names. Both pay a modeled 2 bp commission and 3 bp adverse slippage per side. Shares remain fixed between monthly decisions and cash stays nonnegative. Annual outcomes include costs and the final mark. A separate Decimal calculation matched all 454 order legs and all 2,510 daily account values within $0.000001. An independent integer-rank calculation checked 175 correlations. The exported action replayed exactly. [Independent verification](../research/validation/published-profitability/verify.py) · [Measured differences](../research/validation/published-profitability/result.json)

## Sources and replay

The primary download endpoint returned HTTP 403 here. The study used a version-pinned public conversion of SEC Company Facts, scanned all 420 partition issuer columns, and checked complete file hashes for all seven matching partitions. The archive included 10,691 rows without an issuer identifier. The extraction excluded these rows. One issuer's figures were independently checked against the original 10-K. The remaining filings retain per-decision accession links. The SEC documents the coverage of standardized entity-wide XBRL facts. [Archive description](https://huggingface.co/datasets/syncster-data/economic-data/blob/10990903244941e14a354db9882057f32968a2a7/sec/README.md) · [SEC data definitions](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)

The price input is the historical study's private, retrospectively adjusted USD panel. Its selected companies had already been examined. The terminal grades these inputs **Unverified** for comprehensive point-in-time research. The study produced zero prospective fills. On the same workstation a standalone Python 3.12.14 process using only its standard library repeated every reported rank, forward correlation and account check. [Price provenance and original study](../research/validation/README.md) · [Verification code](../research/validation/published-profitability/verify.py)

Run these commands from the FES repository root. The existing local capture supports an offline run. Acquisition on a new machine uses the [direct SEC capture](../research/validation/published-profitability/capture.py) or the [pinned mirror capture](../research/validation/published-profitability/capture_mirror.py). The latter requires `requests` and `pyarrow` (tested with 19.0.1). The analysis itself uses the normal engine environment.

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$folder = 'outputs/verification/published-profitability'
$filings = "$folder/mirror/filings.json"
$prices = 'C:/quant/paper/data/processed/adj_close.csv'
& $py research/validation/published-profitability/run.py --filings $filings --prices $prices --manifest 'C:/quant/paper/data/manifest.json' --export "$folder/study.json"
& $py -I -S research/validation/published-profitability/verify.py --filings $filings --prices $prices --export "$folder/study.json"
Push-Location apps/engine
& $py -m qresearch.replay "../../$folder/study.json"
Pop-Location
```
