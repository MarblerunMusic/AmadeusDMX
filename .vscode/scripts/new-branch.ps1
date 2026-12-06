$branch = Read-Host "Enter new branch name"

if ([string]::IsNullOrWhiteSpace($branch)) {
    Write-Host "Branch name cannot be empty."
    exit 1
}

git switch -c $branch

if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not create branch."
    exit 1
}

Write-Host "Successfully created branch: $branch"