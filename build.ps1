# Builds dist\WerkstudentFinder\WerkstudentFinder.exe (needs: python -m pip install --user pyinstaller)
Set-Location $PSScriptRoot
$data = (Resolve-Path "app\data").Path
# PyInstaller logs progress to stderr, so judge success by its exit code, not by the error stream.
python -m PyInstaller --noconfirm --clean --windowed --onedir --name WerkstudentFinder `
    --add-data "$data;app/data" --distpath dist --workpath build --specpath build run.py 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (exit $LASTEXITCODE)" }
Write-Host "Built: $PSScriptRoot\dist\WerkstudentFinder\WerkstudentFinder.exe"
