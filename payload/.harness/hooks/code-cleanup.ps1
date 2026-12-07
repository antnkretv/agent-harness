#Requires -Version 7.0
$ErrorActionPreference = 'SilentlyContinue'

$layer = Split-Path -Parent $PSScriptRoot
if ((Split-Path -Leaf $layer) -ne 'kit' -or (Split-Path -Leaf (Split-Path -Parent $layer)) -ne '.harness') { exit 0 }
$root = Split-Path -Parent (Split-Path -Parent $layer)

$messages = @{}
foreach ($registry in @((Join-Path $root '.harness/kit/messages.env'), (Join-Path $root '.harness/project/messages.env'))) {
  if (-not (Test-Path $registry)) { continue }
  foreach ($match in [regex]::Matches((Get-Content -Raw -LiteralPath $registry), "(?m)^MSG_([a-z][a-z0-9_]*)='([^']*)'")) {
    $messages[$match.Groups[1].Value] = $match.Groups[2].Value
  }
}

function Get-PlatformMessage {
  param([Parameter(Mandatory = $true, Position = 0)][string]$Key, [Parameter(ValueFromRemainingArguments = $true)][object[]]$Values = @())
  $template = $messages[$Key]
  if ($null -eq $template) { return ((@("@$Key") + $Values) -join ' ') }
  $state = @{ Index = 0 }
  return [regex]::Replace($template, '%[s%]', {
    param($spec)
    if ($spec.Value -eq '%%') { return '%' }
    $value = if ($state.Index -lt $Values.Count) { [string]$Values[$state.Index] } else { '' }
    $state.Index++
    return $value
  })
}

$apps = @()
$formatter = $true
$manifest = Join-Path $root '.harness/project/manifest.json'
if (Test-Path $manifest) {
  try {
    $project = Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json
    $apps = @($project.apps | Where-Object { $_.stack -eq 'dotnet' -and $_.solution })
    # По записи правила, а не по .config/dotnet-tools.json: манифест инструментов бывает и без CSharpier.
    $formatter = -not ($project.rules -and $project.rules.'dotnet-format' -and $project.rules.'dotnet-format'.off)
  } catch {
    [Console]::Error.WriteLine((Get-PlatformMessage cleanup_manifest_unparsed))
    exit 0
  }
}

if (-not $apps) {
  [Console]::Error.WriteLine((Get-PlatformMessage cleanup_no_solution))
  exit 0
}

$staged = @(git -c core.quotepath=false -C $root diff --cached --name-only --diff-filter=ACM) | Where-Object { $_ }

$formattable = $staged | Where-Object { $_ -match '\.(cs|csproj|props|targets)$' -or $_ -match '(^|/)\.editorconfig$' }
if (-not $formattable) { exit 0 }

foreach ($solution in @($apps | ForEach-Object { $_.solution } | Select-Object -Unique)) {
  $sln = Join-Path $root $solution
  if (-not (Test-Path $sln)) {
    [Console]::Error.WriteLine((Get-PlatformMessage cleanup_solution_missing $solution))
    continue
  }
  dotnet format style $sln --verbosity quiet | Out-Null
  dotnet format analyzers $sln --no-restore --verbosity quiet | Out-Null
}

if ($formatter) {
  foreach ($folder in @($apps | ForEach-Object { $_.path } | Select-Object -Unique)) {
    Push-Location (Join-Path $root $folder)
    dotnet tool restore | Out-Null
    dotnet tool run csharpier format . | Out-Null
    if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine((Get-PlatformMessage cleanup_csharpier_failed $folder)) }
    Pop-Location
  }
}

if ($staged) { git -c core.quotepath=false -C $root add -- $staged | Out-Null }
exit 0
