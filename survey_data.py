"""Read the questionnaire and publish only aggregate, disclosure-controlled data."""
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
SURVEY_DIR = BASE / 'data/survey'
PRIVATE_DIR = BASE / '.research_private/survey'
MAPPING_PATH = SURVEY_DIR / 'question_mapping.json'
PREPROCESSING_VERSION = '1.0'
MIN_PUBLIC_COUNT = 10
RELATIONSHIPS = (
    ('Q3', 'Q1'), ('Q2', 'Q12'), ('Q8', 'Q7'), ('Q4', 'Q10'), ('Q1', 'Q9'),
)


def sha256(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n',
                          encoding='utf-8', newline='\n')


def write_csv(path, fields, rows):
    with Path(path).open('w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def load_mapping(path=MAPPING_PATH):
    mapping = read_json(path)
    questions = mapping['questions']
    if mapping['schema_version'] != 1 or [q['id'] for q in questions] != [
            f'Q{i}' for i in range(1, 16)]:
        raise ValueError('Expected version 1 with the 15 numbered questionnaire dimensions.')
    if len({q['feature'] for q in questions}) != len(questions):
        raise ValueError('Each question must map to a different feature.')
    for q in questions:
        codes = [o['code'] for o in q['options']]
        if len(codes) != len(set(codes)) or not codes:
            raise ValueError(f"{q['id']} has duplicated or missing option codes.")
        if q['id'] != 'Q11' and set(codes) != set(q['permitted_values']):
            raise ValueError(f"{q['id']} has inconsistent permitted codes.")
    multi = questions[10]
    meanings = [o['meaning'] for o in multi['options']]
    if (multi['conversion'] != 'multi_select' or multi['permitted_values'] != [0, 1]
            or len(meanings) != len(set(meanings)) or not {'none', 'other', 'uncertain'} <= set(meanings)):
        raise ValueError('Q11 must define unique binary allergy selections.')
    headers = source_headers(mapping)
    if len(headers) != 32 or len(set(headers)) != 32:
        raise ValueError('The mapping must account for all 32 unique source columns.')
    return mapping


def source_headers(mapping):
    columns = list(mapping['metadata_columns']) + [mapping['other_allergy_text_column']]
    for q in mapping['questions']:
        if q['id'] == 'Q11':
            columns.extend(o['column'] for o in q['options'])
        else:
            columns.append(q['column'])
    return columns


def coded_value(value, permitted):
    if value is None or isinstance(value, str) and not value.strip():
        return None, 'missing'
    if type(value) is int and value in permitted:
        return value, None
    if isinstance(value, str) and 1 <= len(value.strip()) <= 3 and value.strip().isascii() and value.strip().isdigit():
        number = int(value.strip())
        if number in permitted:
            return number, None
    return None, 'invalid'


def checkbox_columns(mapping):
    return {f"Q11_{option['meaning']}": option['column']
            for option in mapping['questions'][10]['options']}


def clean_row(index, source, mapping):
    clean = {'record_id': f'S{index:06}'}
    issues = []
    for q in mapping['questions']:
        question = q['id']
        if question == 'Q11':
            fields = checkbox_columns(mapping)
            parsed = {k: coded_value(source.get(col), [0, 1]) for k, col in fields.items()}
            present_errors = {error for _, error in parsed.values() if error}
            issues.extend((question, error) for error in sorted(present_errors))
            if present_errors:
                continue
            values = {k: value for k, (value, _) in parsed.items()}
            positive = sum(values.values()) - values['Q11_none']
            if values['Q11_none'] and positive or not sum(values.values()):
                issues.append((question, 'contradictory_or_empty'))
                continue
            clean.update(values, allergy=int(bool(positive)))
            continue
        value, error = coded_value(source.get(q['column']), q['permitted_values'])
        if error:
            issues.append((question, error))
        else:
            clean[question] = value
    return clean, issues


def read_workbook(path, mapping, expected_records):
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        expected_headers = set(source_headers(mapping))
        sheets = []
        for sheet in workbook.worksheets:
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, ())
            if len(header) == 32 and set(header) == expected_headers:
                sheets.append((header, rows))
        if len(sheets) != 1:
            raise ValueError('Expected one sheet bearing the 32-column questionnaire schema.')
        header, rows = sheets[0]
        received = 0
        accepted, rejections = [], []
        for values in rows:
            if all(value is None for value in values):
                continue
            received += 1
            clean, issues = clean_row(received, dict(zip(header, values)), mapping)
            if issues:
                rejections.append({'record_id': clean['record_id'], 'issues': issues})
            else:
                accepted.append(clean)
        if received != expected_records:
            raise ValueError(f'Expected {expected_records} responses but found {received}.')
        return received, accepted, rejections
    finally:
        workbook.close()


