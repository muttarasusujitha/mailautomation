<#
.SYNOPSIS
Runs the TrainerSync PC lead agent (lead_agent.py) with the same import paths and
LinkedIn profile as the sign-in helper. Extra arguments go to lead_agent.py.

.EXAMPLE
./tools/run-lead-agent.ps1 --dry-run --domains "DevOps" --mode trainer
./tools/run-lead-agent.ps1
./tools/run-lead-agent.ps1 --loop --interval-minutes 60
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    # Python to use. Defaults to the service .venv when it exists.
    [string]$Python = '',
    # Local file with the agent token (one line). Keep it outside the repository.
    [string]$TokenFile = (Join-Path $env:USERPROFILE '.trainersync-lead-agent-token'),
    # LinkedIn browser profile. Defaults to the path documented by the sign-in helper.
    [string]$ProfilePath = '',
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$AgentArgs
)

$ErrorActionPreference = 'Stop'
$servicePath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../services/intelligence-service'))
$sharedRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$agentScript = Join-Path $PSScriptRoot 'lead_agent.py'

if (-not $Python) {
    $venvPython = Join-Path $servicePath '.venv/Scripts/python.exe'
    $Python = if (Test-Path $venvPython) { $venvPython } else { 'python' }
}
if (-not $ProfilePath) {
    $ProfilePath = if ($env:LINKEDIN_BOT_PROFILE_PATH) { $env:LINKEDIN_BOT_PROFILE_PATH } else { Join-Path $servicePath 'linkedin-bot-profile' }
}

$saved = @{}
foreach ($name in 'PYTHONPATH', 'LINKEDIN_BOT_PROFILE_PATH', 'LEAD_AGENT_TOKEN', 'TRAINER_FINDER_ENABLED', 'PYTHONUTF8') {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$exitCode = 1
Push-Location $servicePath
try {
    # "app" lives in the service folder; "shared" lives in the microservices root.
    $env:PYTHONPATH = (@($servicePath, $sharedRoot, $saved['PYTHONPATH']) | Where-Object { $_ }) -join [System.IO.Path]::PathSeparator
    $env:LINKEDIN_BOT_PROFILE_PATH = [System.IO.Path]::GetFullPath($ProfilePath)
    if (-not $env:TRAINER_FINDER_ENABLED) { $env:TRAINER_FINDER_ENABLED = 'true' }
    $env:PYTHONUTF8 = '1'

    # The token goes to the child process environment only; it is never printed.
    if (-not $env:LEAD_AGENT_TOKEN -and (Test-Path -LiteralPath $TokenFile)) {
        $token = (Get-Content -LiteralPath $TokenFile -Raw).Trim()
        if ($token) { $env:LEAD_AGENT_TOKEN = $token }
        Remove-Variable token
    }

    & $Python -u $agentScript @AgentArgs
    $exitCode = $LASTEXITCODE
} finally {
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process')
    }
    Pop-Location
}
exit $exitCode
