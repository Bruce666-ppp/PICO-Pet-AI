# Reproduce the PICO Experiments

## Install

Use Python 3.11 or 3.12 from the repository root. The recorded run used Windows, Python 3.12.10, PyTorch 2.8.0+cpu, NumPy 2.5.5, OpenPyXL 3.1.5 and Matplotlib 3.11.2. Checkpoint bytes and floating-point results can vary across runtimes even when seeds match.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-research.txt
```

**macOS or Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-research.txt
```

PICO implements the codebook checks, sampling, eligibility and teacher labels, training workflow, aggregate publishing and Model Lab. OpenPyXL reads the source workbook. PyTorch trains the MLP, NumPy handles numeric evaluation, Matplotlib exports figures, Flask serves the application and pytest checks the pipeline. GitHub Pages snapshots use the same Flask release route during the build.

## Run the survey-informed experiment

Use the original workbook from an authorised local location. Replace the filename with its full path if it is in another folder. The preprocessing command writes a local UTF-8 coded CSV and a local issue audit. The companion Excel export uses exactly the same values and columns as the local CSV. To rebuild the Excel copy in a spreadsheet application, import the local CSV as UTF-8 with only `record_id` set to text, then save the imported sheet as `PICO_Anonymized_Survey_Responses_156.xlsx` in the same private directory.

```bash
python analyze_survey.py --input "PICO_Pet_Ownership_Survey_Responses_156.xlsx"
python generate_survey_informed_dataset.py --users 6000 --seed 2026 --split-seed 42 --out data/synthetic_survey_v1
python train.py --csv data/synthetic_survey_v1/ratings.csv --data-source synthetic --epochs 100 --seed 42 --out artifacts/survey_informed_v1
python evaluate_survey_experiment.py
python reproduce_figures.py --experiment survey_informed_v1
```

Generation seed 2026 and split seed 42 define the dataset. A separate label stream uses 2027. The training process uses ReLU, sigmoid inference, BCE with logits, Adam at 0.002, weight decay 0.00001, batch size 256, patience 12 and training seed 42. The validation split selects the saved epoch. Test MSE uses all held-out pairs. Eligible-pair MSE uses only pairs passing the rules. NDCG@3 uses test users with at least two eligible pets and positive ideal gain.

`evaluate_survey_experiment.py` verifies every generated-file checksum, the matching weights and metrics, and recomputes held-out MSE. It runs five independent stress scenarios through the actual recommender. Observed qualification counts were 5 for the standard profile, 0 for limited time, 0 for restricted housing, 1 for an uncertain allergen and 7 for high resources. The two zero-candidate cases returned Naylong. All five are developer-defined test inputs.

The local manifest includes dataset, workbook and mapping fingerprints, dependencies, assumptions, split and validation results. The evaluator writes the actual run configuration, the summary and the public aggregate copy. The plotter writes 300 dpi PNGs, SVGs and companion CSVs under `artifacts/survey_informed_v1/figures/`. The public chart of predictions uses eligible score-band means and omits bands with fewer than ten pairs.

## Reproduce the archived report figures

```bash
python reproduce_figures.py --experiment historical_v2
```

This reads the recorded loss history and 140 saved prediction points from `artifacts/metrics.json`. It joins archived profiles to ratings by synthetic user ID for mean eligible counts in each scenario. It checks the archived file hashes against the historical manifest and compares the stored model and dataset hashes before plotting. Exports are under `artifacts/historical_v2/figures/`, with separate PNG, SVG and source CSV for Figures 3.1–3.3.

## Check the release

```bash
python -m pytest
node tests/browser_recommendation.mjs
python build_pages.py --output _site
```

Use Node 22+ and Chrome for the browser suite. Set `PAWTH_TEST_PYTHON` to the active virtual environment's Python executable if needed. The suite exercises the questionnaire, the Naylong fallback and adoption, network recovery, both experiment views, bilingual controls and mobile width.

The Flask route `GET /api/research` and Pages snapshot read the three generated public JSON summaries. The public [survey distributions](../data/survey/survey_distributions.csv) and [association scores](../data/survey/survey_associations.csv) support independent checks of the displayed aggregates. Exact regeneration of this experiment requires access to the governed local workbook. The published one-way aggregates alone cannot recover the private conditional calibration counts.
