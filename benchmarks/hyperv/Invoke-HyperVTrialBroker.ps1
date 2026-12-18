[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SessionPath,
    [Parameter(Mandatory)][string]$TrustedIso,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$TrustedSha256,
    [ValidateRange(1, 60)][int]$MaxTrials = 8,
    [ValidateRange(1, 30)][int]$MaxMinutes = 15
)
$ErrorActionPreference = 'Stop'
$session = Get-Item -LiteralPath $SessionPath
if (!$session.PSIsContainer -or ($session.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'The trial staging directory must be an ordinary directory.'
}
$root = $session.FullName
$worker = Join-Path $PSScriptRoot 'Invoke-HyperVTrustedProbe.ps1'
$status = Join-Path $root 'broker.log'
function Get-ApprovedMedia([string]$Prefix, [DateTime]$Deadline) {
    $check = "$Prefix.sha256"
    while (!(Test-Path -LiteralPath $check) -and [DateTime]::UtcNow -lt $Deadline) {
        if (Test-Path -LiteralPath (Join-Path $root 'stop')) { return }
        Start-Sleep -Milliseconds 500
    }
    if (!(Test-Path -LiteralPath $check)) { return }
    $checksum = Get-Item -LiteralPath $check
    $iso = Get-Item -LiteralPath "$Prefix.iso"
    foreach ($file in $checksum, $iso) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected link in staging.' }
    }
    if ($checksum.Length -gt 70 -or $iso.Length -gt 192MB) { throw 'Oversized submission.' }
    $hash = (Get-Content -Raw -LiteralPath $check).Trim()
    if ($hash -notmatch '^[0-9a-f]{64}$') { throw 'Invalid ISO hash.' }
    @{ Path = $iso.FullName; Hash = $hash }
}
try {
    $deadline = [DateTime]::UtcNow.AddMinutes($MaxMinutes)
    $media = @{Path = $TrustedIso; Hash = $TrustedSha256}
    $passed = $false
    foreach ($index in 1..3) {
        $proofName = "proof-$index.log"
        try {
            & $worker -BootIso $media.Path -ExpectedSha256 $media.Hash -ReportPath (Join-Path $root $proofName)
            Copy-Item -LiteralPath (Join-Path $root $proofName) -Destination (Join-Path $root 'proof.log')
            $passed = $true
            break
        } catch {
            "PROOF_$($index)_FAILED: $($_.Exception.Message)" | Add-Content -LiteralPath $status
            if ($index -eq 3) { throw }
            $media = Get-ApprovedMedia (Join-Path $root "proof-$($index + 1)") $deadline
            if (!$media) { return }
        }
    }
    if (!$passed) { return }
    'VERIFIED_PROOF' | Add-Content -LiteralPath $status

    foreach ($index in 1..$MaxTrials) {
        $prefix = Join-Path $root "trial-$index"
        $media = Get-ApprovedMedia $prefix $deadline
        if (!$media) { return }
        try {
            & $worker -BootIso $media.Path -ExpectedSha256 $media.Hash -ReportPath "$prefix.log" -ExpectedMarker 'ISOLATION: trial complete'
            'COMPLETE' | Set-Content -LiteralPath "$prefix.state" -Encoding ASCII
        } catch {
            "FAILED: $($_.Exception.Message)" | Set-Content -LiteralPath "$prefix.state" -Encoding UTF8
            throw
        }
    }
} catch {
    "FAILED: $($_.Exception.Message)" | Add-Content -LiteralPath $status
    exit 2
} finally {
    'EXITED' | Add-Content -LiteralPath $status
}
