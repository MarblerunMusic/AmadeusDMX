$branch = git branch --show-current

if ($branch -eq "main") {
    Write-Host "Already on main. Aborting."
    exit 1
}

if (git status --porcelain) {
    Write-Host "You have uncommitted changes. Commit or stash them first."
    exit 1
}

Write-Host "Merging branch: $branch"

$confirm = Read-Host "Continue? (y/n)"
if ($confirm -ne "y") { exit 0 }

git fetch origin
if ($LASTEXITCODE -ne 0) { exit 1 }

git switch main
if ($LASTEXITCODE -ne 0) { exit 1 }

git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { exit 1 }

git merge --no-ff $branch

if ($LASTEXITCODE -ne 0) {
    Write-Host "Merge failed. Resolve conflicts before continuing."
    exit 1
}

git push origin main
if ($LASTEXITCODE -ne 0) {
    Write-Host "Push failed. Your local merge is still present."
    exit 1
}

git branch -d $branch
if ($LASTEXITCODE -ne 0) { exit 1 }

$deleteRemote = Read-Host "Delete remote branch too? (y/n)"

if ($deleteRemote -eq "y") {
    git push origin --delete $branch
}

Write-Host "Merge completed successfully!"