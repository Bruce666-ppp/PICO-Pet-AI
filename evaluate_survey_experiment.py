"""Verify a survey-informed checkpoint and export privacy-safe evaluation summaries."""
import argparse
import csv
import platform
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

from core import BASE, DEFAULT, PET_TEXT, REAL_PETS
from engine import Recommender
from generate_survey_informed_dataset import DATASET, SOURCE
from survey_data import MIN_PUBLIC_COUNT, SURVEY_DIR, read_json, sha256, write_json
from train import read_real, tensors

EXPERIMENT = BASE / 'artifacts/survey_informed_v1'
SCENARIOS = (
    ('standard', 'Standard care profile', '标准照护条件', {}),
    ('limited_time', 'Limited daily care time', '每日照护时间有限', {'time': 0.2}),
    ('housing_restricted', 'Housing restricts pets', '居所不允许养宠物', {'pet_allowed': False}),
    ('unknown_allergen', 'Uncertain allergy', '过敏原不确定', {'allergy': True}),
    ('well_resourced', 'High care resources', '照护资源充足',
     {'space': 40, 'time': 5, 'budget': 2000, 'years': 17, 'habitat_control': True, 'live_insects': True}),
)
METRIC_KEYS = (
    'model_mse', 'rule_mse', 'eligible_model_mse', 'eligible_rule_mse', 'eligible_test_rows',
    'model_ranking', 'rule_ranking', 'best_epoch', 'epochs_completed', 'test_rows',
)


def eligible_score_bins(labels, predictions, eligible):
    groups = defaultdict(list)
    for label, prediction, ok in zip(labels, predictions, eligible):
        if ok:
            groups[min(9, int(label * 10))].append((float(label), float(prediction)))
    return [{'bin': index, 'count': len(points), 'mean_reference': round(float(np.mean(points, axis=0)[0]), 6),
             'mean_prediction': round(float(np.mean(points, axis=0)[1]), 6)}
            for index, points in sorted(groups.items()) if len(points) >= MIN_PUBLIC_COUNT]


def evaluate(dataset=DATASET, experiment=EXPERIMENT, public_dir=SURVEY_DIR):
    dataset, experiment, public_dir = map(Path, (dataset, experiment, public_dir))
    metadata = read_json(dataset / 'manifest.json')
    metrics = read_json(experiment / 'metrics.json')
    for file, digest in metadata['sha256'].items():
        if sha256(dataset / file) != digest:
            raise ValueError(f'The generated dataset failed its checksum for {file}.')
    if (metadata['source'] != SOURCE or metrics['source'] != SOURCE
            or metrics['dataset_sha256'] != metadata['sha256']['ratings.csv']
            or metrics['model_sha256'] != sha256(experiment / 'model.pt')):
        raise ValueError('The experiment checkpoint, metrics and dataset must be from the same training run.')
    recommender = Recommender(experiment / 'model.pt')
    if recommender.metrics is None:
        raise ValueError('The isolated checkpoint did not load with its recorded metrics.')
    test = read_real(dataset / 'test.csv')
    raw_eligibility = []
    with (dataset / 'test.csv').open(encoding='utf-8', newline='') as file:
        raw_eligibility = [int(row['eligible']) for row in csv.DictReader(file)]
    if len(test) != metrics['test_rows'] or sum(raw_eligibility) != metrics['eligible_test_rows']:
        raise ValueError('The held-out records disagree with the training evaluation.')
    x, y = tensors(test)
    with torch.inference_mode():
        predictions = recommender.model(x).sigmoid().numpy()
    mse = float(np.mean((predictions - y.numpy()) ** 2))
    if not np.isclose(metrics['model_mse'], mse, rtol=1e-5):
        raise ValueError('Recomputed held-out MSE disagrees with the saved run.')
    scenarios = []
    for key, en, zh, values in SCENARIOS:
        result = recommender.recommend(DEFAULT | values, require_model=True)
        if result['eligible_count'] is None:
            raise ValueError(f'The experimental model could not score the {key} scenario.')
        scenarios.append({'id': key, 'name_en': en, 'name_zh': zh, 'eligible': result['eligible_count'],
                          'status': result['recommendation_status'],
                          'top_pet': next((r['id'] for r in result['recommended_pets']), None),
                          'virtual_fallback': result['fallback_triggered']})
    with (dataset / 'distribution_comparison.csv').open(encoding='utf-8', newline='') as file:
        comparison = list(csv.DictReader(file))
    for row in comparison:
        for key in ('observed_count', 'synthetic_count'):
            row[key] = int(row[key]) if row[key] else None
        for key in ('observed_pct', 'synthetic_pct', 'difference_pp'):
            row[key] = float(row[key]) if row[key] else None
    summary = {
        'schema_version': 1, 'release_policy': 'aggregate_only',
        'experiment_id': 'survey_informed_v1', 'status': 'completed',
        'dataset_version': metadata['dataset_version'], 'source': SOURCE,
        'survey_records': metadata['survey_records_used'], 'users': metadata['users'],
        'pairs': metadata['rows'], 'pet_types': metadata['pet_types'],
        'users_by_split': metadata['users_by_split'], 'pairs_by_split': metadata['rows_by_split'],
        'generation_seed': metadata['generator_seed'], 'split_seed': metadata['split_seed'],
        'training_seed': metrics['seed'], 'training_config': metrics['training_config'],
        'dataset_sha256': metrics['dataset_sha256'], 'weights_sha256': metrics['model_sha256'],
        'mapping_sha256': metadata['mapping_sha256'], 'catalog_sha256': metadata['catalog_file_sha256'],
        'metrics': {key: metrics[key] for key in METRIC_KEYS}, 'loss': metrics['history'],
        'prediction_bins': eligible_score_bins(y.numpy(), predictions, raw_eligibility),
        'scenarios': scenarios,
        'eligibility_by_pet': [{'id': pet['id'], 'name_en': PET_TEXT[pet['id']]['display_name'],
                               'name_zh': pet['display_name'],
                               'eligible': metadata['eligible_rows_by_pet'][pet['id']]} for pet in REAL_PETS],
        'validation': metadata['validation'],
        'distribution_comparison': comparison,
        'generation_method': metadata['generator']['method'],
        'software': {'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__},
    }
    config_keys = ('dataset_sha256', 'weights_sha256', 'mapping_sha256', 'catalog_sha256',
                   'generation_seed', 'split_seed', 'training_seed', 'training_config', 'software')
    write_json(experiment / 'experiment_config.json', {key: summary[key] for key in config_keys})
    write_json(experiment / 'evaluation_summary.json', summary)
    public_dir.mkdir(parents=True, exist_ok=True)
    write_json(public_dir / 'experiment_summary.json', summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=DATASET)
    parser.add_argument('--experiment-dir', type=Path, default=EXPERIMENT)
    parser.add_argument('--public-out', type=Path, default=SURVEY_DIR)
    args = parser.parse_args()
    result = evaluate(args.dataset, args.experiment_dir, args.public_out)
    print(f"Verified the isolated checkpoint and evaluated {result['metrics']['test_rows']} held-out pairs.")
