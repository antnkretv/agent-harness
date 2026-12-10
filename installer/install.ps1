$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$name = if ($env:AGENT_HARNESS_NAME) { $env:AGENT_HARNESS_NAME } else { '__NAME__' }
$version = if ($env:AGENT_HARNESS_VERSION) { $env:AGENT_HARNESS_VERSION } else { '__VERSION__' }
$repository = if ($env:AGENT_HARNESS_REPOSITORY) { $env:AGENT_HARNESS_REPOSITORY } else { '__REPOSITORY__' }
$url = "$repository/releases/download/v$version/$name-$version.tar.gz"

$root = git rev-parse --show-toplevel 2>$null
if (-not $root) { throw "agent-harness: запустите команду в рабочей копии git-репозитория проекта" }
if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) { throw "agent-harness: вопросы установки задаются только в терминале: запустите команду в окне PowerShell" }

$cache = Join-Path ([Environment]::GetFolderPath('UserProfile')) ".cache\$name-$version"
$archive = Join-Path $cache "$name-$version.tar.gz"
New-Item -ItemType Directory -Force -Path $cache | Out-Null
try {
    $kept = (Test-Path $archive) -and (Test-Path "$archive.sha256")
    if ($kept) {
        $kept = ([IO.File]::ReadAllText("$archive.sha256") -split '\s+')[0].ToLowerInvariant() -eq (Get-FileHash -Algorithm SHA256 -Path $archive).Hash.ToLowerInvariant()
    }
    if (-not $kept) {
        Remove-Item -Force "$archive", "$archive.sha256" -ErrorAction SilentlyContinue
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 300 -Uri $url -OutFile "$archive.part"
        $published = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 60 -Uri "$url.sha256").Content
        if ($published -is [byte[]]) { $published = [Text.Encoding]::UTF8.GetString($published) }
        $expected = ($published -split '\s+')[0].ToLowerInvariant()
        $actual = (Get-FileHash -Algorithm SHA256 -Path "$archive.part").Hash.ToLowerInvariant()
        if ($expected -ne $actual) {
            Remove-Item -Force "$archive.part" -ErrorAction SilentlyContinue
            throw "agent-harness: sha256 архива $actual не совпал с опубликованным $expected"
        }
        [IO.File]::WriteAllText("$archive.sha256", $published)
        Move-Item -Force "$archive.part" $archive
    }
    $unpacked = Join-Path $cache 'source'
    Remove-Item -Recurse -Force $unpacked -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Path $unpacked | Out-Null
    tar -xzf $archive -C $unpacked
    if ($LASTEXITCODE -ne 0) { throw "agent-harness: не удалось распаковать архив: нужен tar из Windows 10 или новее" }
    $kit = Get-ChildItem -Directory -Path $unpacked | Select-Object -First 1
    if (-not $kit -or -not (Test-Path (Join-Path $kit.FullName 'installer/ah.py'))) { throw "agent-harness: в архиве нет каталога комплекта с installer/ah.py" }
    $python = Join-Path $kit.FullName 'payload\.harness\hooks\python.cmd'
    & $python -c 'import sys; sys.exit(sys.version_info < (3, 11, 4))' 2>$null
    if ($LASTEXITCODE -ne 0) { throw "agent-harness: нужен Python 3.11.4 или новее: интерпретатор, который выбирает .harness\hooks\python.cmd, не найден или старше" }
    $entry = Join-Path $kit.FullName 'installer/ah.py'
    $env:AGENT_HARNESS_ENTRY = 'release'
    & $python -B $entry init --target $root --archive $archive
    if ($LASTEXITCODE -ne 0) { throw "agent-harness: ah init завершился с кодом $LASTEXITCODE; повтор из кеша: `$env:AGENT_HARNESS_ENTRY='release'; & '$python' -B '$entry' init --target '$root' --archive '$archive'" }
}
finally {
    Remove-Item Env:AGENT_HARNESS_ENTRY -ErrorAction SilentlyContinue
}
