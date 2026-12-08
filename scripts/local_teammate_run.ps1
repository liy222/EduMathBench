[CmdletBinding()]
param(
    [ValidateRange(1,6)][int]$MemberId,
    [string]$InputFile,
    [string]$AnswersFile,
    [string]$DatasetRoot,
    [string]$ModelOverride,
    [ValidateRange(0,2147483647)][int]$Limit = 5,
    [ValidateRange(0,2147483647)][int]$Concurrency = 0,
    [switch]$SkipPull,
    [switch]$UseModelScope
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Source = Get-Command python -CommandType Application -ErrorAction SilentlyContinue
    if (-not $Source) { throw '找不到 Python。请安装 Python 3.12 并重新打开终端。' }
    $Python = $Source.Source
}

$RunArguments = @('--limit', "$Limit", '--concurrency', "$Concurrency")
if ($PSBoundParameters.ContainsKey('MemberId')) { $RunArguments += @('--member', "$MemberId") }
if ($InputFile) { $RunArguments += @('--input-file', $InputFile) }
if ($AnswersFile) { $RunArguments += @('--answers-file', $AnswersFile) }
if ($DatasetRoot) { $RunArguments += @('--dataset-root', $DatasetRoot) }
if ($ModelOverride) { $RunArguments += @('--model', $ModelOverride) }
if ($SkipPull) { $RunArguments += '--skip-pull' }
if ($UseModelScope) { $RunArguments += '--use-modelscope' }

$env:PYTHONUTF8 = '1'
& $Python (Join-Path $PSScriptRoot 'local_teammate_run.py') @RunArguments
exit $LASTEXITCODE
