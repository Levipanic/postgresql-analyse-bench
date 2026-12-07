param(
    [switch]$Live,
    [switch]$Stop,
    [ValidateRange(1, 65535)][int]$Port = 8088,
    [string]$Subnet = '',
    [switch]$Build,
    [switch]$Pull,
    [switch]$Offline,
    [switch]$NoLoad,
    [switch]$NoOpen,
    [string]$Distro = ''
)

$ErrorActionPreference = 'Stop'
if ((@($Build, $Pull, $Offline) | Where-Object { $_ }).Count -gt 1) {
    throw 'Use only one of -Build, -Pull and -Offline.'
}
if (-not ($Live -or $Stop)) {
    $archive = Join-Path $PSScriptRoot 'demo/index.html'
    if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) { throw 'Missing demo/index.html.' }
    Write-Output $archive
    if (-not $NoOpen) { Start-Process -FilePath $archive }
    return
}

function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed (exit $LASTEXITCODE)." }
}

$native = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $null = & docker info 2>$null
    $native = $LASTEXITCODE -eq 0
}
$url = "http://127.0.0.1:$Port/"
if (-not $native) {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { throw 'Start Docker Desktop or install Docker Engine in WSL.' }
    $wsl = @()
    if ($Distro) { $wsl += @('-d', $Distro) }
    $action = if ($Stop) { '--stop' } else { '--live' }
    $options = @($action, '--port', "$Port", '--no-open')
    if ($Subnet) { $options += @('--subnet', $Subnet) }
    if ($Build) { $options += '--build' }
    if ($Pull) { $options += '--pull' }
    if ($Offline) { $options += '--offline' }
    if ($NoLoad) { $options += '--no-load' }
    & wsl @wsl --cd $PSScriptRoot -- bash ./demo.sh @options
    if ($LASTEXITCODE -ne 0) { throw "The WSL launcher failed (exit $LASTEXITCODE)." }
    if (-not ($Stop -or $NoOpen)) { Start-Process $url }
    return
}

$oldPort = $env:API_PORT
$oldSubnet = $env:COMPOSE_SUBNET
Push-Location $PSScriptRoot
try {
    $env:API_PORT = "$Port"
    $env:COMPOSE_SUBNET = $Subnet
    $compose = @('compose', '--env-file', 'demo/settings.env', '-p', 'pgforecast-demo', '-f', 'compose.yaml', '-f', 'demo/live.yaml')
    Invoke-Docker compose version
    if ($Stop) {
        Invoke-Docker @compose --profile load stop
        return
    }
    $null = & docker image inspect pgforecast-demo-postgres:portable pgforecast-demo-app:portable 2>$null
    $available = $LASTEXITCODE -eq 0
    if ($Pull) {
        foreach ($component in 'postgres', 'app') {
            $source = "ghcr.io/levipanic/postgresql-analyse-bench-${component}:demo"
            Invoke-Docker pull $source
            Invoke-Docker tag $source "pgforecast-demo-${component}:portable"
        }
    }
    elseif ($Build -or (-not $Offline -and -not $available)) {
        Invoke-Docker @compose build postgres api
    }
    elseif (-not $available) {
        throw 'Portable images not found. Run docker load -i FILE or start with -Build.'
    }
    Invoke-Docker @compose up -d --wait --wait-timeout 120 --pull never --no-build api collector scheduler
    Invoke-Docker @compose exec -T api python -c "import json, urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/status', timeout=8))['storage_state'] == 'ready'"
    if (-not $NoLoad) { Invoke-Docker @compose up -d --pull never --no-build load }
    Write-Output $url
    if (-not $NoOpen) { Start-Process $url }
}
finally {
    $env:API_PORT = $oldPort
    $env:COMPOSE_SUBNET = $oldSubnet
    Pop-Location
}
