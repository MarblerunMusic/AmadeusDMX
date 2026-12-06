git add -A

git diff --cached --quiet

if ($LASTEXITCODE -eq 0) {
    Write-Host "No changes to commit."
    exit 0
}

$message = Read-Host "Enter commit message"

if ([string]::IsNullOrWhiteSpace($message)) {
    Write-Host "Commit cancelled."
    exit 1
}

git commit -m $message

if ($LASTEXITCODE -ne 0) {
    exit 1
}

git push -u origin HEAD