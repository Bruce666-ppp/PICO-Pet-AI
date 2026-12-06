"""Read-only release data for the Model Lab and its Pages snapshot."""
from survey_data import SURVEY_DIR, read_json

ROW_FIELDS = {'record_id', 'user_id', 'profile', 'ip_address', 'submission_time', 'source_details',
              'other_allergy', 'individual_responses', 'raw_rows', 'rejections'}


def contains_row_data(value):
    if isinstance(value, dict):
        return any(key in ROW_FIELDS or key.startswith('Q11_') or contains_row_data(child)
                   for key, child in value.items())
    if isinstance(value, list):
        return any(contains_row_data(child) for child in value)
    return False


def read_release(filename, required):
    try:
        data = read_json(SURVEY_DIR / filename)
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or data.get('release_policy') != 'aggregate_only'
            or data.get('schema_version') != 1 or not required <= data.keys() or contains_row_data(data)):
        return None
    return data


def public_research():
    survey = read_release('survey_statistics.json', {'records_received', 'records_accepted', 'questions'})
    files = {'historical_v2': 'historical_experiment_summary.json',
             'survey_informed_v1': 'experiment_summary.json'}
    experiments = {}
    for experiment, filename in files.items():
        data = read_release(filename, {'experiment_id', 'metrics', 'users', 'pairs', 'loss'})
        experiments[experiment] = (data if data and data['experiment_id'] == experiment else
                                   {'experiment_id': experiment, 'status': 'pending'})
    return {'status': 'available' if survey else 'pending', 'survey': survey, 'experiments': experiments}
