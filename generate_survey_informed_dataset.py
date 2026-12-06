"""Sample new profiles from verified questionnaire categories and label them with PICO rules."""
import argparse
import json
import platform
import random
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from core import CATALOG_HASH, FLAGS, LIMITS, REAL_PETS, USER_KEYS, validate
from generate_dataset import target
from survey_data import (BASE, MAPPING_PATH, PRIVATE_DIR, RELATIONSHIPS, aggregate_distribution,
                         associations, checkbox_columns, load_mapping, question_code, read_json,
                         read_sanitised, sha256, write_csv, write_json)

DATASET = BASE / 'data/synthetic_survey_v1'
SOURCE = 'synthetic_survey_informed_v1'
MIN_PARENT_COUNT = 12
PRIOR_STRENGTH = 20
PAIR_FIELDS = ['user_id', 'profile', 'pet_id', 'score', 'split', 'source', 'eligible', 'teacher_score']
SPLITS = ('train', 'validation', 'test')


def model_domains(mapping):
    unresolved = [q['id'] for q in mapping['questions'] if q['verification_status'] != 'verified']
    if unresolved:
        raise ValueError('Resolve the questionnaire mappings before generating profiles: ' + ', '.join(unresolved))
    if {q['feature'] for q in mapping['questions']} != set(USER_KEYS):
        raise ValueError('The questionnaire mapping must match the 15 existing user features.')
    if ({key.removeprefix('Q11_') for key in checkbox_columns(mapping)} - {'none', 'other', 'uncertain'}
            != {pet['id'] for pet in REAL_PETS}):
        raise ValueError('Q11 must use the current real-pet IDs.')
    domains = {}
    for q in mapping['questions']:
        feature = q['feature']
        if feature == 'allergy':
            continue
        for option in q['options']:
            key = q['id'], option['code']
            if q['conversion'] == 'interval_uniform_grid':
                step = Decimal(str(q['step']))
                lower = Decimal(str(option['lower']))
                upper = Decimal(str(option['sampling_upper'] if option['upper'] is None else option['upper']))
                lo, hi = LIMITS[feature]
                if not step.is_finite() or step <= 0 or not lo <= lower <= upper <= hi:
                    raise ValueError(f"Unsupported interval for {q['id']} option {option['code']}.")
                first = int((lower / step).to_integral_value(rounding=ROUND_CEILING))
                inclusive = option['upper'] is not None and option['upper_inclusive']
                last = (int((upper / step).to_integral_value(rounding=ROUND_FLOOR)) if inclusive
                        else int((upper / step).to_integral_value(rounding=ROUND_CEILING)) - 1)
                if first > last or (feature in ('alone_hours', 'away_nights') and step % 1):
                    raise ValueError(f"Invalid sampling grid for {q['id']} option {option['code']}.")
                domains[key] = step, first, last
            elif q['conversion'] in ('boolean', 'ordinal_value'):
                value = option['value']
                valid = (type(value) is bool if feature in FLAGS else
                         type(value) is int and LIMITS[feature][0] <= value <= LIMITS[feature][1])
                if not valid:
                    raise ValueError(f"Invalid model value for {q['id']} option {option['code']}.")
                domains[key] = value
            else:
                raise ValueError(f"Invalid conversion method for {q['id']}.")
    return domains


def draw(rng, counts):
    keys = sorted(counts)
    return rng.choices(keys, weights=[counts[k] for k in keys], k=1)[0]


class SurveySampler:
    def __init__(self, rows, mapping):
        self.mappings = {q['id']: q for q in mapping['questions']}
        self.parents = {child: parent for parent, child in RELATIONSHIPS}
        self.order = [q for q in self.mappings if q != 'Q11' and q not in self.parents] + list(self.parents)
        self.domains = model_domains(mapping)
        self.allergy_columns = list(checkbox_columns(mapping))
        self.empirical = {q: Counter(row[q] for row in rows) for q in self.order}
        self.conditionals = defaultdict(Counter)
        self.allergy_patterns = Counter()
        for row in rows:
            self.allergy_patterns[tuple(row[key] for key in self.allergy_columns)] += 1
            for child, parent in self.parents.items():
                self.conditionals[child, row[parent]][row[child]] += 1
        self.empirical_size = len(rows)

    def sample(self, rng):
        codes, profile = {}, {}
        for question in self.order:
            marginal = self.empirical[question]
            parent_code = codes.get(self.parents.get(question))
            local = self.conditionals.get((question, parent_code), {})
            weights = marginal
            if sum(local.values()) >= MIN_PARENT_COUNT:
                weights = {code: local.get(code, 0) + PRIOR_STRENGTH * n / self.empirical_size
                           for code, n in marginal.items()}
            code = codes[question] = draw(rng, weights)
            domain = self.domains[question, code]
            value = float(domain[0] * rng.randint(domain[1], domain[2])) if isinstance(domain, tuple) else domain
            profile[self.mappings[question]['feature']] = value
        allergy = dict(zip(self.allergy_columns, draw(rng, self.allergy_patterns)))
        has_allergy = not bool(allergy['Q11_none'])
        codes['allergy'] = int(has_allergy)
        profile.update(allergy=has_allergy, has_allergy=has_allergy,
                       allergy_types=[p['id'] for p in REAL_PETS if allergy[f"Q11_{p['id']}"]],
                       allergy_uncertain=bool(allergy['Q11_uncertain']),
                       other_allergy='Other allergen selected' if allergy['Q11_other'] else '')
        return codes, validate(profile)


