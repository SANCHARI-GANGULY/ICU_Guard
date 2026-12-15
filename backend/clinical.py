"""Operational patient records, kept separate from all training examples."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from typing import Literal
from urllib.parse import quote
import os
import json
import sqlite3
import uuid
import numpy as np
import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .risk_rules import RuleConfig, assess
from .supabase_store import SupabaseStore

CLINICAL_DB = Path(__file__).resolve().parent / 'clinical.sqlite3'
SUPABASE_SCHEMA = Path(__file__).with_name('supabase_schema.sql').read_text(encoding='utf-8')
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_UPLOADS = {'application/pdf', 'image/jpeg', 'image/png'}
UPLOAD_EXTENSIONS = {
    'application/pdf': {'.pdf'},
    'image/jpeg': {'.jpg', '.jpeg'},
    'image/png': {'.png'},
}
SQLITE_SCHEMA = '''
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
CREATE TABLE IF NOT EXISTS clinical_patient_files (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES clinical_patients(id),
  storage_path TEXT NOT NULL, file_name TEXT NOT NULL, content_type TEXT NOT NULL,
  file_size INTEGER NOT NULL, uploaded_at TEXT NOT NULL, content BLOB NOT NULL);
'''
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
        con.executescript(SQLITE_SCHEMA)
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def initialize_database():
    mode = os.getenv('ICUGUARD_STORAGE')
    if mode in (None, 'sqlite'):
        with database():
            pass
        return
    if mode != 'supabase':
        raise RuntimeError('ICUGUARD_STORAGE must be either "sqlite" or "supabase"')
    with clinical_store() as store:
        store.cloud.select('clinical_patients', {'select': 'id', 'limit': '1'})


class SQLiteClinicalStore:
    def __init__(self, connection):
        self.connection = connection

    def patient(self, patient_id):
        row = self.connection.execute(
            'SELECT * FROM clinical_patients WHERE id=?', (patient_id,)).fetchone()
        return dict(row) if row else None

    def patients(self):
        return [dict(row) for row in self.connection.execute(
            'SELECT * FROM clinical_patients ORDER BY created_at DESC')]

    def observations(self, patient_id):
        return [dict(row) for row in self.connection.execute(
            'SELECT * FROM clinical_observations WHERE patient_id=? ORDER BY observed_at ASC, received_at ASC, id ASC',
            (patient_id,))]

    def assessment_history(self, patient_id):
        return [dict(row) for row in self.connection.execute(
            'SELECT * FROM clinical_assessments WHERE patient_id=? ORDER BY evaluated_at',
            (patient_id,))]

    def register_patient(self, patient_id, details, created):
        self.connection.execute('INSERT INTO clinical_patients VALUES (?, ?, ?)',
                                 (patient_id, details, created))

    def update_patient(self, patient_id, details):
        self.connection.execute('UPDATE clinical_patients SET details=? WHERE id=?',
                                (details, patient_id))

    def find_observation(self, patient_id, request_id):
        row = self.connection.execute(
            'SELECT id, values_json, department, observed_at, entered_by, notes FROM clinical_observations WHERE patient_id=? AND request_id=?',
            (patient_id, request_id)).fetchone()
        return dict(row) if row else None

    def assessment_for_observation(self, observation_id):
        row = self.connection.execute(
            'SELECT result FROM clinical_assessments WHERE observation_id=?',
            (observation_id,)).fetchone()
        return row['result'] if row else None

    def save_observation(self, observation, assessment, alert, resolve_alerts):
        self.connection.execute(
            'INSERT INTO clinical_observations VALUES (?,?,?,?,?,?,?,?,?)',
            (observation['id'], observation['patient_id'], observation['department'],
             observation['entered_by'], observation['observed_at'], observation['received_at'],
             observation['values_json'], observation['notes'], observation['request_id']))
        self.connection.execute(
            'INSERT INTO clinical_assessments VALUES (?,?,?,?,?)',
            (assessment['id'], assessment['patient_id'], assessment['observation_id'],
             assessment['evaluated_at'], assessment['result']))
        if alert:
            self.connection.execute(
                'INSERT INTO clinical_alerts VALUES (?,?,?,?,?,?,?,?,?)',
                (alert['id'], alert['patient_id'], alert['assessment_id'], alert['severity'],
                 alert['message'], alert['created_at'], None, None, None))
        if resolve_alerts:
            self.connection.execute(
                'UPDATE clinical_alerts SET resolved_at=? WHERE patient_id=? AND resolved_at IS NULL',
                (assessment['evaluated_at'], observation['patient_id']))

    def alerts(self):
        return [dict(row) for row in self.connection.execute(
            'SELECT a.*, p.details FROM clinical_alerts a JOIN clinical_patients p ON p.id=a.patient_id ORDER BY a.created_at DESC')]

    def acknowledge_alert(self, alert_id, acknowledged_by, acknowledged_at):
        row = self.connection.execute(
            'SELECT id FROM clinical_alerts WHERE id=?', (alert_id,)).fetchone()
        if not row:
            return False
        self.connection.execute(
            'UPDATE clinical_alerts SET acknowledged_at=?, acknowledged_by=? WHERE id=? AND acknowledged_at IS NULL',
            (acknowledged_at, acknowledged_by, alert_id))
        return True

    def department_counts(self):
        return {department: self.connection.execute(
            'SELECT count(*) FROM clinical_observations WHERE department=?',
            (department,)).fetchone()[0] for department in DEPARTMENTS}

    def recent_observations(self):
        return [dict(row) for row in self.connection.execute(
            'SELECT o.department, o.entered_by, o.received_at, o.patient_id, p.details FROM clinical_observations o JOIN clinical_patients p ON p.id=o.patient_id ORDER BY o.received_at DESC LIMIT 8')]

    def files(self, patient_id):
        return [dict(row) for row in self.connection.execute(
            'SELECT id, patient_id, storage_path, file_name, content_type, file_size, uploaded_at FROM clinical_patient_files WHERE patient_id=? ORDER BY uploaded_at DESC',
            (patient_id,))]

    def file(self, patient_id, file_id):
        row = self.connection.execute(
            'SELECT * FROM clinical_patient_files WHERE patient_id=? AND id=?',
            (patient_id, file_id)).fetchone()
        return dict(row) if row else None

    def insert_file(self, metadata, content):
        self.connection.execute(
            'INSERT INTO clinical_patient_files VALUES (?,?,?,?,?,?,?,?)',
            (metadata['id'], metadata['patient_id'], metadata['storage_path'],
             metadata['file_name'], metadata['content_type'], metadata['file_size'],
             metadata['uploaded_at'], content))

    def delete_file(self, patient_id, file_id):
        self.connection.execute(
            'DELETE FROM clinical_patient_files WHERE patient_id=? AND id=?',
            (patient_id, file_id))


class SupabaseClinicalStore:
    def __init__(self, cloud):
        self.cloud = cloud

    def patient(self, patient_id):
        rows = self.cloud.select('clinical_patients', {
            'select': '*', 'id': f'eq.{patient_id}', 'limit': '1'})
        return rows[0] if rows else None

    def patients(self):
        return self.cloud.select('clinical_patients', {
            'select': '*', 'order': 'created_at.desc'})

    def observations(self, patient_id):
        return self.cloud.select('clinical_observations', {
            'select': '*', 'patient_id': f'eq.{patient_id}',
            'order': 'observed_at.asc,received_at.asc,id.asc'})

    def assessment_history(self, patient_id):
        return self.cloud.select('clinical_assessments', {
            'select': '*', 'patient_id': f'eq.{patient_id}', 'order': 'evaluated_at.asc'})

    def register_patient(self, patient_id, details, created):
        self.cloud.insert('clinical_patients', {
            'id': patient_id, 'details': details, 'created_at': created})

    def update_patient(self, patient_id, details):
        return self.cloud.update('clinical_patients', {'id': f'eq.{patient_id}'},
                                 {'details': details})

    def find_observation(self, patient_id, request_id):
        rows = self.cloud.select('clinical_observations', {
            'select': 'id,values_json,department,observed_at,entered_by,notes',
            'patient_id': f'eq.{patient_id}', 'request_id': f'eq.{request_id}',
            'limit': '1'})
        return rows[0] if rows else None

    def assessment_for_observation(self, observation_id):
        rows = self.cloud.select('clinical_assessments', {
            'select': 'result', 'observation_id': f'eq.{observation_id}', 'limit': '1'})
        return rows[0]['result'] if rows else None

    def save_observation(self, observation, assessment, alert, resolve_alerts):
        result = self.cloud.rpc('save_clinical_observation', {
            'p_observation': observation,
            'p_assessment': assessment,
            'p_alert': alert,
            'p_resolve_alerts': resolve_alerts,
        })
        if result.get('conflict'):
            raise HTTPException(409, 'This request ID already belongs to a different observation')
        return result

    def alerts(self):
        alerts = self.cloud.select('clinical_alerts', {
            'select': '*', 'order': 'created_at.desc'})
        patients = self.patients()
        details_by_id = {patient['id']: patient['details'] for patient in patients}
        for alert in alerts:
            alert['details'] = details_by_id.get(alert['patient_id'], '{}')
        return alerts

    def acknowledge_alert(self, alert_id, acknowledged_by, acknowledged_at):
        rows = self.cloud.select('clinical_alerts', {
            'select': 'id', 'id': f'eq.{alert_id}', 'limit': '1'})
        if not rows:
            return False
        self.cloud.update('clinical_alerts', {
            'id': f'eq.{alert_id}'}, {
            'acknowledged_at': acknowledged_at, 'acknowledged_by': acknowledged_by})
        return True

    def department_counts(self):
        entries = self.cloud.select('clinical_observations', {
            'select': 'department'})
        return {department: sum(row['department'] == department for row in entries)
                for department in DEPARTMENTS}

    def recent_observations(self):
        entries = self.cloud.select('clinical_observations', {
            'select': 'department,entered_by,received_at,patient_id',
            'order': 'received_at.desc', 'limit': '8'})
        patients = self.patients()
        details_by_id = {patient['id']: patient['details'] for patient in patients}
        for entry in entries:
            entry['details'] = details_by_id.get(entry['patient_id'], '{}')
        return entries

    def files(self, patient_id):
        return self.cloud.select('clinical_patient_files', {
            'select': 'id,patient_id,storage_path,file_name,content_type,file_size,uploaded_at',
            'patient_id': f'eq.{patient_id}', 'order': 'uploaded_at.desc'})

    def file(self, patient_id, file_id):
        rows = self.cloud.select('clinical_patient_files', {
            'select': '*', 'patient_id': f'eq.{patient_id}',
            'id': f'eq.{file_id}', 'limit': '1'})
        return rows[0] if rows else None

    def insert_file(self, metadata):
        self.cloud.insert('clinical_patient_files', metadata)

    def delete_file(self, patient_id, file_id):
        self.cloud.delete('clinical_patient_files', {
            'patient_id': f'eq.{patient_id}', 'id': f'eq.{file_id}'})


def storage_mode():
    mode = os.getenv('ICUGUARD_STORAGE', 'sqlite')
    if mode not in ('sqlite', 'supabase'):
        raise RuntimeError('ICUGUARD_STORAGE must be either "sqlite" or "supabase"')
    return mode


@contextmanager
def clinical_store():
    if storage_mode() == 'sqlite':
        with database() as connection:
            yield SQLiteClinicalStore(connection)
        return
    url = os.getenv('SUPABASE_URL', '')
    anon_key = os.getenv('SUPABASE_ANON_KEY', '')
    bucket = os.getenv('SUPABASE_STORAGE_BUCKET', 'clinical-attachments')
    if not url:
        raise RuntimeError('SUPABASE_URL is required when ICUGUARD_STORAGE=supabase')
    if not anon_key:
        raise RuntimeError('SUPABASE_ANON_KEY is required when ICUGUARD_STORAGE=supabase')
    cloud = SupabaseStore(url, anon_key, bucket)
    try:
        yield SupabaseClinicalStore(cloud)
    finally:
        cloud.close()


def initialize_database():
    if storage_mode() == 'sqlite':
        with database():
            pass
        return
    with clinical_store() as store:
        store.cloud.select('clinical_patients', {'select': 'id', 'limit': '1'})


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


def require_patient(store, patient_id):
    row = store.patient(patient_id)
    if not row:
        raise HTTPException(404, 'Registered patient not found')
    return dict(id=row['id'], **json.loads(row['details']), created_at=row['created_at'])


def observations(store, patient_id):
    return [dict(id=row['id'], department=row['department'], entered_by=row['entered_by'],
                 observed_at=row['observed_at'], received_at=row['received_at'],
                 values=json.loads(row['values_json']), notes=row['notes'])
            for row in store.observations(patient_id)]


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

    def current(store, patient):
        return evaluate_patient(patient, observations(store, patient['id']), state)

    @router.post('/patients', status_code=201)
    def register(data: PatientInput):
        patient_id = 'ICU-' + uuid.uuid4().hex.upper()
        created = now().isoformat()
        with clinical_store() as store:
            store.register_patient(patient_id, data.model_dump_json(), created)
        return dict(id=patient_id, **data.model_dump(), created_at=created, assessment=dict(status='pending', score=0, ai=None))

    @router.get('/patients')
    def list_patients(q: str = '', status: str = 'all'):
        if status not in ['all', 'pending', 'low', 'moderate', 'high']:
            raise HTTPException(422, 'Invalid patient status')
        with clinical_store() as store:
            records = [require_patient(store, row['id']) for row in store.patients()]
            rows = [dict(**patient, assessment=current(store, patient))
                    for patient in records
                    if q.lower() in f"{patient['name']} {patient['id']} {patient['bed']}".lower()]
        rows = [p for p in rows if status == 'all' or p['assessment']['status'] == status]
        return dict(items=rows, total=len(rows))

    @router.get('/patients/{patient_id}')
    def detail(patient_id: str):
        with clinical_store() as store:
            patient = require_patient(store, patient_id)
            entries = observations(store, patient_id)
            history = [{**json.loads(row['result']), 'id': row['id'], 'evaluated_at': row['evaluated_at']}
                       for row in store.assessment_history(patient_id)]
            assessment = evaluate_patient(patient, entries, state)
        return dict(**patient, observations=entries, assessment=assessment, history=history)

    @router.put('/patients/{patient_id}')
    def edit(patient_id: str, data: PatientInput):
        with clinical_store() as store:
            require_patient(store, patient_id)
            store.update_patient(patient_id, data.model_dump_json())
        return detail(patient_id)

    @router.post('/patients/{patient_id}/observations', status_code=201)
    def enter(patient_id: str, data: ObservationInput):
        with clinical_store() as store:
            patient = require_patient(store, patient_id)
            previous = store.find_observation(patient_id, data.request_id)
            timestamp = data.observed_at.astimezone(timezone.utc).isoformat()
            values = data.values.model_dump(exclude_none=True)
            values_json = json.dumps(values, sort_keys=True)
            if previous:
                if (previous['values_json'], previous['department'], previous['observed_at'], previous['entered_by'], previous['notes']) != (values_json, data.department, timestamp, data.entered_by, data.notes):
                    raise HTTPException(409, 'This request ID already belongs to a different observation')
                stored = store.assessment_for_observation(previous['id'])
                return dict(observation_id=previous['id'], duplicate=True, assessment=json.loads(stored))
            entries = observations(store, patient_id)
            before = evaluate_patient(patient, entries, state)
            observation_id, assessment_id = uuid.uuid4().hex, uuid.uuid4().hex
            received = now().isoformat()
            observation = dict(id=observation_id, patient_id=patient_id, department=data.department,
                               entered_by=data.entered_by, observed_at=timestamp, received_at=received,
                               values_json=values_json, notes=data.notes, request_id=data.request_id)
            entries.append(dict(id=observation_id, department=data.department, entered_by=data.entered_by,
                                observed_at=timestamp, received_at=received, values=values, notes=data.notes))
            entries.sort(key=lambda entry: (entry['observed_at'], entry['received_at'], entry['id']))
            result = evaluate_patient(patient, entries, state)
            # Append a new event on escalation. Repeated stable warnings do not flood the doctor queue.
            rank = {'pending': -1, 'low': 0, 'moderate': 1, 'high': 2}
            alert = None
            if result['status'] in ['moderate', 'high'] and (rank[result['status']] > rank.get(before['status'], -1) or result['score'] > before['score']):
                message = '; '.join(flag['reason'] for flag in result['reasons'])
                alert = dict(id=uuid.uuid4().hex, patient_id=patient_id, assessment_id=assessment_id,
                             severity=result['status'], message=message, created_at=received)
            resolve_alerts = result['complete'] and rank[result['status']] < rank.get(before['status'], -1)
            assessment = dict(id=assessment_id, patient_id=patient_id, observation_id=observation_id,
                              evaluated_at=received, result=json.dumps(result))
            saved = store.save_observation(observation, assessment, alert, resolve_alerts)
            if saved and saved.get('duplicate'):
                return dict(observation_id=saved['observation_id'], duplicate=True,
                            assessment=saved['assessment'])
        return dict(observation_id=observation_id, duplicate=False, assessment=result)

    @router.get('/alerts')
    def alerts(status: Literal['open', 'acknowledged', 'resolved', 'all'] = 'open'):
        with clinical_store() as store:
            rows = []
            for row in store.alerts():
                item = dict(row)
                details = json.loads(item.pop('details'))
                item.update(patient_name=details['name'], bed=details['bed'], doctor=details['doctor'])
                item['status'] = 'resolved' if item['resolved_at'] else 'acknowledged' if item['acknowledged_at'] else 'open'
                if status == 'all' or item['status'] == status:
                    rows.append(item)
        return dict(items=rows, total=len(rows))

    @router.post('/alerts/{alert_id}/acknowledge')
    def acknowledge(alert_id: str, data: AcknowledgeInput):
        with clinical_store() as store:
            if not store.acknowledge_alert(alert_id, data.acknowledged_by, now().isoformat()):
                raise HTTPException(404, 'Alert not found')
        return dict(id=alert_id, status='acknowledged')

    @router.get('/dashboard')
    def dashboard():
        patients = list_patients()['items']
        counts = {s: sum(p['assessment']['status'] == s for p in patients) for s in ['pending', 'low', 'moderate', 'high']}
        open_alerts = alerts('open')
        with clinical_store() as store:
            department_counts = store.department_counts()
            recent = store.recent_observations()
        for row in recent:
            row['patient_name'] = json.loads(row.pop('details'))['name']
        return dict(total=len(patients), counts=counts, patients=patients, open_alerts=open_alerts['total'], alerts=open_alerts['items'][:5],
                    departments=department_counts, recent=recent, observations=sum(department_counts.values()), mode='Manually registered patients',
                    updated_at=now().isoformat(), delivery='In-app doctor alert queue; external notifications are not configured')

    @router.get('/patients/{patient_id}/files')
    def list_files(patient_id: str):
        with clinical_store() as store:
            require_patient(store, patient_id)
            return dict(items=store.files(patient_id))

    @router.post('/patients/{patient_id}/files', status_code=201)
    def upload_file(patient_id: str, file: UploadFile = File(...)):
        content_type = file.content_type
        if content_type is None or content_type not in ALLOWED_UPLOADS:
            raise HTTPException(415, 'Only PDF, JPEG, and PNG files are allowed')
        file_name = (file.filename or 'upload').replace('\\', '/').rsplit('/', 1)[-1]
        if not file_name or len(file_name) > 255:
            raise HTTPException(422, 'Invalid file name')
        if Path(file_name).suffix.lower() not in UPLOAD_EXTENSIONS[content_type]:
            raise HTTPException(415, 'File extension does not match its content type')
        content = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, 'Files must be 10 MB or smaller')
        file_id = uuid.uuid4().hex
        storage_path = f'{patient_id}/{file_id}'
        metadata = dict(id=file_id, patient_id=patient_id, storage_path=storage_path,
                        file_name=file_name, content_type=content_type,
                        file_size=len(content), uploaded_at=now().isoformat())
        with clinical_store() as store:
            require_patient(store, patient_id)
            if isinstance(store, SupabaseClinicalStore):
                store.cloud.upload(storage_path, content, content_type)
                try:
                    store.insert_file(metadata)
                except Exception:
                    store.cloud.delete_object(storage_path)
                    raise
            else:
                store.insert_file(metadata, content)
        return metadata

    @router.get('/patients/{patient_id}/files/{file_id}/download')
    def download_file(patient_id: str, file_id: str):
        with clinical_store() as store:
            require_patient(store, patient_id)
            metadata = store.file(patient_id, file_id)
            if not metadata:
                raise HTTPException(404, 'File not found')
            content = (metadata['content'] if isinstance(store, SQLiteClinicalStore)
                       else store.cloud.download(metadata['storage_path']))
        return Response(content, media_type=metadata['content_type'],
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(metadata['file_name'])}"})

    @router.delete('/patients/{patient_id}/files/{file_id}')
    def delete_file(patient_id: str, file_id: str):
        with clinical_store() as store:
            require_patient(store, patient_id)
            metadata = store.file(patient_id, file_id)
            if not metadata:
                raise HTTPException(404, 'File not found')
            if isinstance(store, SupabaseClinicalStore):
                store.cloud.delete_object(metadata['storage_path'])
            store.delete_file(patient_id, file_id)
        return dict(id=file_id, deleted=True)

    return router
