# Survey-informed Synthetic Dataset v1

`synthetic_survey_informed_v1` contains 6,000 generated users and 48,000 pairs across eight real species. Generation uses the verified questionnaire distributions, with seed 2026, label seed 2027 and split seed 42. The output plan uses 4,200 training users, 900 validation users and 900 test users. Eligibility is decided by the existing rules. Gaussian noise with standard deviation 0.025 applies only to eligible synthetic teaching targets. Naylong remains available via the application's fallback.

The local manifest stores all seven generated checksums and the provenance for the codebook, input workbook, catalog, model-facing features and validation. The checked-in [aggregate evaluation](../survey/experiment_summary.json) includes the public bins, loss history, evaluation and fingerprints. Run the [reproduction commands](../../docs/EXPERIMENT_REPRODUCTION.md) to produce local rows and a separately saved checkpoint when authorised to use the original responses.

The course sample constrains the distributions used in simulation. The sampled rows provide no additional independent survey observations. Exact care capacity within a response category is unknown. The retained expert labels provide a benchmark for model agreement with the rule mechanism.
