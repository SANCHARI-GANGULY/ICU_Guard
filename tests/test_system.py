import json
from pathlib import Path
import pandas as pd
import pytest
from ml.train import clean_data
ROOT = Path(__file__).resolve().parents[1]


def test_cohorts_are_disjoint_and_complete():
    if not (ROOT / 'artifacts/splits.json').exists():
        pytest.skip('Optional offline dataset split audit: retrain with the original dataset first')
    splits = json.loads((ROOT / 'artifacts/splits.json').read_text())
    a, b, c = [set(splits[k]) for k in ['train', 'validation', 'test']]
    assert len(a) == 9000 and len(b) == len(c) == 3000
    assert not a & b and not a & c and not b & c
    assert len(a | b | c) == 15000
    metadata = json.loads((ROOT / 'artifacts/metadata.json').read_text())
    assert not {'mortality_label', 'patient_id', 'length_of_stay_days'} & set(metadata['features'])


def test_cleaning_does_not_invent_or_clip_valid_measurements():
    if not (ROOT / 'data/icu_raw.csv').exists():
        pytest.skip('Optional original-dataset cleaning audit: provide data/icu_raw.csv')
    raw = pd.read_csv(ROOT / 'data/icu_raw.csv').head(4)
    raw.loc[0, 'spo2_mean'] = 130
    raw.loc[1, 'heart_rate_mean'] = -5
    raw.loc[2, 'heart_rate_mean'] = 180
    raw = pd.concat([raw, raw.iloc[[3]]], ignore_index=True)
    clean, audit = clean_data(raw)
    assert audit['duplicates_removed'] == 1
    assert audit['invalid_measurements']['spo2_mean'] == 1
    assert pd.isna(clean.loc[0, 'spo2_mean'])
    assert pd.isna(clean.loc[1, 'heart_rate_mean'])
    assert clean.loc[2, 'heart_rate_mean'] == 180
    assert len(clean) == 4


def test_rule_scoring_and_missing_data():
    from backend.risk_rules import RuleConfig, assess
    config = RuleConfig().model_dump()
    normal = dict(heart_rate_mean=80, spo2_mean=98, respiratory_rate_mean=16, systolic_bp_mean=120, temperature_mean=36.8)
    assert assess(normal, config)['score'] == 0
    concerning = dict(heart_rate_mean=130, spo2_mean=88, respiratory_rate_mean=30, systolic_bp_mean=80, temperature_mean=39)
    result = assess(concerning, config)
    assert result['score'] == 8 and result['level'] == 'high'
    assert len(result['flags']) == 5
    assert sum(f['points'] for f in result['flags']) == 8
    incomplete = assess({**normal, 'spo2_mean': None}, config)
    assert incomplete['level'] == 'incomplete'
    assert incomplete['missing_fields'] == ['spo2_mean']
    assert incomplete['temporal_data'] is False
