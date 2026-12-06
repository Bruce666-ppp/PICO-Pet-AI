# Questionnaire Data and Experimental Provenance

## Questionnaire and permissions

The team distributed a Wenjuanxing course questionnaire to inform the constraints in PICO. The supplied workbook contains 156 response records, 15 numbered questions and 32 columns. A file-level SHA-256 in the preprocessing report identifies the export. All 156 responses passed validation. Recruitment details, the response rate and a representative population sampling frame are unavailable. Public response-level release consent could not be established. [Original questionnaire](https://v.wjx.cn/vm/exPZmnU.aspx)

| Source | Meaning and use |
| --- | --- |
| Questionnaire records | 156 self-reported answers used to estimate category frequencies |
| Synthetic profiles | 6,000 sampled feature vectors used to form real-pet candidates |
| Synthetic labels | PICO expert-rule-derived teaching targets used for MLP training |
| App feedback | Visitor ratings collected separately through the existing app. This experiment uses none of them |

## Cleaning and mapping

`analyze_survey.py` matches the sheet against the 32 allowlisted column names and checks the exact response count. It rejects incomplete, out-of-code or contradictory responses, records issue counts, and assigns local sequential IDs. It discards the export sequence number, timestamp, response duration, source, source details, IP and the other-allergen text. The local audit stores issue codes and counts. The release contains one-way distributions, selected scalar associations and provenance fields. It pools nonzero bins below 10, adding the smallest remaining group when a pooled complement would still disclose a small count. The public Q11 margin combines all positive and unsure selections. Individual cross-tabs and multi-select combinations stay local.

The [verified codebook](../data/survey/question_mapping.json) preserves the original Chinese fields and options, English labels, ranges, units, validation rules and source. For example, Q1 code 3 means 6 to under 8 m² and Q3 code 4 means HK$500 to under HK$550 per month. Yes and no convert to booleans. The original experience scale maps to 0, 1 and 2. The Q11 columns preserve their 0/1 flags locally. The no-known-allergy flag is mutually exclusive with other selections. The existing Boolean `allergy` is true for a named, other or uncertain selection. Named choices use catalog IDs and the other selection uses a fixed marker in synthetic data. The supplied export had no selections of a named pet allergen.

## Generation and validation

For each question, the sampler draws from observed option frequencies. For the five specified parent–child pairs, it conditions on the child's parent category when its count reaches 12. It combines the category's counts with 20 observations' worth of the marginal distribution. Sparse parent groups fall back to the marginal. Q11 checkbox patterns are drawn jointly and independently of the other dimensions. The generator draws new combinations and rejects matches to any complete observed coded vector after collapsing Q11 to its Boolean. It also rejects duplicate 15-feature model profiles, regardless of allergy detail.

Within a physical band the sampler draws uniformly on the documented grid. Space, daily care time and commitment use tenths, budget uses whole HKD, and hours and nights away use whole units. Consecutive ranges exclude shared upper endpoints as indicated by the form. The open top bands use the preceding band's width as an explicit cap. Their simulated ranges are [30, 45) m², [5, 7) hours/day, [1500, 2100) HKD/month and [15, 18) years. These limits model the open options without asserting observed values above their lower boundaries. The separate stress cases use developer-defined inputs and do not enter the sampled dataset.

The absolute difference between observed and simulated proportions, summed across bins and divided by two, gives total variation distance. Across the 15 questions the distances were 0.001321–0.019718. The largest difference was activity space. There were zero validation errors, duplicate profiles, complete survey code-vector matches and cross-split duplicates in this run.

| Selected relationship | Questionnaire V | Synthetic V |
| --- | ---: | ---: |
| Budget and space | 0.2489 | 0.0549 |
| Daily care time and continuous absence | 0.0782 | 0.0999 |
| Experience and grooming capacity | 0.0000 | 0.0847 |
| Commitment and backup care | 0.1626 | 0.1311 |
| Space and housing permission | 0.0000 | 0.0587 |

Bias-corrected Cramér’s V treats the options as categories. The smoothing and the different sample sizes affect the estimates. Space and budget show the clearest attenuation. These values are descriptive and give neither a test of significance nor evidence of causal effects. [Bergsma’s bias correction](https://doi.org/10.1016/j.jkss.2012.10.002)

## Labelling and evaluation

`generate_dataset.target()` reuses `assess()` and `rule_score()`. Eligible targets start at `0.70 B + 0.15 H*C + 0.15 R`, with B the baseline, H activity compatibility, C grooming capacity compatibility and R budget reserve. A separate seeded stream adds Gaussian noise with σ = 0.025. Eligible targets are clipped to [0.01, 0.99] and rounded to five decimals. Hard exclusions receive zero. Eight real species enter the training set. Naylong belongs to the fallback interaction. The network uses the existing 15 user features and nine pet attributes. IDs, split names, scenarios, eligibility columns and teacher values are audit fields.

| Measure | Historical independent run | Survey-informed run |
| --- | ---: | ---: |
| Synthetic users | 6,000 | 6,000 |
| User–companion pairs | 54,000 | 48,000 |
| Candidate records per user | 9 with zero-label Naylong placeholder | 8 real pets |
| Held-out pairs | 8,100 | 7,200 |
| Eligible held-out pairs | 2,173 | 1,883 |
| Rankable held-out users | 437 | 446 |
| MLP test MSE | 0.00445944 | 0.00424301 |
| Expert-system test MSE | 0.00080899 | 0.00085358 |
| MLP eligible-pair MSE | 0.01317758 | 0.00661579 |
| Expert-system eligible-pair MSE | — | 0.00326381 |
| MLP NDCG@3 | 0.986394 | 0.989584 |
| Expert-system NDCG@3 | 0.992208 | 0.992187 |
| Best validation epoch / completed epochs | 52 / 64 | 67 / 79 |

The historical run comes from developer-defined synthetic scenarios. Candidate mix and labels differ across the experiments, so the metric differences cannot establish an improvement from using survey distributions. Within each run the expert system has lower overall MSE and higher NDCG@3. The scores reflect agreement with rule-generated labels. They cannot establish adoption outcomes, satisfaction or suitability for real care decisions. [Archived aggregate summary](../data/survey/historical_experiment_summary.json)

The public [survey-informed summary](../data/survey/experiment_summary.json) has held-out metrics, grouped distribution comparisons, training curves, test scenario outcomes, seeds and fingerprints. The protected historical sources are `data/synthetic_v2/`, `artifacts/model.pt` and `artifacts/metrics.json`. The new checkpoint lives in its own local experiment directory.
