-- DEMO ONLY: these anonymous policies are unsafe for real or identifiable patient data.
CREATE TABLE IF NOT EXISTS public.clinical_patients (
  id TEXT PRIMARY KEY,
  details TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.clinical_observations (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.clinical_patients(id),
  department TEXT NOT NULL,
  entered_by TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  received_at TEXT NOT NULL,
  values_json TEXT NOT NULL,
  notes TEXT NOT NULL,
  request_id TEXT NOT NULL,
  UNIQUE(patient_id, request_id)
);

CREATE INDEX IF NOT EXISTS observation_patient_time
  ON public.clinical_observations(patient_id, observed_at);

CREATE TABLE IF NOT EXISTS public.clinical_assessments (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.clinical_patients(id),
  observation_id TEXT NOT NULL UNIQUE,
  evaluated_at TEXT NOT NULL,
  result TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.clinical_alerts (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.clinical_patients(id),
  assessment_id TEXT NOT NULL,
  severity TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at TEXT NOT NULL,
  acknowledged_at TEXT,
  acknowledged_by TEXT,
  resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS public.clinical_patient_files (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.clinical_patients(id),
  storage_path TEXT NOT NULL UNIQUE,
  file_name TEXT NOT NULL,
  content_type TEXT NOT NULL,
  file_size INTEGER NOT NULL,
  uploaded_at TEXT NOT NULL
);

GRANT SELECT, INSERT, UPDATE, DELETE ON
  public.clinical_patients,
  public.clinical_observations,
  public.clinical_assessments,
  public.clinical_alerts,
  public.clinical_patient_files
TO anon;
GRANT USAGE ON SCHEMA public TO anon;

ALTER TABLE public.clinical_patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clinical_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clinical_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clinical_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clinical_patient_files ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS icuguard_demo_anon_all ON public.clinical_patients;
CREATE POLICY icuguard_demo_anon_all ON public.clinical_patients
  FOR ALL TO anon USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS icuguard_demo_anon_all ON public.clinical_observations;
CREATE POLICY icuguard_demo_anon_all ON public.clinical_observations
  FOR ALL TO anon USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS icuguard_demo_anon_all ON public.clinical_assessments;
CREATE POLICY icuguard_demo_anon_all ON public.clinical_assessments
  FOR ALL TO anon USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS icuguard_demo_anon_all ON public.clinical_alerts;
CREATE POLICY icuguard_demo_anon_all ON public.clinical_alerts
  FOR ALL TO anon USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS icuguard_demo_anon_all ON public.clinical_patient_files;
CREATE POLICY icuguard_demo_anon_all ON public.clinical_patient_files
  FOR ALL TO anon USING (true) WITH CHECK (true);

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
  'clinical-attachments',
  'clinical-attachments',
  false,
  10485760,
  ARRAY['application/pdf', 'image/jpeg', 'image/png']::text[]
)
ON CONFLICT (id) DO UPDATE SET
  public = false,
  file_size_limit = 10485760,
  allowed_mime_types = ARRAY['application/pdf', 'image/jpeg', 'image/png']::text[];

GRANT USAGE ON SCHEMA storage TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON storage.objects TO anon;
DROP POLICY IF EXISTS icuguard_demo_anon_all ON storage.objects;
CREATE POLICY icuguard_demo_anon_all ON storage.objects
  FOR ALL TO anon
  USING (bucket_id = 'clinical-attachments')
  WITH CHECK (bucket_id = 'clinical-attachments');

CREATE OR REPLACE FUNCTION public.save_clinical_observation(
  p_observation jsonb,
  p_assessment jsonb,
  p_alert jsonb,
  p_resolve_alerts boolean
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
  existing public.clinical_observations%ROWTYPE;
  stored_result TEXT;
BEGIN
  SELECT * INTO existing
  FROM public.clinical_observations
  WHERE patient_id = p_observation->>'patient_id'
    AND request_id = p_observation->>'request_id'
  FOR UPDATE;

  IF FOUND THEN
    IF existing.values_json <> p_observation->>'values_json'
      OR existing.department <> p_observation->>'department'
      OR existing.observed_at <> p_observation->>'observed_at'
      OR existing.entered_by <> p_observation->>'entered_by'
      OR existing.notes <> p_observation->>'notes' THEN
      RETURN jsonb_build_object('conflict', true);
    END IF;
    SELECT result INTO stored_result
    FROM public.clinical_assessments
    WHERE observation_id = existing.id;
    RETURN jsonb_build_object(
      'duplicate', true,
      'observation_id', existing.id,
      'assessment', stored_result::jsonb
    );
  END IF;

  INSERT INTO public.clinical_observations (
    id, patient_id, department, entered_by, observed_at, received_at,
    values_json, notes, request_id
  ) VALUES (
    p_observation->>'id', p_observation->>'patient_id',
    p_observation->>'department', p_observation->>'entered_by',
    p_observation->>'observed_at', p_observation->>'received_at',
    p_observation->>'values_json', p_observation->>'notes',
    p_observation->>'request_id'
  );
  INSERT INTO public.clinical_assessments (
    id, patient_id, observation_id, evaluated_at, result
  ) VALUES (
    p_assessment->>'id', p_assessment->>'patient_id',
    p_assessment->>'observation_id', p_assessment->>'evaluated_at',
    p_assessment->>'result'
  );
  IF p_alert IS NOT NULL AND p_alert <> 'null'::jsonb THEN
    INSERT INTO public.clinical_alerts (
      id, patient_id, assessment_id, severity, message, created_at,
      acknowledged_at, acknowledged_by, resolved_at
    ) VALUES (
      p_alert->>'id', p_alert->>'patient_id', p_alert->>'assessment_id',
      p_alert->>'severity', p_alert->>'message', p_alert->>'created_at',
      NULL, NULL, NULL
    );
  END IF;
  IF p_resolve_alerts THEN
    UPDATE public.clinical_alerts
    SET resolved_at = p_assessment->>'evaluated_at'
    WHERE patient_id = p_observation->>'patient_id' AND resolved_at IS NULL;
  END IF;
  RETURN jsonb_build_object(
    'duplicate', false,
    'observation_id', p_observation->>'id'
  );
END;
$$;

GRANT EXECUTE ON FUNCTION public.save_clinical_observation(jsonb, jsonb, jsonb, boolean) TO anon;
NOTIFY pgrst, 'reload schema';
