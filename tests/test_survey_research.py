"""Research pipeline tests use invented fixtures and isolated paths."""
import csv
import json
import subprocess
import sys
from collections import Counter

import pytest
from openpyxl import Workbook

import research_lab
from analyze_survey import analyze
from app import create_app
from build_pages import build
from core import INPUT_DIM, REAL_PETS, USER_KEYS, assess, features, validate
from evaluate_survey_experiment import evaluate
from generate_survey_informed_dataset import SOURCE, generate, model_domains
from reproduce_figures import archive_results, reproduce
from survey_data import (BASE, MIN_PUBLIC_COUNT, checkbox_columns, clean_row, cramers_v, load_mapping,
                         read_json, read_sanitised, sha256, source_headers, write_json)


def coded_fixture(mapping, index):
    row = {key: 'PRIVATE_FIXTURE_VALUE' for key in mapping['metadata_columns']}
    row[mapping['other_allergy_text_column']] = 'DO_NOT_PUBLISH_PRIVATE_FIXTURE'
    for q in mapping['questions']:
        if q['id'] == 'Q11':
            flags = checkbox_columns(mapping)
            row.update(dict.fromkeys(flags.values(), 0))
            row[flags['Q11_other' if index % 7 == 0 else 'Q11_none']] = 1
        else:
            feature = q['feature']
            if feature in ('space', 'budget', 'years', 'time'):
                code = q['permitted_values'][-1 - index % 2]
            elif q['conversion'] == 'boolean':
                code = 2 if index % 9 == 0 else 1
            else:
                code = q['permitted_values'][index % len(q['permitted_values'])]
            row[q['column']] = code
    return row