def sanitised_columns(mapping):
    return (['record_id'] + [f'Q{i}' for i in range(1, 11)] +
            list(checkbox_columns(mapping)) + ['allergy'] + [f'Q{i}' for i in range(12, 16)])


def read_sanitised(path, mapping):
    with Path(path).open(encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file)
        fields = sanitised_columns(mapping)
        if reader.fieldnames != fields:
            raise ValueError('Use the local sanitised CSV produced by analyze_survey.py.')
        rows = []
        for row in reader:
            try:
                clean = {'record_id': row['record_id']}
                clean.update({field: int(row[field]) for field in fields[1:]})
                rows.append(clean)
            except (ValueError, TypeError):
                raise ValueError('The local sanitised CSV contains an invalid code.') from None
        if not rows or len({row['record_id'] for row in rows}) != len(rows):
            raise ValueError('The local sanitised CSV must contain nonempty, unique responses.')
        return rows


def question_code(row, question):
    return row['allergy'] if question == 'Q11' else row[question]


def cramers_v(pairs):
    """Bias-corrected Cramér's V for coded categories, with no ordinal distance."""
    observed = Counter(pairs)
    xs, ys = Counter(), Counter()
    for (x, y), count in observed.items():
        xs[x] += count
        ys[y] += count
    n = sum(observed.values())
    if n < 2 or min(len(xs), len(ys)) < 2:
        return None
    chi2 = 0
    for x, a in xs.items():
        for y, b in ys.items():
            expected = a * b / n
            chi2 += (observed[x, y] - expected) ** 2 / expected
    r, c = len(xs) - 1, len(ys) - 1
    corrected = max(0, chi2 / n - r * c / (n - 1))
    denominator = min(r - r * r / (n - 1), c - c * c / (n - 1))
    return math.sqrt(corrected / denominator) if denominator > 0 else None


def associations(rows):
    result = []
    for x, y in RELATIONSHIPS:
        v = cramers_v((row[x], row[y]) for row in rows)
        result.append({'x': x, 'y': y, 'n': len(rows),
                       'cramers_v': round(v, 4) if v is not None else None})
    return result


def question_options(q):
    if q['id'] == 'Q11':
        return [
            {'code': 0, 'label_en': 'No known allergy', 'label_zh': '无已知动物相关过敏'},
            {'code': 1, 'label_en': 'Allergy reported or unsure', 'label_zh': '报告过敏或不确定'},
        ]
    return [{'code': o['code'], 'label_en': o.get('label_en', f"Code {o['code']}"),
             'label_zh': o.get('label_zh', f"编码 {o['code']}")} for o in q['options']]


def aggregate_distribution(q, rows, minimum=MIN_PUBLIC_COUNT):
    counts = Counter(question_code(row, q['id']) for row in rows)
    options = question_options(q)
    safe = [o for o in options if counts[o['code']] == 0 or counts[o['code']] >= minimum]
    pooled = [o for o in options if 0 < counts[o['code']] < minimum]
    # Pool an additional category when the complement would disclose a small count.
    if pooled and sum(counts[o['code']] for o in pooled) < minimum:
        candidates = [o for o in safe if counts[o['code']]]
        if candidates:
            extra = min(candidates, key=lambda o: (counts[o['code']], o['code']))
            safe.remove(extra)
            pooled.append(extra)
    bins = [dict(o, codes=[o['code']]) for o in safe]
    if pooled:
        bins.append({'code': 'pooled', 'codes': sorted(o['code'] for o in pooled),
                     'label_en': 'Small categories combined', 'label_zh': '小样本类别合并'})
    result = []
    for item in bins:
        count = sum(counts[code] for code in item['codes'])
        publishable = count == 0 or count >= minimum
        result.append(dict(item, count=count if publishable else None,
                           pct=round(100 * count / len(rows), 4) if publishable and rows else None))
    return result


def private_path(path):
    """Keep locally derived response-level outputs outside the public project tree."""
    path = Path(path).resolve()
    private = BASE / '.research_private'
    if path.is_relative_to(BASE) and not path.is_relative_to(private):
        raise ValueError('Place response-level outputs under .research_private or outside the repository.')
    return path
