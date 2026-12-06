"""Plot archived and survey-informed results using recorded data only."""
import argparse
import csv
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
from matplotlib import pyplot as plt

from survey_data import BASE, SURVEY_DIR, read_json, sha256, write_csv, write_json

ARCHIVE = BASE / 'data/synthetic_v2'
HISTORICAL = BASE / 'artifacts/historical_v2'
SURVEY_EXPERIMENT = BASE / 'artifacts/survey_informed_v1'
BLUE, PEACH = '#426EAE', '#C77742'


def archive_results():
    manifest = read_json(ARCHIVE / 'manifest.json')
    metrics = read_json(BASE / 'artifacts/metrics.json')
    for name, fingerprint in manifest['sha256'].items():
        if sha256(ARCHIVE / name) != fingerprint:
            raise ValueError(f'The archived dataset checksum failed for {name}.')
    if metrics['dataset_sha256'] != manifest['sha256']['ratings.csv']:
        raise ValueError('The archived metrics belong to a different dataset.')
    if metrics['model_sha256'] != sha256(BASE / 'artifacts/model.pt'):
        raise ValueError('The archived metrics and weights do not match.')
    with (ARCHIVE / 'profiles.csv').open(encoding='utf-8', newline='') as file:
        scenarios = {row['user_id']: row['scenario'] for row in csv.DictReader(file)}
    users = Counter(scenarios.values())
    eligible = Counter()
    with (ARCHIVE / 'ratings.csv').open(encoding='utf-8', newline='') as file:
        for row in csv.DictReader(file):
            eligible[scenarios[row['user_id']]] += int(row['eligible'])
    results = [{'scenario': name, 'users': count, 'eligible_pairs': eligible[name],
                'mean_eligible': eligible[name] / count} for name, count in sorted(users.items())]
    keys = ('model_mse', 'rule_mse', 'eligible_model_mse', 'eligible_test_rows', 'test_rows',
            'model_ranking', 'rule_ranking', 'best_epoch')
    return {'schema_version': 1, 'release_policy': 'aggregate_only', 'experiment_id': 'historical_v2',
            'status': 'completed', 'dataset_version': 'synthetic_v2',
            'source': 'independent_synthetic', 'users': manifest['users'], 'pairs': manifest['rows'],
            'pet_types': manifest['pet_types'], 'users_by_split': manifest['users_by_split'],
            'pairs_by_split': manifest['rows_by_split'], 'generation_seed': manifest['generator_seed'],
            'split_seed': manifest['split_seed'], 'training_seed': metrics['seed'],
            'dataset_sha256': metrics['dataset_sha256'], 'weights_sha256': metrics['model_sha256'],
            'training_config': {'architecture': [24, 64, 32, 16, 1]},
            'metrics': {**{k: metrics.get(k) for k in keys}, 'epochs_completed': len(metrics['history'])},
            'loss': metrics['history'], 'prediction_sample': metrics['prediction_sample'], 'scenarios': results}


def save_plot(out, name, fig, rows):
    fig.savefig(out / f'{name}.png', dpi=300, facecolor='white', bbox_inches='tight')
    fig.savefig(out / f'{name}.svg', facecolor='white', bbox_inches='tight')
    plt.close(fig)
    if rows:
        write_csv(out / f'{name}.csv', list(rows[0]), rows)


def loss_plot(out, rows, name):
    fig, ax = plt.subplots(figsize=(7.2, 4))
    ax.plot([r['epoch'] for r in rows], [r['train_bce'] for r in rows], color=BLUE, label='Training')
    ax.plot([r['epoch'] for r in rows], [r['val_bce'] for r in rows], color=PEACH, label='Validation')
    ax.set(title='Training and validation loss', xlabel='Epoch', ylabel='Binary cross-entropy')
    ax.legend(frameon=False)
    save_plot(out, name, fig, rows)


def score_plot(out, rows, name, reference, prediction, title):
    fig, ax = plt.subplots(figsize=(5.6, 5))
    ax.scatter([r[reference] for r in rows], [r[prediction] for r in rows], color=BLUE, alpha=.75)
    ax.plot([0, 1], [0, 1], '--', color='#65758B', label='Equal scores')
    ax.set(title=title, xlabel='Reference label (0–1)', ylabel='Predicted score (0–1)', xlim=(0, 1), ylim=(0, 1))
    ax.legend(frameon=False)
    save_plot(out, name, fig, rows)


def bar_plot(out, rows, name, labels, values, title, axis, maximum=None):
    fig, ax = plt.subplots(figsize=(7.7, 4.5))
    ax.barh([r[labels] for r in rows], [r[values] for r in rows], color=BLUE)
    ax.invert_yaxis()
    ax.set(title=title, xlabel=axis, xlim=(0, maximum))
    save_plot(out, name, fig, rows)


