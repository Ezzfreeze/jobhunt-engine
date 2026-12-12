# JobHunt daily runner (invoked by Windows Task Scheduler "JobHunt Daily").
# Pulls live sources if API keys are set, else rescans the newest seed, then
# regenerates reports/latest.html. Logs (UTF-8) to data\run.log.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot   # repo root (this script lives in scrape/)
$log = "$root\data\run.log"
Set-Location $root
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # decode python's UTF-8 output correctly (no '┬ú' for £)
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$ts] JobHunt daily run start" | Out-File -FilePath $log -Append -Encoding utf8
try {
    # Fresh harvest via JobSpy (no API keys). Failure here must not stop the rescore.
    $seed = "$root\data\seed_jobspy_$(Get-Date -Format 'yyyy-MM-dd').json"
    python "$root\scrape\jobspy_harvest.py" --hours 36 --out $seed 2>&1 | ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
    if (Test-Path $seed) {
        $n = (python -c "import json,sys;print(len(json.load(open(sys.argv[1],encoding='utf-8'))))" $seed)
        python "$root\scrape\automation.py" log jobspy $n $n "07:30 unattended JobSpy harvest" | Out-Null
        python "$root\scrape\run_daily.py" --seed $seed 2>&1 | ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
    } else {
        python "$root\scrape\run_daily.py" 2>&1 | ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
    }
    "[$ts] done -> reports\latest.html" | Out-File -FilePath $log -Append -Encoding utf8
} catch {
    "[$ts] ERROR $($_.Exception.Message)" | Out-File -FilePath $log -Append -Encoding utf8
}
