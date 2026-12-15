"""Reproducible, dataset-only mortality prediction. No generated patient readings."""
from pathlib import Path
import hashlib
import json
import warnings
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import train_test_split
from sklearn.metrics import (roc_auc_score, average_precision_score, precision_score,
                            recall_score, f1_score, accuracy_score, confusion_matrix,
                            brier_score_loss, precision_recall_curve, roc_curve)

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / 'artifacts'
TARGET = 'mortality_label'
# Length of stay is only known after the admission. No ID or outcome as predictors.
EXCLUDED = ['patient_id', TARGET, 'length_of_stay_days']
CATEGORICAL = ['gender', 'admission_type']
BINARY = ['ventilation_required', 'vasopressor_used', 'sepsis_flag']


def clean_data(raw):
    data = raw.copy()
    data.columns = data.columns.str.strip().str.lower()
    missing_before = int(data.isna().sum().sum())
    duplicates = int(data.duplicated().sum())
    data = data.drop_duplicates().copy()
    for name in data.columns:
        if data[name].dtype == object:
            data[name] = data[name].str.strip().replace('', np.nan)
    numeric = [c for c in data if c not in ['patient_id', *CATEGORICAL]]
    coerced = 0
    for col in numeric:
        before = data[col].notna()
        data[col] = pd.to_numeric(data[col], errors='coerce').replace([np.inf, -np.inf], np.nan)
        coerced += int((before & data[col].isna()).sum())
    bad_target = ~data[TARGET].isin([0, 1])
    invalid_targets = int(bad_target.sum())
    data = data.loc[~bad_target].copy()
    # Broad measurement validity checks, not clinical alert thresholds. Keep extreme valid data.
    limits = {'age': (0, 120), 'spo2_mean': (0, 100), 'temperature_mean': (25, 45)}
    for c in numeric:
        if c not in [TARGET, 'age', 'spo2_mean', 'temperature_mean', *BINARY]:
            limits[c] = (0, float('inf'))
    invalid = {}
    for col, (low, high) in limits.items():
        mask = data[col].notna() & ~data[col].between(low, high)
        invalid[col] = int(mask.sum())
        data.loc[mask, col] = np.nan
    for col in BINARY:
        mask = data[col].notna() & ~data[col].isin([0, 1])
        invalid[col] = int(mask.sum())
        data.loc[mask, col] = np.nan
    if data.patient_id.isna().any() or data.patient_id.duplicated().any():
        raise ValueError('Patient IDs must be present and unique; grouped splitting is required for repeated IDs.')
    report = dict(raw_rows=len(raw), cleaned_rows=len(data), duplicates_removed=duplicates,
                  invalid_target_rows_removed=invalid_targets, missing_cells_before=missing_before,
                  non_numeric_cells=coerced, invalid_measurements=invalid,
                  missing_cells_after=int(data.isna().sum().sum()),
                  imputation='Training-fold median for numeric values; most frequent training-fold category. Indicators retained.',
                  outlier_policy='Keep physiologically possible extremes; no statistical clipping or smoothing.',
                  source_format='CSV text despite the .csv.xls extension',
                  temporal_data=False, excluded_predictors=EXCLUDED)
    return data, report


def make_pipeline(estimator, numeric):
    pre = ColumnTransformer([
        ('numeric', Pipeline([('impute', SimpleImputer(strategy='median', add_indicator=True)),
                              ('scale', StandardScaler())]), numeric),
        ('category', Pipeline([('impute', SimpleImputer(strategy='most_frequent')),
                               ('encode', OneHotEncoder(handle_unknown='ignore', sparse_output=False))]), CATEGORICAL)
    ])
    return Pipeline([('preprocess', pre), ('model', estimator)])


def metrics(y, p, threshold):
    pred = p >= threshold
    fpr, tpr, _ = roc_curve(y, p)
    indices = np.linspace(0, len(fpr)-1, min(80, len(fpr))).astype(int)
    return dict(accuracy=accuracy_score(y, pred), precision=precision_score(y, pred, zero_division=0),
                recall=recall_score(y, pred), f1=f1_score(y, pred), roc_auc=roc_auc_score(y, p),
                pr_auc=average_precision_score(y, p), brier=brier_score_loss(y, p),
                confusion_matrix=confusion_matrix(y, pred).tolist(),
                roc_curve=[dict(fpr=float(fpr[i]), tpr=float(tpr[i])) for i in indices])


