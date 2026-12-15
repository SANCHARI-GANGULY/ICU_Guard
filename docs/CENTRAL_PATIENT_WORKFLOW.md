# Central patient workflow

ICUGuard now runs a patient-care workflow, rather than displaying its training dataset as a patient registry.

## What staff do

1. Open Patients and add a patient: name, age, gender, bed, department, responsible doctor, admission type, and optional diagnosis notes. The server automatically assigns a unique `ICU-` ID using a full UUID; staff do not enter an ID.
2. Record measured observations through Clinical entry or Add reading on the patient record.
3. Select the contributing department and provide the staff member's name and actual measurement time.
4. Review the patient's current status, saved department history, and actual measurement charts.
5. Review risk escalations in Doctor alerts. An acknowledgement records the reviewing staff member and time.

The operational registry starts empty. No training patients or artificial live readings are imported into it. Only staff-entered patient records and observations appear in the dashboard.

## Department contributions

| Entry workflow | Recorded information |
| --- | --- |
| Nursing | Heart rate, oxygen saturation, temperature, respiratory rate, systolic and diastolic BP |
| Laboratory | Blood glucose, blood lactate, total urine output over the last 24 hours |
| ECG | ECG-measured heart rate and staff-entered report notes |
| Clinical review | Comorbidity, APACHE, SOFA, ventilation, vasopressors, sepsis flag, and known follow-up mortality outcome |

All entries retain their source department, entered-by name, measurement time, receipt time, notes, and patient ID. The latest measurement time is used per field, so a late-arriving older entry does not overwrite newer readings. Repeated request IDs are idempotent; a different payload with a reused ID is rejected.

ECG entry stores staff-reported findings. The application does not interpret raw ECG waveforms or derive a diagnosis from notes.

Mortality outcome is recorded only when known: survived (0) or died (1). It is stored for follow-up and never enters model predictors, changes the probability, or automatically retrains the model.

## Status and alerts

The latest entered vital signs are scored using the existing illustrative warning rules: heart rate 1 point; SpO₂ 2; respiratory rate 1; systolic BP 2; temperature 2. The default category boundaries are low 0–2, medium 3–5, and high 6–8. These are demonstration rules, not a validated medical protocol. A low warning score is not a declaration that a patient is clinically healthy.

Missing readings remain missing. The application flags core vital readings older than its 30-minute freshness setting. Missing or stale data cannot produce an unqualified low status; the record shows Awaiting data unless the available observations already support a medium/high warning.

Entering an observation saves a new assessment. A new medium/high escalation or a higher warning score creates an in-app doctor alert associated with the patient's responsible doctor. Repeated stable warnings do not create duplicate alerts. A lower complete assessment resolves outstanding events; missing data alone does not resolve an existing alert. Future escalations create new events, irrespective of previous acknowledgements.

The central dashboard, open patient record, and doctor queue refresh every five seconds. This is polling of saved manual entries; it is not an invented bedside sensor feed. Email, SMS, hospital-device interfaces, and push delivery are not configured.

## Role of the trained AI

The provided dataset is used offline to train and evaluate the saved model. The server loads only `model.joblib` and its metadata, never the dataset's 15,000 patient rows. New clinical records are stored independently in `backend/clinical.sqlite3` and are never automatically added to model training.

Once all five core vital signs are current, the saved calibrated model produces an experimental mortality estimate. Real observations from the preceding 24 hours supply the vital-summary features; actual entered lab values, clinical scores, demographics, and treatments supply other available inputs. A single heart-rate reading does not invent a standard deviation. Missing model inputs are imputed by the already-fitted training pipeline, and the UI shows how many fields were recorded versus imputed. Imputation does not write invented values into the patient record.

The estimate is always marked experimental and provisional because the original dataset contains ICU summaries with unspecified timing and outcome horizon, and has not validated prospective real-patient use. It is displayed separately from the configured vital warning score. Raw current readings are not described as calibrated real-time mortality predictions.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Model readiness and count of actual registered patients |
| `GET /api/clinical/dashboard` | Central status counts, observations, department activity, and doctor alerts |
| `POST /api/clinical/patients` | Register a patient |
| `GET /api/clinical/patients` | Search and filter registered patient records |
| `GET /api/clinical/patients/{id}` | Central patient record, current assessment, entered observations, and assessment history |
| `PUT /api/clinical/patients/{id}` | Update registration details |
| `POST /api/clinical/patients/{id}/observations` | Save a department observation, reassess, and evaluate escalation |
| `GET /api/clinical/alerts` | Open, acknowledged, resolved, or all doctor alert events |
| `POST /api/clinical/alerts/{id}/acknowledge` | Record staff acknowledgement of one alert event |

The old dataset browsing, evidence, and research analytics routes are no longer exposed by the running application. Model research remains in offline code and report files.

## Running and validation

Run `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000` and `npm run dev`. The existing start script also remains supported. Use `/docs` on port 8000 for the operational API schema.

Eleven tests cover training isolation and preprocessing, clean registration, department merging, actual saved-model inference, escalating and resolving alerts, acknowledgement, repeat escalation, duplicate protection, late data, stale/missing data, and validation. Test patients are confined to temporary test databases, leaving the application's registry empty for the user's own patients.

This remains a local academic prototype. Department and staff names are entered attribution, not verified accounts or enforced access roles. Production multi-department deployment needs authentication, access controls, a supported hospital interface, and clinical validation. Those connections are not claimed by this implementation.