def distribution_results(observed, generated, mapping):
    public, distances = [], {}
    for q in mapping['questions']:
        question = q['id']
        a, b = (Counter(question_code(row, question) for row in rows) for rows in (observed, generated))
        distances[question] = round(sum(abs(a[k] / len(observed) - b[k] / len(generated))
                                        for k in a.keys() | b.keys()) / 2, 6)
        for group in aggregate_distribution(q, observed):
            simulated = sum(b[k] for k in group['codes'])
            pct = round(100 * simulated / len(generated), 4)
            public.append({'question': question, 'code': group['code'], 'unit': q['unit'],
                           'label_en': group['label_en'], 'label_zh': group['label_zh'],
                           'observed_count': group['count'], 'observed_pct': group['pct'],
                           'synthetic_count': simulated, 'synthetic_pct': pct,
                           'difference_pp': round(pct - group['pct'], 4) if group['pct'] is not None else None})
    return public, distances


def verify_clean_rows(rows, mapping):
    dimensions = [q for q in mapping['questions'] if q['id'] != 'Q11']
    choices = list(checkbox_columns(mapping))
    for row in rows:
        if any(row[q['id']] not in q['permitted_values'] for q in dimensions):
            raise ValueError('The local questionnaire file contains a code outside the verified options.')
        if (any(row[key] not in (0, 1) for key in choices) or not sum(row[key] for key in choices)
                or row['allergy'] != 1 - row['Q11_none']
                or row['Q11_none'] and sum(row[key] for key in choices) != 1):
            raise ValueError('The local questionnaire file contains inconsistent allergy flags.')