def train():
    ARTIFACTS.mkdir(exist_ok=True)
    raw_path = ROOT / 'data/icu_raw.csv'
    data, audit = clean_data(pd.read_csv(raw_path))
    data.to_csv(ROOT / 'data/icu_clean.csv', index=False)
    features = [c for c in data if c not in EXCLUDED]
    numeric = [c for c in features if c not in CATEGORICAL]
    train_ids, test_ids = train_test_split(data.index, test_size=.2, stratify=data[TARGET], random_state=42)
    train_ids, val_ids = train_test_split(train_ids, test_size=.25, stratify=data.loc[train_ids, TARGET], random_state=42)
    x, y = data[features], data[TARGET].astype(int)
    candidates = {
        'Logistic regression': LogisticRegression(max_iter=1500, random_state=42),
        'Random forest': RandomForestClassifier(n_estimators=250, min_samples_leaf=10, max_features=.8, n_jobs=-1, random_state=42),
        'Gradient boosting': HistGradientBoostingClassifier(max_iter=180, max_leaf_nodes=15, l2_regularization=5, random_state=42),
    }
    models, comparison = {}, []
    for name, estimator in candidates.items():
        model = CalibratedClassifierCV(make_pipeline(estimator, numeric), method='sigmoid', cv=3)
        model.fit(x.loc[train_ids], y.loc[train_ids])
        p = model.predict_proba(x.loc[val_ids])[:, 1]
        comparison.append(dict(name=name, validation=metrics(y.loc[val_ids], p, .5)))
        models[name] = model
        print(name, 'validation ROC-AUC', roc_auc_score(y.loc[val_ids], p), flush=True)
    # Model selection is validation-only. Hold-out test is opened once after selection.
    selected = max(comparison, key=lambda row: row['validation']['pr_auc'])['name']
    model = models[selected]
    validation_p = model.predict_proba(x.loc[val_ids])[:, 1]
    precision, recall, thresholds = precision_recall_curve(y.loc[val_ids], validation_p)
    eligible = np.where(recall[:-1] >= .85)[0]
    threshold = float(thresholds[eligible[np.argmax(precision[:-1][eligible])]]) if len(eligible) else .5
    test_p = model.predict_proba(x.loc[test_ids])[:, 1]
    # Dataset-derived contextual percentile flags, separate from mortality prediction.
    quantiles = {}
    for col in ['heart_rate_mean', 'spo2_mean', 'systolic_bp_mean', 'respiratory_rate_mean', 'temperature_mean', 'lactate_mean']:
        quantiles[col] = [float(data.loc[train_ids, col].quantile(.05)), float(data.loc[train_ids, col].quantile(.95))]
    probs = model.predict_proba(x)[:, 1]
    data['risk_probability'] = probs
    train_set, validation_set = set(train_ids), set(val_ids)
    data['split'] = ['train' if i in train_set else 'validation' if i in validation_set else 'test' for i in data.index]
    data.to_json(ARTIFACTS / 'patients.json', orient='records', indent=0)
    joblib.dump(dict(model=model, features=features, threshold=threshold, quantiles=quantiles), ARTIFACTS / 'model.joblib')
    split_map = dict(train=data.loc[train_ids, 'patient_id'].tolist(), validation=data.loc[val_ids, 'patient_id'].tolist(), test=data.loc[test_ids, 'patient_id'].tolist())
    (ARTIFACTS / 'splits.json').write_text(json.dumps(split_map, indent=2))
    info = dict(selected_model=selected, version='icuguard-1.0', target=TARGET,
                target_description='Mortality outcome in the supplied dataset; prediction horizon is unspecified.',
                source_sha256=hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                source_name='ICU_Patient_Monitoring_Mortality_Prediction_15000.csv.xls',
                row_count=len(data), features=features, seed=42,
                splits=dict(train=len(train_ids), validation=len(val_ids), test=len(test_ids)),
                mortality_prevalence=float(y.mean()), threshold=threshold,
                threshold_policy='Highest validation precision at recall >= 85%; prototype operating point.',
                calibration='Sigmoid calibration with 3-fold CV within training set only.',
                selection_metric='Validation PR-AUC', comparison=comparison,
                test=metrics(y.loc[test_ids], test_p, threshold), audit=audit, quantiles=quantiles,
                limitations=['Dataset provenance and collection times are unknown.',
                    'Cross-sectional ICU summaries do not support real-time deterioration or trend claims.',
                    'APACHE/SOFA and treatment summaries may be unavailable at admission; this model is retrospective.',
                    'No external validation. Performance does not establish clinical utility.',
                    'Operational patients are registered separately; training rows are never loaded into the active patient registry.',
                    'Alert cutoffs are dataset percentiles and model operating points, not validated medical thresholds.'])
    (ARTIFACTS / 'metadata.json').write_text(json.dumps(info, indent=2))
    reports = ROOT / 'reports'
    reports.mkdir(exist_ok=True)
    (reports / 'model-evaluation.json').write_text(json.dumps(info, indent=2))
    (reports / 'data-quality.json').write_text(json.dumps(audit, indent=2))
    data.drop(columns=['risk_probability', 'split']).describe(include='all').to_csv(reports / 'dataset-summary.csv')
    data[numeric + [TARGET]].corr().to_csv(reports / 'feature-correlations.csv')
    print(json.dumps(dict(selected_model=selected, threshold=threshold, test=info['test'], audit=audit), indent=2))


if __name__ == '__main__':
    warnings.filterwarnings('ignore', category=FutureWarning)
    train()
