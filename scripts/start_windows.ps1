# Run from the extracted krikbuzz-live directory.
$ErrorActionPreference = "Stop"
if (-not (Test-Path ".env")) {
    Copy-Item .env.example .env
    Write-Host "Created .env. Edit it to set LLM_API_KEY / ADMIN_EMAIL / ADMIN_PASSWORD / VAPID_SUBJECT."
}
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -m venv .venv
}
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
