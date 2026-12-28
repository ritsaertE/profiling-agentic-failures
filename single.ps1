# Single-file tasks (candidate list of 2026-12-16), after the Mini run. From the repo root:
#   .\single.ps1 setup
#   .\single.ps1 plan
#   .\single.ps1 check                        shows which plans have several writers on one file
#   .\single.ps1 run -Tasks django-13513,...  (or -Tasks all)
#   .\single.ps1 grade
# django-12276 and sphinx-8475 are left out: they already ran in Mini, with one writer per file.
param(
  [Parameter(Mandatory=$true)][ValidateSet("setup","plan","check","run","grade")][string]$Step,
  [string[]]$Tasks = @()
)
Set-Location $PSScriptRoot
$label = "diff-single"
$topos = "sequential","parallel","overparallel"
$reps = 3
$list = @(
  # under 15 minutes
  "django__django-13363", "django__django-13551", "django__django-13741",
  "django__django-15572", "sphinx-doc__sphinx-7440", "sympy__sympy-21847",
  # 15 minutes to 1 hour
  "django__django-11728", "django__django-13513", "django__django-15916",
  "pytest-dev__pytest-7324", "pytest-dev__pytest-7571", "pytest-dev__pytest-10051",
  "sphinx-doc__sphinx-9602", "sympy__sympy-20154"
)

# true / false = result of the gold check, $null = not checked yet
function Get-Valid($t) {
  $f = "tasks/$t/env.json"
  if (-not (Test-Path $f)) { return $null }
  return (Get-Content $f -Raw | ConvertFrom-Json).validation.valid
}

function Test-Plan($t) { Test-Path "graphs/$t.$label.decomp.txt" }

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

# short names (django-13513) or full ids; "all" = every task that has a plan and a valid gold check
function Resolve-Tasks($names) {
  if ($names.Count -eq 1 -and $names[0] -eq "all") {
    return @($list | Where-Object { (Test-Plan $_) -and (Get-Valid $_) -eq $true })
  }
  foreach ($n in $names) {
    $hit = @($list | Where-Object { $_ -eq $n -or $_ -like "*__$n" })
    if ($hit.Count -ne 1) { throw "STOP: '$n' is not in the task list" }
    if (-not (Test-Plan $hit[0])) { throw "STOP: no plan yet for $($hit[0])" }
    if ((Get-Valid $hit[0]) -ne $true) { throw "STOP: no valid gold check for $($hit[0])" }
    $hit[0]
  }
}

switch ($Step) {
  "setup" {
    $new = @($list | Where-Object { -not (Test-Path "tasks/$_/repo") })
    if ($new.Count) { python scripts/task_setup.py $new --no-env }
    python scripts/task_env.py $list
    $excluded = @($list | Where-Object { (Get-Valid $_) -eq $false })
    $unchecked = @($list | Where-Object { $null -eq (Get-Valid $_) })
    Write-Host "`nExcluded (gold check failed): $($excluded.Count) $($excluded -join ', ')"
    if ($unchecked.Count) { Write-Host "NOT CHECKED, run setup again: $($unchecked -join ', ')" }
    else { Write-Host "SETUP OK" }
  }
  "plan" {
    foreach ($t in $list) {
      if ((Get-Valid $t) -ne $true) { Write-Host "skip $t (no valid gold check)"; continue }
      if (-not (Test-Plan $t)) { python scripts/plan_task.py $t --label $label }
    }
    Write-Host "PLANNING DONE"
  }
  "check" {
    $planned = @($list | Where-Object { Test-Plan $_ })
    python scripts/render_topologies.py
    if ($LASTEXITCODE -ne 0) { Write-Host "A PLAN IS INVALID, see the error above"; exit 1 }
    $shared = 0
    foreach ($t in $planned) {
      $g = Get-Content "graphs/rendered/$t.$label.overparallel.json" -Raw | ConvertFrom-Json
      $w = @(foreach ($n in $g.nodes) { foreach ($f in $n.writes) { [pscustomobject]@{File=$f; Node=$n.id} } })
      $multi = @($w | Group-Object File | Where-Object { $_.Count -gt 1 })
      if ($multi.Count) {
        $shared++
        Write-Host "`nSHARED  $t ($(@($g.nodes).Count) nodes)"
        foreach ($m in $multi) { Write-Host "        $($m.Name): $(($m.Group | ForEach-Object { $_.Node }) -join ', ')" }
      } else { Write-Host "`nsingle  $t ($(@($g.nodes).Count) nodes)" }
    }
    Write-Host "`n$shared of $($planned.Count) plans have a file with more than one writer"
    $missing = @($list | Where-Object { -not (Test-Plan $_) })
    if ($missing.Count) { Write-Host "NO PLAN: $($missing -join ', ')" }
  }
  "run" {
    if (-not $Tasks.Count) { Write-Host "Give the tasks: .\single.ps1 run -Tasks django-13513,sympy-20154 (or all)"; exit 1 }
    $todo = @(Resolve-Tasks $Tasks)
    if (-not $todo.Count) { Write-Host "STOP: nothing to run"; exit 1 }
    $want = $todo.Count * $topos.Count * $reps
    Write-Host "$($todo.Count) tasks, $want runs"
    foreach ($round in 1..10) {
      python scripts/run_task.py $todo --label $label --topologies $topos --reps $reps --no-tests
      $bad = @(Get-Bad $todo)
      $have = @(Get-Runs $todo).Count
      Write-Host "Round ${round}: $have of $want runs present, $($bad.Count) to redo"
      if ($bad.Count -eq 0 -and $have -eq $want) { Write-Host "ALL CLEAN"; exit 0 }
      if ($bad.Count) {
        $dest = "archive/api_errors/$(Get-Date -Format yyyyMMdd-HHmmss)-single"
        New-Item -ItemType Directory -Force $dest | Out-Null
        $bad | Move-Item -Destination $dest
      }
      if ($round -lt 10) { Start-Sleep -Seconds 600 }
    }
    Write-Host "NOT CLEAN after 10 rounds, run this command again"
  }
  "grade" {
    $done = @($list | Where-Object { @(Get-Runs @($_)).Count })
    if (-not $done.Count) { Write-Host "STOP: no runs yet"; exit 1 }
    $want = $done.Count * $topos.Count * $reps
    $bad = @(Get-Bad $done)
    $have = @(Get-Runs $done).Count
    if ($bad.Count -or $have -ne $want) {
      Write-Host "STOP: $have of $want runs present, $($bad.Count) broken. Finish the run step first."
      exit 1
    }
    python scripts/run_task.py $done --label $label --topologies $topos --reps $reps
  }
}
