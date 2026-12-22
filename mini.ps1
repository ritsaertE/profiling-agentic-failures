# SWE-bench Verified Mini run. From the repo root:
#   .\mini.ps1 setup | plan a|b|c | check | pilot | run a|b|c | grade
param(
  [Parameter(Mandatory=$true)][ValidateSet("setup","plan","check","pilot","run","grade")][string]$Step,
  [ValidateSet("a","b","c","all")][string]$List = "all"
)
Set-Location $PSScriptRoot
$label = "diff-mini"
$topos = "sequential","parallel","overparallel"
$reps = 3

function Read-List($name) { @(Get-Content "data/mini/mini_$name.txt" | Where-Object { $_.Trim() }) }

# true / false = result of the gold check, $null = not checked yet
function Get-Valid($t) {
  $f = "tasks/$t/env.json"
  if (-not (Test-Path $f)) { return $null }
  return (Get-Content $f -Raw | ConvertFrom-Json).validation.valid
}

# tasks with a valid gold check; stops if a task has not been checked
function Get-Tasks($name) {
  $all = Read-List $name
  $unchecked = @($all | Where-Object { $null -eq (Get-Valid $_) })
  if ($unchecked.Count) {
    Write-Host "STOP: no gold check yet for: $($unchecked -join ', '). Run: .\mini.ps1 setup"
    exit 1
  }
  return @($all | Where-Object { (Get-Valid $_) -eq $true })
}

function Get-Runs($tasks) {
  foreach ($t in $tasks) { Get-ChildItem runs -Directory -Filter "$t.$label.*" }
}

# half-finished runs and runs in which a node had an API error
function Get-Bad($tasks) {
  Get-Runs $tasks | Where-Object {
    $f = Join-Path $_.FullName "trace.json"
    -not (Test-Path $f) -or (Select-String -Path $f -Pattern '"error": "\w+Error\(' -Quiet)
  }
}

switch ($Step) {
  "setup" {
    powercfg /change standby-timeout-ac 0
    powercfg /change hibernate-timeout-ac 0
    if (-not (Test-Path runs/grades.backup.json)) { Copy-Item runs/grades.json runs/grades.backup.json }
    $all = Read-List "all"
    $new = @($all | Where-Object { -not (Test-Path "tasks/$_/repo") })
    if ($new.Count) { python scripts/task_setup.py $new --no-env }
    python scripts/task_env.py $all
    $excluded = @($all | Where-Object { (Get-Valid $_) -eq $false })
    $unchecked = @($all | Where-Object { $null -eq (Get-Valid $_) })
    Write-Host "`nExcluded (gold check failed), report these: $($excluded.Count) $($excluded -join ', ')"
    if ($unchecked.Count) { Write-Host "NOT CHECKED, run setup again: $($unchecked -join ', ')" }
    else { Write-Host "SETUP OK" }
  }
  "plan" {
    foreach ($t in (Get-Tasks $List)) {
      if (-not (Test-Path "graphs/$t.$label.decomp.txt")) { python scripts/plan_task.py $t --label $label }
    }
    Write-Host "PLANNING DONE for list $List"
  }
  "check" {
    $tasks = Get-Tasks "all"
    $missing = @($tasks | Where-Object { -not (Test-Path "graphs/$_.$label.decomp.txt") })
    python scripts/render_topologies.py
    $ok = $LASTEXITCODE -eq 0
    if ($missing.Count) { Write-Host "`nMISSING PLANS, run plan again: $($missing -join ', ')" }
    if (-not $ok) { Write-Host "`nA PLAN IS INVALID, see the error above" }
    if ($ok -and -not $missing.Count) { Write-Host "`nPLANS OK: $($tasks.Count) tasks" }
  }
  "pilot" {
    $t = (Get-Tasks "all")[0]
    python scripts/run_task.py $t --label $label --topologies sequential --reps $reps
  }
  "run" {
    $tasks = Get-Tasks $List
    $want = $tasks.Count * $topos.Count * $reps
    foreach ($round in 1..10) {
      python scripts/run_task.py $tasks --label $label --topologies $topos --reps $reps --no-tests
      $bad = @(Get-Bad $tasks)
      $have = @(Get-Runs $tasks).Count
      Write-Host "Round ${round}: $have of $want runs present, $($bad.Count) to redo"
      if ($bad.Count -eq 0 -and $have -eq $want) { Write-Host "ALL CLEAN"; exit 0 }
      if ($bad.Count) {
        $dest = "archive/api_errors/$(Get-Date -Format yyyyMMdd-HHmmss)-$List"
        New-Item -ItemType Directory -Force $dest | Out-Null
        $bad | Move-Item -Destination $dest
      }
      if ($round -lt 10) { Start-Sleep -Seconds 600 }
    }
    Write-Host "NOT CLEAN after 10 rounds, run this command again"
  }
  "grade" {
    $tasks = Get-Tasks "all"
    $want = $tasks.Count * $topos.Count * $reps
    $bad = @(Get-Bad $tasks)
    $have = @(Get-Runs $tasks).Count
    if ($bad.Count -or $have -ne $want) {
      Write-Host "STOP: $have of $want runs present, $($bad.Count) broken. Finish the run step first."
      exit 1
    }
    python scripts/run_task.py $tasks --label $label --topologies $topos --reps $reps
  }
}
