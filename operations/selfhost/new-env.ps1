# Creates .env.production with fresh random secrets. Refuses to overwrite an existing file.
# Run from the repository folder:  powershell -ExecutionPolicy Bypass -File operations\selfhost\new-env.ps1
$ErrorActionPreference = "Stop"
$target = Join-Path (Get-Location) ".env.production"
if (Test-Path $target) { Write-Host ".env.production already exists; not touching it."; exit 1 }

function New-Secret([int]$bytes) {
  $b = New-Object byte[] $bytes
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  return ([Convert]::ToBase64String($b) -replace '[+/=]', '')
}

$text = Get-Content (Join-Path $PSScriptRoot "env.production.example") -Raw
$text = $text -replace '(?m)^APP_SECRET_KEY=.*$', ("APP_SECRET_KEY=" + (New-Secret 48))
$text = $text -replace '(?m)^POSTGRES_PASSWORD=.*$', ("POSTGRES_PASSWORD=" + (New-Secret 24))
[System.IO.File]::WriteAllText($target, $text)
Write-Host "Created .env.production. Now fill in PUBLIC_APP_URL, the Razorpay values and TUNNEL_TOKEN."
