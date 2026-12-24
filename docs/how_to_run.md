# How to run (Windows, PowerShell)

From the project folder:

```powershell
# 1. One-time setup
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Get the data (or download it by hand from the UCI page and unzip into data\raw)
New-Item -ItemType Directory -Force data\raw | Out-Null
Invoke-WebRequest "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip" -OutFile data\raw\online_retail_ii.zip
Expand-Archive data\raw\online_retail_ii.zip -DestinationPath data\raw -Force

# 3. Phase 1: ingest (about 1 minute) and clean (about 30 seconds)
python src\01_ingest.py
python src\02_clean.py
```

`02_clean.py` prints 8 PASS/FAIL checks and rewrites `docs\cleaning_log.md`.
The database ends up at `data\retail.db` (about 340 MB, git-ignored).

If `Activate.ps1` is blocked, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Phase 2

```powershell
python src\03_analysis.py
```

Builds the `a_*` analysis tables in `data\retail.db` (a few seconds) and rewrites `docs\phase2_findings.md`.

## Phase 3

```powershell
python src\04_validate.py        # re-cleans the raw Excel in pandas and checks 21 headline numbers against SQL (about 1 minute)
python src\05_export_powerbi.py  # writes the Power BI CSVs to data\powerbi\ (about 10 seconds)
```

## Phase 4

Follow `docs\powerbi_build_guide.md` in Power BI Desktop. The report theme is `powerbi\retail_theme.json`.
