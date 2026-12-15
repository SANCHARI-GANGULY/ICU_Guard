$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
if (-not (Test-Path (Join-Path $projectRoot 'artifacts/model.joblib'))) {
    throw 'Train the model first with .venv/Scripts/python.exe -m ml.train'
}
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
$nodePath = (Get-Command node).Source
Start-Process -FilePath $pythonPath -ArgumentList '-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $projectRoot 'backend-server.log') -RedirectStandardError (Join-Path $projectRoot 'backend-server-error.log')
Start-Process -FilePath $nodePath -ArgumentList 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5173', '--strictPort' -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $projectRoot 'frontend-server.log') -RedirectStandardError (Join-Path $projectRoot 'frontend-server-error.log')
Write-Output 'ICUGuard: http://127.0.0.1:5173 | API: http://127.0.0.1:8000/docs'