def generate(csv_path, out=DATASET, *, mapping_path=MAPPING_PATH, users=6000, seed=2026, split_seed=42):
    if users < 20:
        raise ValueError('At least 20 synthetic users are needed for the split.')
    out = Path(out).resolve()
    if out.is_relative_to(BASE) and out != DATASET and not out.is_relative_to(BASE / '.research_private'):
        raise ValueError('Choose data/synthetic_survey_v1, .research_private or a separate external output directory.')
    mapping = load_mapping(mapping_path)
    csv_path = Path(csv_path)
    audit = read_json(csv_path.parent / 'preprocessing_report.local.json')
    if audit['sanitised_sha256'] != sha256(csv_path) or audit['mapping_version'] != mapping['mapping_version']:
        raise ValueError('The survey export, preprocessing report and codebook must match. Rerun analyze_survey.py.')
    observed = read_sanitised(csv_path, mapping)
    if len(observed) != audit['records_accepted']:
        raise ValueError('The sanitised response count disagrees with the preprocessing report.')
    verify_clean_rows(observed, mapping)
    sampler = SurveySampler(observed, mapping)
    rng, label_rng = random.Random(seed), random.Random(seed + 1)
    code_keys = [q['id'] if q['id'] != 'Q11' else 'allergy' for q in mapping['questions']]
    observed_keys = {tuple(row[key] for key in code_keys) for row in observed}
    ids = [f'survey_syn_{i+1:06}' for i in range(users)]
    shuffled = ids.copy()
    random.Random(split_seed).shuffle(shuffled)
    assignment = {uid: SPLITS[0 if i < users * 70 // 100 else 1 if i < users * 85 // 100 else 2]
                  for i, uid in enumerate(shuffled)}
    seen, profiles, generated, pairs = set(), [], [], []
    rejected = Counter()
    eligible_by_split, eligible_by_pet = Counter(), Counter()
    for uid in ids:
        for _ in range(500):
            codes, profile = sampler.sample(rng)
            code_key = tuple(codes[key] for key in code_keys)
            fingerprint = tuple(profile[k] for k in USER_KEYS)
            if code_key in observed_keys or fingerprint in seen:
                rejected['matching_survey_code_vector' if code_key in observed_keys else 'duplicate_model_profile'] += 1
                continue
            seen.add(fingerprint)
            break
        else:
            raise ValueError('The verified profile space could not supply the requested number of unique profiles.')
        part = assignment[uid]
        generated.append(codes)
        raw = json.dumps(profile, sort_keys=True, separators=(',', ':'))
        profiles.append(dict(user_id=uid, split=part, source=SOURCE, **{key: profile[key] for key in USER_KEYS},
                             allergy_types=json.dumps(profile['allergy_types']),
                             allergy_uncertain=profile['allergy_uncertain'],
                             other_allergen_selected=bool(profile['other_allergy'])))
        for pet in REAL_PETS:
            score, teacher, ok = target(profile, pet, label_rng)
            pairs.append(dict(user_id=uid, profile=raw, pet_id=pet['id'], score=score, split=part,
                              source=SOURCE, eligible=int(ok), teacher_score=teacher))
            eligible_by_split[part] += int(ok)
            eligible_by_pet[pet['id']] += int(ok)
    comparison, tv = distribution_results(observed, generated, mapping)
    counts = Counter(assignment.values())
    manifest = {
        'dataset_id': SOURCE, 'dataset_version': '1.0', 'source': SOURCE, 'survey_records_used': len(observed),
        'questionnaire_source_filename': audit['source_filename'], 'input_sha256': audit['input_sha256'],
        'preprocessing_version': audit['preprocessing_version'], 'mapping_version': mapping['mapping_version'],
        'mapping_sha256': sha256(mapping_path), 'generator_seed': seed, 'label_seed': seed + 1, 'split_seed': split_seed,
        'generator': {'method': 'Empirical marginals with smoothed one-parent categorical conditionals',
                      'dependencies': RELATIONSHIPS, 'minimum_parent_count': MIN_PARENT_COUNT,
                      'marginal_prior_strength': PRIOR_STRENGTH,
                      'conversion': 'Uniform on each verified category grid, with documented caps for open-ended bands',
                      'allergy': 'Observed joint checkbox patterns sampled independently from the other dimensions'},
        'users': users, 'pet_types': len(REAL_PETS), 'rows': len(pairs), 'users_by_split': dict(counts),
        'rows_by_split': {k: v * len(REAL_PETS) for k, v in counts.items()},
        'eligible_rows_by_split': dict(eligible_by_split), 'eligible_rows_by_pet': dict(eligible_by_pet),
        'validation': {'total_variation_by_question': tv, 'observed_associations': associations(observed),
                       'synthetic_associations': associations(generated), 'validation_errors': 0,
                       'rejected_draws': dict(rejected), 'duplicate_profiles': 0, 'cross_split_duplicates': 0},
        'catalog_hash': CATALOG_HASH, 'catalog_file_sha256': sha256(BASE / 'data/pets.json'),
        'labels': {'method': 'Existing rule teacher. T = 0.70 B + 0.15 H*C + 0.15 R',
                   'noise_std': 0.025, 'eligible_score_clip': [0.01, 0.99], 'ineligible_score': 0},
        'software': {'python': platform.python_version(), 'openpyxl': version('openpyxl')},
        'limitations': ['Course sample of 156, with no population weighting or representativeness claim.',
                        'Within-band values and open-ended caps are simulation assumptions.',
                        'Synthetic rows provide no additional independent empirical evidence.',
                        'Labels measure agreement with synthetic rule targets.'],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='.survey-dataset-', dir=out.parent) as temporary:
        stage = Path(temporary)
        write_csv(stage / 'profiles.csv', list(profiles[0]), profiles)
        write_csv(stage / 'ratings.csv', PAIR_FIELDS, pairs)
        for part in SPLITS:
            write_csv(stage / f'{part}.csv', PAIR_FIELDS, (row for row in pairs if row['split'] == part))
        write_json(stage / 'pets_snapshot.json', REAL_PETS)
        write_csv(stage / 'distribution_comparison.csv', list(comparison[0]), comparison)
        manifest['sha256'] = {p.name: sha256(p) for p in sorted(stage.iterdir())}
        write_json(stage / 'manifest.json', manifest)
        for file in [*manifest['sha256'], 'manifest.json']:
            (stage / file).replace(out / file)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--survey-csv', type=Path, default=PRIVATE_DIR / 'PICO_Anonymized_Survey_Responses_156.csv')
    parser.add_argument('--mapping', type=Path, default=MAPPING_PATH)
    parser.add_argument('--users', type=int, default=6000)
    parser.add_argument('--seed', type=int, default=2026)
    parser.add_argument('--split-seed', type=int, default=42)
    parser.add_argument('--out', type=Path, default=DATASET)
    args = parser.parse_args()
    try:
        result = generate(args.survey_csv, args.out, mapping_path=args.mapping, users=args.users,
                          seed=args.seed, split_seed=args.split_seed)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f'Synthetic generation failed: {error}\n')
    print(json.dumps({key: result[key] for key in ('users', 'rows', 'users_by_split', 'eligible_rows_by_split')}, indent=2))