@pytest.fixture(scope='module')
def experiment_fixture(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('survey-test')
    mapping = load_mapping()
    workbook = Workbook()
    page = workbook.active
    headers = source_headers(mapping)
    page.append(headers)
    for i in range(36):
        row = coded_fixture(mapping, i)
        page.append([row[column] for column in headers])
    original = tmp / 'fixture.xlsx'
    workbook.save(original)
    aggregate = tmp / 'aggregate'
    local = tmp / 'local'
    fingerprint = sha256(original)
    analyze(original, public_dir=aggregate, local_dir=local, expected_records=36)
    assert sha256(original) == fingerprint
    return original, local / 'PICO_Anonymized_Survey_Responses_36.csv', aggregate


def test_workbook_validation_and_privacy(experiment_fixture, tmp_path):
    original, clean, public = experiment_fixture
    with pytest.raises(ValueError, match='Expected 156 responses'):
        analyze(original, public_dir=tmp_path / 'public', local_dir=tmp_path / 'local')
    invalid_book = Workbook()
    invalid_book.active.append(['wrong schema', 'PRIVATE_FIXTURE_VALUE'])
    invalid_book.save(tmp_path / 'wrong.xlsx')
    with pytest.raises(ValueError, match='32-column'):
        analyze(tmp_path / 'wrong.xlsx', public_dir=tmp_path / 'public', local_dir=tmp_path / 'local')
    rows = read_sanitised(clean, load_mapping())
    assert len(rows) == 36 and rows[0]['record_id'] == 'S000001'
    assert rows[0]['Q11_other'] == 1 and rows[0]['allergy'] == 1
    assert rows[1]['Q11_none'] == 1 and rows[1]['allergy'] == 0
    assert 'PRIVATE_FIXTURE' not in clean.read_text(encoding='utf-8')
    report = read_json(public / 'preprocessing_report.json')
    assert len(report['removed_columns']) == 7 and report['records_accepted'] == 36
    assert 'PRIVATE_FIXTURE' not in json.dumps(report) and 'rejections' not in report


def test_invalid_and_contradictory_codes():
    mapping = load_mapping()
    row = coded_fixture(mapping, 1)
    row[mapping['questions'][0]['column']] = None
    row[mapping['questions'][2]['column']] = 400
    row[checkbox_columns(mapping)['Q11_cat']] = 1
    _, errors = clean_row(1, row, mapping)
    assert set(errors) == {('Q1', 'missing'), ('Q3', 'invalid'), ('Q11', 'contradictory_or_empty')}


def test_verified_codebook_values_and_gate():
    mapping = load_mapping()
    domains = model_domains(mapping)
    assert INPUT_DIM == 24
    assert domains['Q1', 3][1:] == (60, 79)
    assert domains['Q3', 4][1:] == (500, 549)
    assert domains['Q9', 1] is True and domains['Q9', 2] is False
    assert domains['Q13', 6][1:] == (21, 30)
    mapping['questions'][0]['verification_status'] = 'unresolved'
    with pytest.raises(ValueError, match='Q1'):
        model_domains(mapping)


def test_empirical_distributions_and_association(experiment_fixture):
    _, _, public = experiment_fixture
    release = read_json(public / 'survey_statistics.json')
    assert len(release['questions']) == 15 and len(release['associations']) == 5
    for question in release['questions']:
        assert sum(category['count'] or 0 for category in question['categories']) == 36
        assert all(cat['count'] is None or cat['count'] == 0 or cat['count'] >= MIN_PUBLIC_COUNT
                   for cat in question['categories'])
    assert cramers_v([(0, 0), (1, 1)] * 20) == 1
    assert cramers_v([(1, 0), (1, 1)] * 20) is None


def test_generation_reproducibility_split_and_labels(experiment_fixture, tmp_path):
    _, clean, _ = experiment_fixture
    first = generate(clean, tmp_path / 'first', users=40)
    second = generate(clean, tmp_path / 'second', users=40)
    assert first['sha256'] == second['sha256']
    assert first['users_by_split'] == {'train': 28, 'validation': 6, 'test': 6}
    assert first['rows'] == 320 and first['validation']['cross_split_duplicates'] == 0
    with (tmp_path / 'first' / 'ratings.csv').open(encoding='utf-8', newline='') as f:
        pairs = list(csv.DictReader(f))
    counts = Counter(row['user_id'] for row in pairs)
    assert len(counts) == 40 and set(counts.values()) == {8}
    pets = {p['id']: p for p in REAL_PETS}
    assert {row['pet_id'] for row in pairs} == pets.keys()
    full_profiles = {}
    for row in pairs:
        profile = validate(json.loads(row['profile']))
        u = tuple(profile[key] for key in USER_KEYS)
        assert full_profiles.setdefault(u, row['user_id']) == row['user_id']
        assert row['source'] == SOURCE and row['user_id'].startswith('survey_syn_')
        pet = pets[row['pet_id']]
        assert len(features(profile, pet)) == 24
        eligible = assess(profile, pet)['eligible']
        assert bool(int(row['eligible'])) == eligible
        assert 0 <= float(row['score']) <= 1
        if not eligible:
            assert float(row['score']) == float(row['teacher_score']) == 0


def test_isolated_training_and_metrics(experiment_fixture, tmp_path):
    _, clean, _ = experiment_fixture
    dataset, out, public = (tmp_path / k for k in ('dataset', 'experiment', 'release'))
    generate(clean, dataset, users=40)
    archived = sha256(BASE / 'artifacts/model.pt'), sha256(BASE / 'artifacts/metrics.json')
    args = [sys.executable, str(BASE / 'train.py'), '--csv', str(dataset / 'ratings.csv'),
            '--data-source', 'synthetic', '--epochs', '2', '--seed', '42']
    protected = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    assert protected.returncode == 2 and 'survey_informed_v1' in protected.stderr
    subprocess.run([*args, '--out', str(out)], check=True, capture_output=True)
    summary = evaluate(dataset, out, public)
    assert 0 <= summary['metrics']['model_mse'] <= 1 and summary['metrics']['epochs_completed'] == 2
    assert summary['metrics']['test_rows'] == 48
    assert summary['training_config']['architecture'] == [24, 64, 32, 16, 1]
    assert (out / 'model.pt').exists() and (out / 'experiment_config.json').exists()
    assert (sha256(BASE / 'artifacts/model.pt'), sha256(BASE / 'artifacts/metrics.json')) == archived
    assert any(row['virtual_fallback'] and row['eligible'] == 0 for row in summary['scenarios'])


def test_archived_figure_reproduction(tmp_path):
    summary = archive_results()
    assert summary['users'] == 6000 and summary['pairs'] == 54000 and summary['pet_types'] == 9
    assert summary['metrics']['model_mse'] == pytest.approx(.0044594379141926765)
    assert summary['metrics']['rule_ranking']['ndcg_at_3'] == pytest.approx(.9922077802420274)
    plots = reproduce('historical_v2', tmp_path / 'figures', public_dir=tmp_path)
    for suffix in ('png', 'svg', 'csv'):
        assert len(list(plots.glob('*.' + suffix))) == 3


def test_read_only_research_api_and_bilingual_template(tmp_path, monkeypatch):
    client = create_app(tmp_path / 'application.sqlite3').test_client()
    page = client.get('/').get_data(as_text=True)
    assert 'Survey Analysis &amp; Data Provenance' in page and 'Chinese (Simplified)' in page
    primary_before = client.get('/api/health').json['model_version']
    content = client.get('/api/research').json
    assert content['survey']['records_received'] == 156
    assert not research_lab.contains_row_data(content)
    assert content['experiments']['survey_informed_v1']['pairs_by_split']['test'] == 7200
    assert client.post('/api/research', json={'experiment': 'survey_informed_v1'}).status_code == 405
    assert client.get('/api/health').json['model_version'] == primary_before
    assert client.get('/.research_private/survey/PICO_Anonymized_Survey_Responses_156.csv').status_code == 404
    monkeypatch.setattr(research_lab, 'SURVEY_DIR', tmp_path)
    write_json(tmp_path / 'survey_statistics.json', {'release_policy': 'aggregate_only', 'schema_version': 1,
        'records_received': 100, 'records_accepted': 100, 'questions': [{'record_id': 'PRIVATE_FIXTURE'}]})
    assert client.get('/api/research').json['status'] == 'pending'


def test_static_release_snapshot(tmp_path):
    out = tmp_path / 'site'
    build(out)
    assert 'snapshot/research.json' in (out / 'index.html').read_text(encoding='utf-8')
    released = read_json(out / 'snapshot/research.json')
    assert released['survey']['dimensions'] == 15 and not research_lab.contains_row_data(released)
    assert not any(out.rglob('*.xlsx')) and not any(out.rglob('*Anonymized*'))