def distribution_plot(out, stats, comparison=None):
    fig, axes = plt.subplots(5, 3, figsize=(14, 14), layout='constrained')
    source = []
    for ax, question in zip(axes.flat, stats['questions']):
        rows = (question['categories'] if comparison is None else
                [row for row in comparison if row['question'] == question['id']])
        labels = ['Pooled' if r['code'] == 'pooled' else str(r['code']) for r in rows]
        x = list(range(len(rows)))
        observed = [r.get('observed_pct', r.get('pct')) for r in rows]
        ax.bar([i-.17 for i in x] if comparison else x, [p or 0 for p in observed],
               width=.34 if comparison else .6, label='Questionnaire', color=BLUE)
        if comparison:
            ax.bar([i+.17 for i in x], [r['synthetic_pct'] for r in rows], width=.34,
                   label='Synthetic', color=PEACH)
        ax.set(title=f"{question['id']} · {question['title_en']}", ylim=(0, 100), ylabel='Percent')
        ax.set_xticks(x, labels)
        source.extend({'question': question['id'], 'code': label, 'category': row['label_en'],
                       'observed_pct': p, 'synthetic_pct': row.get('synthetic_pct')}
                      for row, label, p in zip(rows, labels, observed))
    axes.flat[0].legend(frameon=False, fontsize=8)
    fig.supxlabel('Option code. Full labels and units are in the companion CSV.')
    save_plot(out, 'survey_vs_synthetic' if comparison else 'survey_distributions', fig, source)


def survey_plots(out, summary):
    stats = read_json(SURVEY_DIR / 'survey_statistics.json')
    distribution_plot(out, stats)
    distribution_plot(out, stats, summary['distribution_comparison'])
    loss_plot(out, summary['loss'], 'training_validation_loss')
    score_plot(out, summary['prediction_bins'], 'predicted_reference_scores', 'mean_reference',
               'mean_prediction', 'Mean scores by eligible reference-label band')
    metrics = summary['metrics']
    comparison = [{'method': name, 'test_mse': metrics[key + '_mse'],
                   'ndcg_at_3': metrics[key + '_ranking']['ndcg_at_3']}
                  for key, name in [('model', 'MLP'), ('rule', 'Expert system')]]
    fig, (left, right) = plt.subplots(1, 2, figsize=(7.2, 3.5), layout='constrained')
    for ax, key, title in [(left, 'test_mse', 'Test MSE'), (right, 'ndcg_at_3', 'NDCG@3')]:
        ax.bar([r['method'] for r in comparison], [r[key] for r in comparison], color=[BLUE, PEACH])
        ax.set(title=title, ylim=(0, 1 if key == 'ndcg_at_3' else max(r[key] for r in comparison)*1.16))
    save_plot(out, 'model_vs_expert_system', fig, comparison)
    associations = [dict(q, generated=s['cramers_v'], pair=q['x']+' × '+q['y'])
                    for q, s in zip(summary['validation']['observed_associations'],
                                    summary['validation']['synthetic_associations'])]
    fig, ax = plt.subplots(figsize=(7.3, 4))
    indices = list(range(len(associations)))
    ax.bar([i-.17 for i in indices], [r['cramers_v'] or 0 for r in associations], .34, label='Questionnaire', color=BLUE)
    ax.bar([i+.17 for i in indices], [r['generated'] or 0 for r in associations], .34, label='Synthetic', color=PEACH)
    ax.set_xticks(indices, [r['pair'] for r in associations])
    ax.set(ylim=(0, 1), ylabel='Bias-corrected Cramér’s V', title='Selected categorical relationships')
    ax.legend(frameon=False)
    save_plot(out, 'categorical_associations', fig, associations)
    bar_plot(out, summary['scenarios'], 'scenario_outcomes', 'name_en', 'eligible',
             'Eligible pets in independent stress scenarios', 'Eligible real pets', summary['pet_types'])
    bar_plot(out, summary['eligibility_by_pet'], 'eligibility_by_pet', 'name_en', 'eligible',
             'Rule eligibility across the generated dataset', 'Eligible synthetic users', summary['users'])


def reproduce(experiment, output=None, public_dir=SURVEY_DIR):
    historical = experiment == 'historical_v2'
    out = Path(output) if output else (HISTORICAL if historical else SURVEY_EXPERIMENT) / 'figures'
    out = out.resolve()
    if out.is_relative_to(ARCHIVE) or out in (BASE, BASE / 'artifacts'):
        raise ValueError('Choose a separate figure directory outside the preserved experiment.')
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'axes.spines.top': False, 'axes.spines.right': False,
                         'axes.grid': True, 'grid.alpha': .18, 'axes.axisbelow': True})
    out.mkdir(parents=True, exist_ok=True)
    if historical:
        old = archive_results()
        loss_plot(out, old['loss'], 'figure_3_1_training_validation_loss')
        score_plot(out, old['prediction_sample'], 'figure_3_2_predicted_reference', 'label', 'prediction',
                   'Archived eligible-pair predictions and reference labels')
        bar_plot(out, old['scenarios'], 'figure_3_3_eligible_by_scenario', 'scenario', 'mean_eligible',
                 'Mean eligible pets by archived user scenario', 'Mean number of eligible pets', old['pet_types']-1)
        write_json(Path(public_dir) / 'historical_experiment_summary.json', old)
    else:
        survey_plots(out, read_json(SURVEY_EXPERIMENT / 'evaluation_summary.json'))
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', choices=['historical_v2', 'survey_informed_v1'], required=True)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    print(f'Figures and source tables saved to {reproduce(args.experiment, args.out)}')
