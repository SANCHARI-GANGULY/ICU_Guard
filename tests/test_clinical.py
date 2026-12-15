from datetime import datetime, timezone, timedelta
import uuid
import re
import pytest
import httpx
from fastapi.testclient import TestClient
from backend import clinical, service
from backend.supabase_store import SupabaseStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(clinical, 'CLINICAL_DB', tmp_path / 'clinical.sqlite3')
    monkeypatch.setenv('ICUGUARD_STORAGE', 'sqlite')
    with TestClient(service.app) as client:
        yield client


def register(client, name='Test Patient'):
    response = client.post('/api/clinical/patients', json=dict(name=name, age=65, gender='Female', bed='ICU-01', department='ICU', doctor='Test Doctor', admission_type='Urgent', diagnosis='Test fixture only'))
    assert response.status_code == 201, response.text
    return response.json()['id']


def payload(values, department='Nursing', observed_at=None, request_id=None, notes=''):
    return dict(department=department, entered_by='Test Staff', observed_at=observed_at or datetime.now(timezone.utc).isoformat(), values=values, request_id=request_id or str(uuid.uuid4()), notes=notes)


NORMAL = dict(heart_rate=80, spo2=98, temperature=36.8, respiratory_rate=16, systolic_bp=120)
HIGH = dict(heart_rate=130, spo2=88, temperature=39, respiratory_rate=30, systolic_bp=80)


def test_training_rows_are_not_operational_patients(client):
    assert client.get('/api/clinical/patients').json() == dict(items=[], total=0)
    assert client.get('/api/clinical/dashboard').json()['total'] == 0
    assert client.get('/api/health').json()['registered_patients'] == 0
    assert 'patients' not in service.STATE and 'by_id' not in service.STATE
    assert client.get('/api/patients').status_code == 404


def test_supabase_mode_requires_project_url_and_anon_key(monkeypatch):
    monkeypatch.setenv('ICUGUARD_STORAGE', 'supabase')
    monkeypatch.delenv('SUPABASE_URL', raising=False)
    monkeypatch.delenv('SUPABASE_ANON_KEY', raising=False)
    with pytest.raises(RuntimeError, match='SUPABASE_URL is required'):
        with clinical.clinical_store():
            pass
    monkeypatch.setenv('SUPABASE_URL', 'https://demo.supabase.co')
    with pytest.raises(RuntimeError, match='SUPABASE_ANON_KEY is required'):
        with clinical.clinical_store():
            pass


def test_supabase_rest_uses_anon_key_without_exposing_it_in_request_url():
    requests = []
    def respond(request):
        requests.append(request)
        if '/storage/' in request.url.path:
            return httpx.Response(200, json={'Key': 'clinical-attachments/ICU-1/demo'})
        return httpx.Response(200, json=[{'id': 'ICU-1'}])
    store = SupabaseStore(
        'https://demo.supabase.co', 'test-anon-key', 'clinical-attachments',
        transport=httpx.MockTransport(respond))
    try:
        assert store.select('clinical_patients', {'select': 'id'}) == [{'id': 'ICU-1'}]
        assert requests[0].headers['apikey'] == 'test-anon-key'
        assert requests[0].headers['authorization'] == 'Bearer test-anon-key'
        assert 'test-anon-key' not in str(requests[0].url)
        store.upload('ICU-1/demo.pdf', b'demo', 'application/pdf')
        assert requests[1].url.path == '/storage/v1/object/clinical-attachments/ICU-1/demo.pdf'
        assert requests[1].headers['apikey'] == 'test-anon-key'
    finally:
        store.close()


