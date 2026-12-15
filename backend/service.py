from contextlib import asynccontextmanager
from pathlib import Path
import json
import joblib
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from .clinical import clinical_store, create_clinical_router, initialize_database

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / 'backend' / '.env')
STATE = {}


@asynccontextmanager
async def lifespan(app):
    model_path = ROOT / 'artifacts/model.joblib'
    if not model_path.exists():
        raise RuntimeError('Train the model first: python -m ml.train')
    STATE['bundle'] = joblib.load(model_path)
    STATE['metadata'] = json.loads((ROOT / 'artifacts/metadata.json').read_text())
    # Training rows are never loaded into the operational patient registry.
    initialize_database()
    yield
    STATE.clear()


app = FastAPI(title='ICUGuard central patient system', version='2.0.0', lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    # Return actionable validation messages without echoing patient data or notes.
    return JSONResponse(status_code=422, content={'detail': [
        {key: issue[key] for key in ('loc', 'msg', 'type') if key in issue}
        for issue in error.errors()
    ]})


app.include_router(create_clinical_router(STATE))


@app.get('/api/health')
def health():
    with clinical_store() as store:
        count = len(store.patients())
    return dict(status='ready', model_version=STATE['metadata']['version'], registered_patients=count)
