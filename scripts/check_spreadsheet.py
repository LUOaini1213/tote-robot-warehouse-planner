"""Optional, Windows only: open the workbook in the spreadsheet program that is installed (Excel or WPS),
type in a few customers, let the program calculate, and compare with Python.

    python scripts/check_spreadsheet.py

The automatic tests use the small calculator in toteplan/xlcalc.py instead; this is the check that a real
program opens the file and gets the same numbers. The result is added to results/excel_check.json.
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toteplan import excel, outputs  # noqa: E402
from toteplan.common import RESULTS, read_json, write_json  # noqa: E402

SCRIPT = r"""
param([string]$Book, [string]$Cases, [string]$Out)
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject Excel.Application
try {
  $app.Visible = $false
  $app.DisplayAlerts = $false
  $wb = $app.Workbooks.Open($Book, 0, $true)
  $job = Get-Content -Raw -Encoding UTF8 $Cases | ConvertFrom-Json
  $all = @()
  foreach ($case in $job.cases) {
    foreach ($c in $case) { $wb.Worksheets.Item($c.sheet).Range($c.cell).Value2 = [double]$c.value }
    $app.Calculate()
    $row = [ordered]@{}
    foreach ($o in $job.read) { $row[$o.key] = $wb.Worksheets.Item($o.sheet).Range($o.cell).Value2 }
    $all += [pscustomobject]$row
  }
  $wb.Close($false)
  @{ program = "$($app.Name) $($app.Version)"; results = $all } | ConvertTo-Json -Depth 5 | Out-File -Encoding UTF8 $Out
} finally {
  $app.Quit()
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
}
"""


def main(n: int = 20) -> int:
    base, rng = outputs.tool_inputs(), random.Random(21)
    cases = [base] + [outputs.random_inputs(base, rng) for _ in range(n - 1)]
    where, rows = excel.cells(outputs.XLSX)
    job = {"cases": [[{"sheet": where[k][0], "cell": where[k][1], "value": v} for k, v in x.items()] for x in cases],
           "read": [{"key": k, "sheet": excel.CALC, "cell": f"C{rows[k]}"} for k in outputs.SAME]}
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "run.ps1").write_text(SCRIPT, encoding="utf-8-sig")
        (t / "cases.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8-sig")
        copy = t / "book.xlsx"
        copy.write_bytes(outputs.XLSX.read_bytes())
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(t / "run.ps1"), str(copy), str(t / "cases.json"), str(t / "out.json")],
                       check=True, timeout=240)
        out = json.loads((t / "out.json").read_text(encoding="utf-8-sig"))
    gaps = [outputs.worst_gap(a, outputs.python_result(x)) for a, x in zip(out["results"], cases)]
    r = read_json(RESULTS / "excel_check.json")
    r["spreadsheet_program"] = {"program": out["program"].strip(), "cases": len(cases), "largest_difference": max(gaps), "sha256": outputs.book_hash(outputs.XLSX)}
    write_json(RESULTS / "excel_check.json", r)
    print(r["spreadsheet_program"])
    return 0 if max(gaps) < 1e-9 else 1


if __name__ == "__main__":
    sys.exit(main())
