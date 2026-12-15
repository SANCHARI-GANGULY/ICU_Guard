"""Operational patient records, kept separate from all training examples."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from typing import Literal
import json
import sqlite3
import uuid
import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .risk_rules import RuleConfig, assess

CLINICAL_DB = Path(__file__).resolve().parent / 'clinical.sqlite3'
DEPARTMENTS = ['Nursing', 'Laboratory', 'ECG', 'Doctor']
VITALS = ['heart_rate', 'spo2', 'temperature', 'respiratory_rate', 'systolic_bp']
ALLOWED = {
    'Nursing': set(VITALS + ['diastolic_bp']),
    'Laboratory': {'glucose', 'lactate', 'urine_output'},
    'ECG': {'heart_rate'},
    'Doctor': {'comorbidity_score', 'apache_score', 'sofa_score', 'sepsis_flag', 'ventilation_required', 'vasopressor_used', 'mortality_outcome'},
}


def now():
    return datetime.now(timezone.utc)


@contextmanager
def database():
    con = sqlite3.connect(CLINICAL_DB, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS clinical_patients (
          id TEXT PRIMARY KEY, details TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS clinical_observations (
          id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES clinical_patients(id),
          department TEXT NOT NULL, entered_by TEXT NOT NULL, observed_at TEXT NOT NULL,
          received_at TEXT NOT NULL, values_json TEXT NOT NULL, notes TEXT NOT NULL,
          request_id TEXT NOT NULL, UNIQUE(patient_id,request_id));
        CREATE INDEX IF NOT EXISTS observation_patient_time ON clinical_observations(patient_id, observed_at);
        CREATE TABLE IF NOT EXISTS clinical_assessments (
          id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES clinical_patients(id),
          observation_id TEXT NOT NULL UNIQUE, evaluated_at TEXT NOT NULL, result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS clinical_alerts (
          id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES clinical_patients(id),
          assessment_id TEXT NOT NULL, severity TEXT NOT NULL, message TEXT NOT NULL,
          created_at TEXT NOT NULL, acknowledged_at TEXT, acknowledged_by TEXT, resolved_at TEXT);
        ''')
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


class PatientInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    age: float = Field(ge=0, le=120)
    gender: Literal['Male', 'Female', 'Other', 'Unknown']
    bed: str = Field(min_length=1, max_length=40)
    department: str = Field(default='ICU', min_length=1, max_length=60)
    doctor: str = Field(min_length=2, max_length=100)
    admission_type: Literal['Emergency', 'Urgent', 'Elective'] = 'Urgent'
    diagnosis: str = Field(default='', max_length=500)


class ClinicalValues(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    heart_rate: float | None = Field(None, ge=1, le=300)
    spo2: float | None = Field(None, ge=0, le=100)
    temperature: float | None = Field(None, ge=25, le=45)
    respiratory_rate: float | None = Field(None, ge=0, le=100)
    systolic_bp: float | None = Field(None, ge=1, le=300)
    diastolic_bp: float | None = Field(None, ge=1, le=200)
    glucose: float | None = Field(None, ge=0, le=2000)
    lactate: float | None = Field(None, ge=0, le=50)
    urine_output: float | None = Field(None, ge=0, le=20000)
    comorbidity_score: float | None = Field(None, ge=0, le=100)
    apache_score: float | None = Field(None, ge=0, le=100)
    sofa_score: float | None = Field(None, ge=0, le=30)
    sepsis_flag: Literal[0, 1] | None = None
    ventilation_required: Literal[0, 1] | None = None
    vasopressor_used: Literal[0, 1] | None = None
    # Known follow-up outcome, never a predictor or a substitute for assessment.
    mortality_outcome: Literal[0, 1] | None = None


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    department: Literal['Nursing', 'Laboratory', 'ECG', 'Doctor']
    entered_by: str = Field(min_length=2, max_length=100)
    observed_at: datetime
    values: ClinicalValues
    notes: str = Field(default='', max_length=2000)
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=8, max_length=100)

    @model_validator(mode='after')
    def validate_entry(self):
        if self.observed_at.tzinfo is None:
            raise ValueError('Measurement time must include a timezone')
        if self.observed_at > now() + timedelta(minutes=5):
            raise ValueError('Measurement time cannot be in the future')
        values = self.values.model_dump(exclude_none=True)
        if not values and not (self.department == 'ECG' and self.notes):
            raise ValueError('Enter at least one measurement, or an ECG note')
        if set(values) - ALLOWED[self.department]:
            raise ValueError('Some measurements do not belong to the selected department')
        if values.get('diastolic_bp', 0) > values.get('systolic_bp', 300):
            raise ValueError('Diastolic pressure cannot exceed systolic pressure')
        return self


class AcknowledgeInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    acknowledged_by: str = Field(min_length=2, max_length=100)


def require_patient(con, patient_id):
    row = con.execute('SELECT * FROM clinical_patients WHERE id=?', (patient_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Registered patient not found')
    return dict(id=row['id'], **json.loads(row['details']), created_at=row['created_at'])


def observations(con, patient_id):
    return [dict(id=r['id'], department=r['department'], entered_by=r['entered_by'], observed_at=r['observed_at'],
                 received_at=r['received_at'], values=json.loads(r['values_json']), notes=r['notes'])
            for r in con.execute('SELECT * FROM clinical_observations WHERE patient_id=? ORDER BY observed_at ASC, received_at ASC, rowid ASC', (patient_id,))]


def evaluate_patient(patient, entries, state):
    latest, provenance = {}, {}
    for entry in entries:
        for key, value in entry['values'].items():
            latest[key] = value
            provenance[key] = dict(observed_at=entry['observed_at'], department=entry['department'], entered_by=entry['entered_by'])
    # Freshness is an application setting, not a clinical protocol.
    stale = [k for k in VITALS if k in provenance and now() - datetime.fromisoformat(provenance[k]['observed_at']) > timedelta(minutes=30)]
    missing = [k for k in VITALS if k not in latest]
    mapped = {'heart_rate_mean': latest.get('heart_rate'), 'spo2_mean': latest.get('spo2'),
              'temperature_mean': latest.get('temperature'), 'respiratory_rate_mean': latest.get('respiratory_rate'),
              'systolic_bp_mean': latest.get('systolic_bp')}
    rules = assess(mapped, RuleConfig().model_dump())
    status = rules['level']
    if status in ['incomplete', 'low'] and (missing or stale):
        status = 'pending'
    result = dict(status=status, score=rules['score'], maximum=8, reasons=rules['flags'], latest=latest,
                  provenance=provenance, missing=missing, stale=stale, complete=not missing and not stale,
                  ai=None, evaluated_at=now().isoformat(), freshness_minutes=30)
    # Never replace absent features with invented measurements. The saved pipeline
    # imputes missing fields using training-only statistics and exposes that list.
    if not missing and not stale:
        features = {key: None for key in state['bundle']['features']}
        features.update(age=patient['age'], gender=patient['gender'], admission_type=patient['admission_type'])
        recent = [e for e in entries if now() - datetime.fromisoformat(e['observed_at']) <= timedelta(hours=24)]
        for vital, feature in [('heart_rate', 'heart_rate_mean'), ('spo2', 'spo2_mean'), ('temperature', 'temperature_mean'), ('respiratory_rate', 'respiratory_rate_mean'), ('systolic_bp', 'systolic_bp_mean')]:
            values = [e['values'][vital] for e in recent if vital in e['values']]
            if values:
                features[feature] = float(np.mean(values))
                if vital == 'heart_rate':
                    features['heart_rate_min'], features['heart_rate_max'] = min(values), max(values)
                    if len(values) > 1:
                        features['heart_rate_std'] = float(np.std(values))
                if vital == 'systolic_bp' and len(values) > 1:
                    features['systolic_bp_std'] = float(np.std(values))
        for field, model_field in [('glucose', 'glucose_mean'), ('lactate', 'lactate_mean'), ('urine_output', 'urine_output_total')]:
            features[model_field] = latest.get(field)
        for field in ALLOWED['Doctor'] - {'mortality_outcome'}:
            features[field] = latest.get(field)
        missing_features = [k for k, v in features.items() if v is None]
        frame = pd.DataFrame([{k: np.nan if v is None else v for k, v in features.items()}])
        probability = float(state['bundle']['model'].predict_proba(frame[state['bundle']['features']])[0, 1])
        result['ai'] = dict(probability=probability, provisional=True, imputed_fields=missing_features,
                            provided_fields=len(features)-len(missing_features), total_fields=len(features),
                            model_version=state['metadata']['version'],
                            note='Experimental mortality estimate from recorded inputs and training-data imputation. Not validated for prospective patient care.')
    return result


def create_clinical_router(state):
    router = APIRouter(prefix='/api/clinical', tags=['Central patient system'])

    def current(con, patient):
        return evaluate_patient(patient, observations(con, patient['id']), state)

    @router.post('/patients', status_code=201)
    def register(data: PatientInput):
        patient_id = 'ICU-' + uuid.uuid4().hex.upper()
        created = now().isoformat()
        with database() as con:
            con.execute('INSERT INTO clinical_patients VALUES (?, ?, ?)', (patient_id, data.model_dump_json(), created))
        return dict(id=patient_id, **data.model_dump(), created_at=created, assessment=dict(status='pending', score=0, ai=None))

    @router.get('/patients')
    def list_patients(q: str = '', status: str = 'all'):
        if status not in ['all', 'pending', 'low', 'moderate', 'high']:
            raise HTTPException(422, 'Invalid patient status')
        with database() as con:
            records = [require_patient(con, r['id']) for r in con.execute('SELECT id FROM clinical_patients ORDER BY created_at DESC')]
            rows = [dict(**p, assessment=current(con, p)) for p in records if q.lower() in f"{p['name']} {p['id']} {p['bed']}".lower()]
        rows = [p for p in rows if status == 'all' or p['assessment']['status'] == status]
        return dict(items=rows, total=len(rows))

    @router.get('/patients/{patient_id}')
    def detail(patient_id: str):
        with database() as con:
            patient = require_patient(con, patient_id)
            entries = observations(con, patient_id)
            history = [{**json.loads(r['result']), 'id': r['id'], 'evaluated_at': r['evaluated_at']} for r in con.execute('SELECT * FROM clinical_assessments WHERE patient_id=? ORDER BY evaluated_at', (patient_id,))]
        return dict(**patient, observations=entries, assessment=evaluate_patient(patient, entries, state), history=history)

    @router.put('/patients/{patient_id}')
    def edit(patient_id: str, data: PatientInput):
        with database() as con:
            require_patient(con, patient_id)
            con.execute('UPDATE clinical_patients SET details=? WHERE id=?', (data.model_dump_json(), patient_id))
        return detail(patient_id)

    @router.post('/patients/{patient_id}/observations', status_code=201)
    def enter(patient_id: str, data: ObservationInput):
        with database() as con:
            patient = require_patient(con, patient_id)
            previous = con.execute('SELECT id, values_json, department, observed_at, entered_by, notes FROM clinical_observations WHERE patient_id=? AND request_id=?', (patient_id, data.request_id)).fetchone()
            timestamp = data.observed_at.astimezone(timezone.utc).isoformat()
            values_json = json.dumps(data.values.model_dump(exclude_none=True), sort_keys=True)
            if previous:
                if (previous['values_json'], previous['department'], previous['observed_at'], previous['entered_by'], previous['notes']) != (values_json, data.department, timestamp, data.entered_by, data.notes):
                    raise HTTPException(409, 'This request ID already belongs to a different observation')
                stored = con.execute('SELECT result FROM clinical_assessments WHERE observation_id=?', (previous['id'],)).fetchone()
                return dict(observation_id=previous['id'], duplicate=True, assessment=json.loads(stored['result']))
            before = current(con, patient)
            observation_id, assessment_id = uuid.uuid4().hex, uuid.uuid4().hex
            received = now().isoformat()
            con.execute('INSERT INTO clinical_observations VALUES (?,?,?,?,?,?,?,?,?)', (observation_id, patient_id, data.department, data.entered_by, timestamp, received, values_json, data.notes, data.request_id))
            result = current(con, patient)
            con.execute('INSERT INTO clinical_assessments VALUES (?,?,?,?,?)', (assessment_id, patient_id, observation_id, received, json.dumps(result)))
            # Append a new event on escalation. Repeated stable warnings do not flood the doctor queue.
            rank = {'pending': -1, 'low': 0, 'moderate': 1, 'high': 2}
            if result['status'] in ['moderate', 'high'] and (rank[result['status']] > rank.get(before['status'], -1) or result['score'] > before['score']):
                message = '; '.join(flag['reason'] for flag in result['reasons'])
                con.execute('INSERT INTO clinical_alerts VALUES (?,?,?,?,?,?,?,?,?)', (uuid.uuid4().hex, patient_id, assessment_id, result['status'], message, received, None, None, None))
            if result['complete'] and rank[result['status']] < rank.get(before['status'], -1):
                con.execute('UPDATE clinical_alerts SET resolved_at=? WHERE patient_id=? AND resolved_at IS NULL', (received, patient_id))
        return dict(observation_id=observation_id, duplicate=False, assessment=result)

    @router.get('/alerts')
    def alerts(status: Literal['open', 'acknowledged', 'resolved', 'all'] = 'open'):
        with database() as con:
            rows = []
            for r in con.execute('SELECT a.*, p.details FROM clinical_alerts a JOIN clinical_patients p ON p.id=a.patient_id ORDER BY a.created_at DESC'):
                item = dict(r)
                details = json.loads(item.pop('details'))
                item.update(patient_name=details['name'], bed=details['bed'], doctor=details['doctor'])
                item['status'] = 'resolved' if item['resolved_at'] else 'acknowledged' if item['acknowledged_at'] else 'open'
                if status == 'all' or item['status'] == status:
                    rows.append(item)
        return dict(items=rows, total=len(rows))

    @router.post('/alerts/{alert_id}/acknowledge')
    def acknowledge(alert_id: str, data: AcknowledgeInput):
        with database() as con:
            if not con.execute('SELECT id FROM clinical_alerts WHERE id=?', (alert_id,)).fetchone():
                raise HTTPException(404, 'Alert not found')
            con.execute('UPDATE clinical_alerts SET acknowledged_at=?, acknowledged_by=? WHERE id=? AND acknowledged_at IS NULL', (now().isoformat(), data.acknowledged_by, alert_id))
        return dict(id=alert_id, status='acknowledged')

    @router.get('/dashboard')
    def dashboard():
        patients = list_patients()['items']
        counts = {s: sum(p['assessment']['status'] == s for p in patients) for s in ['pending', 'low', 'moderate', 'high']}
        open_alerts = alerts('open')
        with database() as con:
            department_counts = {d: con.execute('SELECT count(*) FROM clinical_observations WHERE department=?', (d,)).fetchone()[0] for d in DEPARTMENTS}
            recent = [dict(r) for r in con.execute('SELECT o.department, o.entered_by, o.received_at, o.patient_id, p.details FROM clinical_observations o JOIN clinical_patients p ON p.id=o.patient_id ORDER BY o.received_at DESC LIMIT 8')]
        for row in recent:
            row['patient_name'] = json.loads(row.pop('details'))['name']
        return dict(total=len(patients), counts=counts, patients=patients, open_alerts=open_alerts['total'], alerts=open_alerts['items'][:5],
                    departments=department_counts, recent=recent, observations=sum(department_counts.values()), mode='Manually registered patients',
                    updated_at=now().isoformat(), delivery='In-app doctor alert queue; external notifications are not configured')

    return router
