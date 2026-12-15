# ICUGuard

Register patients, record Nursing, Laboratory, ECG, and Doctor observations, and review updated patient status and in-app doctor alerts. The supplied ICU dataset trains the AI model; its rows are never used as operational patients. No simulator or seeded patient records run in the application.

## Run on another device

Requires Python 3.12 and Node.js 20.19+.

```powershell
git clone https://github.com/SANCHARI-GANGULY/ICU_Guard.git
cd ICU_Guard
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
npm ci
```

To persist synthetic/demo patient records in Supabase, copy `backend/.env.example` to `backend/.env`, then set `SUPABASE_URL` and `SUPABASE_ANON_KEY` from the Supabase project's API settings. Fill both values before starting with `ICUGUARD_STORAGE=supabase`; the backend reports an error rather than falling back when this mode is selected but the values are blank. Use `ICUGUARD_STORAGE=sqlite` for local storage instead. The backend uses Supabase REST and Storage APIs; no direct database URL is used, and credentials are not read by the frontend. Run `backend/supabase_schema.sql` once in Supabase's SQL Editor to create the tables, public demo policies, RPC, and private attachment bucket. Patient attachments accept PDF/JPEG/PNG files up to 10 MB. This configuration intentionally permits anonymous read/write access and is unsafe for real or identifiable patient records. The `.env` file is ignored by Git.

## Deploy to Vercel

Import the repository with its root directory set to `.`. `vercel.json` configures the Vite build, `dist` output, and Python API function routes. Add `ICUGUARD_STORAGE=supabase`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_STORAGE_BUCKET=clinical-attachments` to the Vercel project's Production environment variables, then redeploy. Do not add a `VITE_` prefix to backend credentials. The anonymous SQL policies remain demo-only.

Run these in separate terminals:

```powershell
./.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
npm run dev
```

Open [ICUGuard](http://127.0.0.1:5173). API documentation: [FastAPI docs](http://127.0.0.1:8000/docs). Windows users can also use `./scripts/start.ps1` after installing dependencies. On macOS/Linux, use `.venv/bin/python` instead of `./.venv/Scripts/python.exe`.

The repository includes the trained model and metadata, so retraining is optional. Patient data starts empty on each new installation. With Supabase configured, operational patient records persist in its PostgreSQL database; otherwise they persist in the local `backend/clinical.sqlite3` database, which is excluded from Git. Copying source code does not transfer patient records.

## Patient workflow

1. Choose **Patients â†’ Add patient**. Enter name, age, gender, bed, department, responsible doctor, and admission details. The server automatically generates a unique `ICU-` patient ID; staff never type or select the ID themselves.
2. Add measured observations under Nursing (heart rate, systolic/diastolic pressure, SpO2, respiratory rate, temperature), Laboratory (lactate, glucose, urine output), ECG (measured heart rate and report notes), or Clinical review (APACHE, SOFA, comorbidity, treatment/sepsis indicators).
3. The central record merges department entries by measurement time. Older entries remain in history without replacing newer measurements. Missing values remain missing. The AI estimate appears once all five core vital signs are current.
4. The doctor queue receives in-app alerts when the configured vital-sign warning status escalates. Alerts can be acknowledged with staff attribution. The dashboard refreshes every five seconds.
5. A doctor may record a known follow-up **mortality outcome**: survived (0) or died (1). This is an observed result, never a model input or a prediction, and does not modify the model automatically.

This is a functioning local software prototype. Its mortality model is retrospective and experimental; it is not a clinically validated deterioration predictor. Rule-based warning status and AI mortality probability are displayed separately. Authentication, medical-device/hospital interfaces, and external SMS/email delivery are not implemented. This build is intended for local evaluation, not deployment with identifiable patient data on an exposed server.

## Dataset and model

Only the user-supplied 15,000-row ICU dataset is used in training. The pipeline compares calibrated logistic regression, random forest, and histogram gradient boosting, selecting by validation PR-AUC. The saved winner is calibrated logistic regression (held-out ROC-AUC approximately 0.632). No XGBoost results are claimed for this implementation.

The 22 predictors include age, categorical admission details, vital-sign summary statistics, lactate, glucose, urine output, APACHE, SOFA, comorbidity, and treatment indicators. `patient_id`, `mortality_label`, and `length_of_stay_days` are excluded to avoid target/identity leakage. Diastolic pressure is stored for review but is not a feature in the supplied dataset. Single readings are aggregated into the available summary features; unavailable inputs use the saved training-fitted imputation pipeline, without creating fake measurements in the patient record. The dataset does not establish a prediction horizon or validate prospective trends.

To retrain, obtain your original dataset separately and save its CSV bytes as `data/icu_raw.csv` (the supplied `.csv.xls` is CSV text). Then run:

```powershell
./.venv/Scripts/python.exe -m ml.train
```

Restart the backend after retraining. The original dataset, cleaned patient rows, split patient IDs, and operational database are not redistributed. Training produces offline audit reports in `reports/` and ignored research artifacts.

## Tests and build

```powershell
./.venv/Scripts/python.exe -m pytest -q
npm run verify:source
npm test
npm run build
```

Tests cover automatic unique IDs, persistence, empty registration, department merging, measurement validation, age, heart rate, blood pressure, SpO2, respiratory rate, temperature, lactate, APACHE, SOFA, saved-model input mapping, mortality-outcome leakage prevention, stale/missing values, request retries, patient isolation, and alert escalation/acknowledgment/recovery. Test patients exist only in temporary databases. Two optional offline audits require the original dataset and generated splits; they skip when those private files are absent.

`npm run build` creates `dist/`. Use `npm run preview` with the backend running to check the build locally. GitHub hosts source code; GitHub Pages cannot run the Python backend or SQLite application.

## Structure and attribution

- `src/`: React/TypeScript homepage, patient forms, central dashboard, and alert queue.
- `backend/`: FastAPI, validation, SQLite persistence, model inference, and warning rules.
- `ml/`: dataset cleaning, training, calibration, selection, and evaluation.
- `artifacts/model.joblib`, `artifacts/metadata.json`: trained model and aggregate metadata.
- `tests/`: API integration and training audits.
- `public/`, `vendor/threeui/`: authored scene, required runtime/assets, and upstream notices.

The medical homepage derives from ThreeUI Sylva with custom DNA geometry. Original registered source and hashes are preserved and checked by `npm run verify:source`. ThreeUI and bundled Three.js retain their [MIT notices](vendor/threeui/LICENSE); see [asset notices](vendor/threeui/ASSET-LICENSES.md), [font notices](vendor/threeui/FONT-LICENSES.md), and [photo credits](public/images/credits.md). Google Fonts requires network access; the application otherwise runs locally after dependency installation. No project-wide reuse license is asserted beyond the included upstream licenses.

Repository history starts with a clean project snapshot and tracks subsequent fixes, without the parent workspace's commit history. Download a source ZIP if you want files without a `.git` history directory.