def test_patient_file_upload_download_and_delete(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/files'
    uploaded = client.post(endpoint, files={'file': ('summary.pdf', b'demo document', 'application/pdf')})
    assert uploaded.status_code == 201, uploaded.text
    metadata = uploaded.json()
    assert metadata['file_name'] == 'summary.pdf'
    assert metadata['file_size'] == len(b'demo document')
    assert client.get(endpoint).json()['items'][0]['id'] == metadata['id']
    downloaded = client.get(f'{endpoint}/{metadata["id"]}/download')
    assert downloaded.content == b'demo document'
    assert downloaded.headers['content-type'] == 'application/pdf'
    assert client.delete(f'{endpoint}/{metadata["id"]}').status_code == 200
    assert client.get(endpoint).json()['items'] == []


def test_patient_file_upload_rejects_disallowed_types(client):
    patient_id = register(client)
    response = client.post(
        f'/api/clinical/patients/{patient_id}/files',
        files={'file': ('notes.txt', b'not allowed', 'text/plain')})
    assert response.status_code == 415


def test_patient_file_upload_rejects_extension_type_mismatch(client):
    patient_id = register(client)
    response = client.post(
        f'/api/clinical/patients/{patient_id}/files',
        files={'file': ('notes.pdf', b'not png', 'image/png')})
    assert response.status_code == 415


def test_patient_file_upload_enforces_ten_megabyte_limit(client):
    patient_id = register(client)
    response = client.post(
        f'/api/clinical/patients/{patient_id}/files',
        files={'file': ('large.pdf', b'x' * (clinical.MAX_UPLOAD_BYTES + 1), 'application/pdf')})
    assert response.status_code == 413


def test_registration_starts_without_measurements(client):
    patient_id = register(client)
    record = client.get('/api/clinical/patients/'+patient_id).json()
    assert record['name'] == 'Test Patient'
    assert record['observations'] == record['history'] == []
    assert record['assessment']['status'] == 'pending'
    assert record['assessment']['latest'] == {}
    assert record['assessment']['ai'] is None
    assert len(record['assessment']['missing']) == 5
    assert client.get('/api/clinical/patients?q=Test%20Patient').json()['total'] == 1


def test_patient_ids_are_generated_unique_and_persisted(client):
    ids = [register(client) for _ in range(12)]
    assert len(set(ids)) == 12
    assert all(re.fullmatch(r'ICU-[0-9A-F]{32}', value) for value in ids)
    assert {p['id'] for p in client.get('/api/clinical/patients').json()['items']} == set(ids)
    with clinical.database() as con:
        assert con.execute('SELECT count(*) FROM clinical_patients').fetchone()[0] == 12


def test_all_requested_measurements_reach_the_saved_model_without_outcome_leakage(client, monkeypatch):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    model = service.STATE['bundle']['model']
    frames = []
    original = model.predict_proba
    def capture(frame):
        frames.append(frame.copy())
        return original(frame)
    monkeypatch.setattr(model, 'predict_proba', capture)
    client.post(endpoint, json=payload({**NORMAL, 'diastolic_bp': 75}))
    client.post(endpoint, json=payload({'lactate': 2.4}, 'Laboratory'))
    result = client.post(endpoint, json=payload({'apache_score': 18, 'sofa_score': 7}, 'Doctor')).json()['assessment']
    frame = frames[-1].iloc[0]
    for key, value in {'age':65, 'heart_rate_mean':80, 'systolic_bp_mean':120,
                       'spo2_mean':98, 'respiratory_rate_mean':16, 'temperature_mean':36.8,
                       'lactate_mean':2.4, 'apache_score':18, 'sofa_score':7}.items():
        assert frame[key] == pytest.approx(value)
    # Diastolic BP is retained as a measurement, but is absent from this dataset's schema.
    assert result['latest']['diastolic_bp'] == 75
    assert 'diastolic_bp' not in frame.index
    before = result['ai']['probability']
    for outcome in (0, 1):
        response = client.post(endpoint, json=payload({'mortality_outcome':outcome}, 'Doctor'))
        assert response.status_code == 201, response.text
        result = response.json()['assessment']
        assert result['latest']['mortality_outcome'] == outcome
        assert result['ai']['probability'] == pytest.approx(before)
        assert not {'mortality_label', 'mortality_outcome', 'length_of_stay_days', 'patient_id'} & set(frames[-1].columns)


@pytest.mark.parametrize('department,field,value', [
    ('Nursing','heart_rate',0), ('Nursing','systolic_bp',301),
    ('Nursing','diastolic_bp',201), ('Nursing','spo2',101),
    ('Nursing','respiratory_rate',-1), ('Nursing','temperature',46),
    ('Laboratory','lactate',-0.1), ('Doctor','apache_score',101),
    ('Doctor','sofa_score',31), ('Doctor','mortality_outcome',2),
    ('Nursing','mortality_outcome',1),
])
def test_requested_clinical_fields_reject_invalid_entries(client, department, field, value):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    assert client.post(endpoint, json=payload({field:value}, department)).status_code == 422
    assert client.get('/api/clinical/patients/'+patient_id).json()['observations'] == []


@pytest.mark.parametrize('age', [-1, 121])
def test_age_validation(client, age):
    response = client.post('/api/clinical/patients', json=dict(name='Test Patient', age=age, gender='Unknown', bed='01', doctor='Test Doctor'))
    assert response.status_code == 422


def test_departments_merge_into_one_patient_and_run_trained_model(client):
    patient_id = register(client)
    base = '/api/clinical/patients/'+patient_id
    first = client.post(base+'/observations', json=payload(NORMAL))
    assert first.status_code == 201, first.text
    assessment = first.json()['assessment']
    assert assessment['status'] == 'low' and assessment['score'] == 0
    assert 0 <= assessment['ai']['probability'] <= 1
    assert 'glucose_mean' in assessment['ai']['imputed_fields']
    assert assessment['latest'] == NORMAL
    assert client.post(base+'/observations', json=payload(dict(glucose=120, lactate=1.8, urine_output=1500), 'Laboratory')).status_code == 201
    assert client.post(base+'/observations', json=payload({}, 'ECG', notes='Staff-entered ECG note, no waveform diagnosis')).status_code == 201
    assert client.post(base+'/observations', json=payload(dict(apache_score=12, sofa_score=3, comorbidity_score=2, sepsis_flag=0, ventilation_required=0, vasopressor_used=0), 'Doctor')).status_code == 201
    record = client.get(base).json()
    assert len(record['observations']) == 4
    assert len(record['history']) == 4
    assert record['assessment']['provenance']['glucose']['department'] == 'Laboratory'
    assert 'glucose_mean' not in record['assessment']['ai']['imputed_fields']
    assert record['assessment']['latest']['sepsis_flag'] == 0
    dashboard = client.get('/api/clinical/dashboard').json()
    assert dashboard['departments'] == dict(Nursing=1, Laboratory=1, ECG=1, Doctor=1)


def test_escalation_alert_acknowledgement_and_recovery(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    assert client.post(endpoint, json=payload(NORMAL)).status_code == 201
    result = client.post(endpoint, json=payload(HIGH)).json()['assessment']
    assert result['score'] == 8 and result['status'] == 'high'
    alerts = client.get('/api/clinical/alerts').json()
    assert alerts['total'] == 1
    assert alerts['items'][0]['doctor'] == 'Test Doctor'
    alert_id = alerts['items'][0]['id']
    assert client.post(endpoint, json=payload(HIGH)).status_code == 201
    assert client.get('/api/clinical/alerts').json()['total'] == 1
    assert client.post(f'/api/clinical/alerts/{alert_id}/acknowledge', json=dict(acknowledged_by='Test Doctor')).status_code == 200
    assert client.get('/api/clinical/alerts').json()['total'] == 0
    assert client.get('/api/clinical/alerts?status=acknowledged').json()['total'] == 1
    client.post(endpoint, json=payload(NORMAL))
    assert client.get('/api/clinical/alerts?status=resolved').json()['total'] == 1
    client.post(endpoint, json=payload(HIGH))
    assert client.get('/api/clinical/alerts').json()['total'] == 1
    assert client.get('/api/clinical/alerts?status=all').json()['total'] == 2


def test_duplicate_request_is_idempotent_and_conflict_rejected(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    data = payload(HIGH)
    first = client.post(endpoint, json=data).json()
    second = client.post(endpoint, json=data).json()
    assert second['duplicate'] is True
    assert first['observation_id'] == second['observation_id']
    assert client.get('/api/clinical/patients/'+patient_id).json()['observations'].__len__() == 1
    assert client.post(endpoint, json={**data, 'notes': 'Conflicting retry'}).status_code == 409


def test_late_entries_do_not_replace_newer_measured_values(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    client.post(endpoint, json=payload(NORMAL))
    late = (datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()
    late_result = client.post(endpoint, json=payload(dict(heart_rate=140), 'ECG', observed_at=late)).json()['assessment']
    assert late_result['status'] == 'low'
    assert client.get('/api/clinical/alerts').json()['total'] == 0
    record = client.get('/api/clinical/patients/'+patient_id).json()
    assert record['assessment']['latest']['heart_rate'] == 80
    assert len(record['observations']) == 2
    assert record['assessment']['status'] == 'low'


def test_missing_and_stale_measurements_are_not_normal(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    result = client.post(endpoint, json=payload(dict(heart_rate=80))).json()['assessment']
    assert result['status'] == 'pending' and result['ai'] is None
    old = (datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
    result = client.post(endpoint, json=payload(NORMAL, observed_at=old)).json()['assessment']
    assert result['status'] == 'pending' and result['stale']
    assert result['ai'] is None


def test_clinical_validation_and_patient_isolation(client):
    patient_id = register(client)
    other_id = register(client, 'Another Test Patient')
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    assert client.post(endpoint, json=payload(dict(spo2=101))).status_code == 422
    assert client.post(endpoint, json=payload(dict(lactate=2), 'Nursing')).status_code == 422
    assert client.post(endpoint, json=payload(dict(heart_rate=80), observed_at='2026-01-01T10:00:00')).status_code == 422
    future = (datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    assert client.post(endpoint, json=payload(NORMAL, observed_at=future)).status_code == 422
    assert client.post(endpoint, json=payload({})).status_code == 422
    assert client.post(endpoint, json=payload(dict(systolic_bp=80, diastolic_bp=100))).status_code == 422
    client.post(endpoint, json=payload(HIGH))
    assert client.get('/api/clinical/patients/'+other_id).json()['assessment']['status'] == 'pending'
    assert client.get('/api/clinical/patients/PAT000001').status_code == 404
    assert client.get('/api/clinical/patients?status=invalid').status_code == 422


def test_future_measurement_error_is_private_and_can_be_corrected(client):
    patient_id = register(client)
    endpoint = f'/api/clinical/patients/{patient_id}/observations'
    data = payload({'heart_rate':55}, 'ECG', observed_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(), notes='Private clinical note')
    response = client.post(endpoint, json=data)
    assert response.status_code == 422
    detail = response.json()['detail']
    assert 'Measurement time cannot be in the future' in detail[0]['msg']
    assert set(detail[0]) == {'loc','msg','type'}
    assert 'Private clinical note' not in response.text
    assert 'Test Staff' not in response.text
    assert client.get('/api/clinical/patients/'+patient_id).json()['observations'] == []
    # Correcting only the time keeps all measurements and notes intact.
    data['observed_at'] = datetime.now(timezone.utc).isoformat()
    assert client.post(endpoint, json=data).status_code == 201
    saved = client.get('/api/clinical/patients/'+patient_id).json()['observations'][0]
    assert saved['values'] == {'heart_rate':55}
    assert saved['notes'] == 'Private clinical note'


def test_measurement_time_accepts_india_timezone_offset(client):
    patient_id = register(client)
    offset_time = datetime.now(timezone(timedelta(hours=5,minutes=30))).replace(microsecond=0)
    response = client.post(f'/api/clinical/patients/{patient_id}/observations',json=payload(NORMAL,observed_at=offset_time.isoformat()))
    assert response.status_code == 201
    record=client.get('/api/clinical/patients/'+patient_id).json()
    saved_time=datetime.fromisoformat(record['observations'][0]['observed_at'])
    assert saved_time == offset_time
