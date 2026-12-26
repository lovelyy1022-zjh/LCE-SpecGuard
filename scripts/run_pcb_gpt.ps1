# Local Windows launcher. A plan needs no key. Sending requires a stage-specific count.
[CmdletBinding()]
param(
    [ValidateSet("Probe","Compare","Missing")][string]$Stage="Probe",
    [int]$SendRequests=0,
    [string]$ReuseProbe,
    [ValidateRange(16,1024)][int]$Limit=128
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$folder = Join-Path $root 'artifacts\gpt-local'
$file = Join-Path $folder 'config.json'
$runner = Join-Path $root '09_agent\graph09\gpt_probe.py'
if ($Stage -eq 'Compare') {
    if (!$ReuseProbe) { throw 'Supply -ReuseProbe with the completed two-question folder.' }
    $pairs = 24
    $requests = 46
} elseif ($Stage -eq 'Missing') {
    $pairs = 12
    $requests = 24
} else {
    $pairs = 1
    $requests = 2
}
if ($ReuseProbe -and $Stage -ne 'Compare') { throw 'A probe can only be used by Compare.' }
if ($SendRequests -ne 0 -and $SendRequests -ne $requests) {
    throw 'Explicit request count does not match the selected stage.'
}
$cli = @('-B','-X','utf8',$runner,'--pairs',"$pairs",'--limit',"$Limit")
if ($Stage -eq 'Missing') { $cli += @('--suite','missing') }
if ($ReuseProbe) { $cli += @('--reuse-probe',$ReuseProbe) }
if (Test-Path -LiteralPath $file -PathType Leaf) {
    foreach ($part in @((Split-Path $folder -Parent), $folder, $file)) {
        if ([IO.File]::GetAttributes($part) -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Linked configuration rejected.'
        }
    }
    $cfg = [IO.File]::ReadAllText($file) | ConvertFrom-Json
    if ($cfg.schemaVersion -ne 1 -or $cfg.baseUrl -isnot [string] -or $cfg.model -isnot [string] -or
        $cfg.baseUrl -notmatch '\Ahttps://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*\z' -or
        $cfg.model -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9._/:-]{0,95}\z') {
        throw 'Invalid local configuration.'
    }
    $cli += @('--base',$cfg.baseUrl,'--model',$cfg.model)
} elseif ($SendRequests -or $ReuseProbe) {
    throw 'No local configuration. Run configure_pcb_gpt.cmd first.'
}
if (!$SendRequests) {
    & python @cli
    exit $LASTEXITCODE
}
# Decrypt only after the user has requested a paid run. Bind the URL and model.
Add-Type -AssemblyName System.Security
$entropy = [Text.Encoding]::UTF8.GetBytes($cfg.baseUrl + [char]10 + $cfg.model)
$clear = [Security.Cryptography.ProtectedData]::Unprotect(
    [Convert]::FromBase64String($cfg.apiKeyDpapi), $entropy, [Security.Cryptography.DataProtectionScope]::CurrentUser)
$prior = $env:LCE_GPT_API_KEY
try {
    $env:LCE_GPT_API_KEY = [Text.Encoding]::UTF8.GetString($clear)
    $out = Join-Path $folder ($Stage + '-' + [Guid]::NewGuid().ToString('N'))
    $cli += @('--send','--cap',"$requests",'--out',$out)
    Write-Output "Local output $out"
    & python @cli
    $code = $LASTEXITCODE
} finally {
    [Array]::Clear($clear,0,$clear.Length)
    $env:LCE_GPT_API_KEY = $prior
}
exit $code
