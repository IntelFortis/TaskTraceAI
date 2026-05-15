$ErrorActionPreference = "Stop"

function Add-Finding {
  param(
    [string]$Severity,
    [string]$File,
    [string]$Issue
  )
  [pscustomobject]@{
    severity = $Severity
    file = $File
    issue = $Issue
  }
}

$files = @(
  "README.md",
  "CONTRIBUTING.md",
  "mkdocs.yml",
  "SECURITY.md"
)

$findings = @()

foreach ($f in $files) {
  if (-not (Test-Path $f)) { continue }
  $content = Get-Content $f -Raw

  if ($content -match "Coming soon|coming soon|on the way") {
    $findings += Add-Finding -Severity "medium" -File $f -Issue "Placeholder language detected."
  }

  if ($content -match "industry-first|only project that|unbypassable|best in class") {
    $findings += Add-Finding -Severity "medium" -File $f -Issue "Potential overclaim detected."
  }
}

$report = [ordered]@{
  timestamp = (Get-Date).ToString("s")
  passed = ($findings.Count -eq 0)
  findings = $findings
}

$reportJson = $report | ConvertTo-Json -Depth 5
Write-Output $reportJson

if ($findings.Count -gt 0) {
  exit 1
}
