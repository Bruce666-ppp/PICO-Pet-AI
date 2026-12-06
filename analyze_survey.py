"""Validate the questionnaire and export local records plus public aggregates."""
import argparse
from collections import Counter
from pathlib import Path

from survey_data import (MAPPING_PATH, MIN_PUBLIC_COUNT, PREPROCESSING_VERSION, PRIVATE_DIR,
                         SURVEY_DIR, aggregate_distribution, associations, load_mapping,
                         private_path, read_workbook, sanitised_columns, sha256, write_csv, write_json)


def analyze(path, mapping_path=MAPPING_PATH, public_dir=SURVEY_DIR, local_dir=PRIVATE_DIR,
            expected_records=None):
    path, public_dir = Path(path), Path(public_dir)
    local_dir = private_path(local_dir)
    if (public_dir.resolve() == local_dir or public_dir.resolve().is_relative_to(local_dir)
            or local_dir.is_relative_to(public_dir.resolve())):
        raise ValueError('Use different, non-nested local and public output directories.')
    mapping = load_mapping(mapping_path)
    expected = mapping['expected_records'] if expected_records is None else expected_records
    received, rows, rejections = read_workbook(path, mapping, expected)
    if not rows:
        raise ValueError('No complete, valid questionnaire responses were found.')
    local_dir.mkdir(parents=True, exist_ok=True)
    public_dir.mkdir(parents=True, exist_ok=True)
    name = f'PICO_Anonymized_Survey_Responses_{received}.csv'
    write_csv(local_dir / name, sanitised_columns(mapping), rows)
    issues = Counter((question, reason) for row in rejections for question, reason in row['issues'])
    report = {
        'preprocessing_version': PREPROCESSING_VERSION, 'mapping_version': mapping['mapping_version'],
        'source_filename': path.name, 'input_sha256': sha256(path),
        'records_received': received, 'records_accepted': len(rows), 'records_rejected': len(rejections),
        'source_columns': 32, 'questionnaire_dimensions': 15,
        'removed_columns': [*mapping['metadata_columns'], mapping['other_allergy_text_column']],
        'issues_by_question': {q['id']: {k: issues[q['id'], k] for k in
                               ('missing', 'invalid', 'contradictory_or_empty')} for q in mapping['questions']},
        'verified_questions': [q['id'] for q in mapping['questions'] if q['verification_status'] == 'verified'],
        'unresolved_questions': [q['id'] for q in mapping['questions'] if q['verification_status'] != 'verified'],
        'release_policy': 'Aggregate only. Public response-level consent has not been established.',
    }
    write_json(local_dir / 'preprocessing_report.local.json', dict(
        report, rejections=rejections, sanitised_sha256=sha256(local_dir / name),
        allergy_selection_counts={key: sum(r[key] for r in rows) for key in rows[0] if key.startswith('Q11_')},
    ))
    # Do not expose small validation tallies for allergy responses.
    public_report = dict(report, issues_by_question={
        question: {key: (None if question == 'Q11' and 0 < count < MIN_PUBLIC_COUNT else count)
                   for key, count in counts.items()} for question, counts in report['issues_by_question'].items()})
    write_json(public_dir / 'preprocessing_report.json', public_report)
    questions = [dict({k: q[k] for k in ('id', 'feature', 'title_en', 'title_zh', 'unit')},
                      categories=aggregate_distribution(q, rows)) for q in mapping['questions']]
    stats = {'schema_version': 1, 'release_policy': 'aggregate_only',
             'records_received': received, 'records_accepted': len(rows), 'dimensions': len(questions),
             'mapping_version': mapping['mapping_version'], 'minimum_public_count': MIN_PUBLIC_COUNT,
             'questions': questions, 'associations': associations(rows)}
    write_json(public_dir / 'survey_statistics.json', stats)
    fields = ['question', 'unit', 'code', 'label_en', 'label_zh', 'count', 'pct']
    for directory, filename, minimum in ((public_dir, 'survey_distributions.csv', MIN_PUBLIC_COUNT),
                                         (local_dir, 'survey_distributions.local.csv', 1)):
        write_csv(directory / filename, fields, (
            {**{k: v for k, v in category.items() if k in fields}, 'question': q['id'], 'unit': q['unit']}
            for q in mapping['questions'] for category in aggregate_distribution(q, rows, minimum)))
    write_csv(public_dir / 'survey_associations.csv', ['x', 'y', 'n', 'cramers_v'], stats['associations'])
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--mapping', type=Path, default=MAPPING_PATH)
    parser.add_argument('--public-out', type=Path, default=SURVEY_DIR)
    parser.add_argument('--private-out', type=Path, default=PRIVATE_DIR)
    parser.add_argument('--expected-records', type=int)
    args = parser.parse_args()
    try:
        report = analyze(args.input, args.mapping, args.public_out, args.private_out, args.expected_records)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f'Survey analysis failed: {error}\n')
    print(f"Received {report['records_received']} records. Accepted {report['records_accepted']}. "
          f"Verified {len(report['verified_questions'])} question mappings.")
