# Boot trusted diagnostics in a new diskless VM and collect its serial report.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BootIso,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedSha256,
    [Parameter(Mandatory)][string]$ReportPath,
    [string]$ExpectedMarker = 'ISOLATION: trusted probe complete'
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $ReportPath) { throw 'Report path already exists.' }
$image = (Resolve-Path -LiteralPath $BootIso).Path
if ((Get-FileHash -LiteralPath $image).Hash -ne $ExpectedSha256) { throw 'Boot ISO checksum mismatch.' }
Import-Module Hyper-V
$id = [Guid]::NewGuid().ToString('N')
$name = 'IsolationTrustedProbe-' + $id
$serial = [IO.Pipes.NamedPipeClientStream]::new(
    '.', $name, [IO.Pipes.PipeDirection]::In, [IO.Pipes.PipeOptions]::Asynchronous)
$bytes = [IO.MemoryStream]::new()
$vm = $null
try {
    $vm = New-VM -Name $name -Generation 1 -MemoryStartupBytes 512MB -NoVHD
    Set-VM -VM $vm -ProcessorCount 1 -StaticMemory -AutomaticCheckpointsEnabled $false -CheckpointType Disabled
    Get-VMNetworkAdapter -VM $vm | Remove-VMNetworkAdapter
    Get-VMIntegrationService -VM $vm | ForEach-Object {
        Disable-VMIntegrationService -VMName $vm.Name -Name $_.Name
    }
    if ((Get-VMNetworkAdapter -VM $vm) -or (Get-VMHardDiskDrive -VM $vm)) {
        throw 'Unexpected virtual NIC or writable disk.'
    }
    Set-VMBios -VM $vm -StartupOrder CD,IDE,LegacyNetworkAdapter,Floppy
    $dvd = Get-VMDvdDrive -VM $vm
    if ($dvd) { Set-VMDvdDrive -VMDvdDrive $dvd -Path $image }
    else { Add-VMDvdDrive -VM $vm -Path $image }
    Set-VMComPort -VM $vm -Number 1 -Path "\\.\pipe\$name"
    Start-VM -VM $vm
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    $serial.Connect(6000)
    $buffer = [byte[]]::new(2048)
    while ([DateTime]::UtcNow -lt $deadline -and $bytes.Length -lt 32KB) {
        $job = $serial.ReadAsync($buffer, 0, $buffer.Length)
        $remaining = [int][Math]::Max(1, ($deadline - [DateTime]::UtcNow).TotalMilliseconds)
        if (!$job.Wait($remaining) -or $job.Result -eq 0) { break }
        $bytes.Write($buffer, 0, $job.Result)
        if ([Text.Encoding]::ASCII.GetString($bytes.ToArray()).Contains("$ExpectedMarker`r`n")) { break }
    }
} finally {
    $serial.Dispose()
    $text = [Text.Encoding]::ASCII.GetString($bytes.ToArray())
    $bytes.Dispose()
    try {
        if ($vm) {
            $current = Get-VM -Id $vm.Id -ErrorAction SilentlyContinue
            if ($current -and $current.State -ne 'Off') {
                try {
                    Stop-VM -VM $current -TurnOff -Force
                } catch {
                    # The guest may have powered off after emitting its final marker.
                    $until = [DateTime]::UtcNow.AddSeconds(5)
                    do {
                        $current = Get-VM -Id $vm.Id -ErrorAction SilentlyContinue
                        if (!$current -or $current.State -eq 'Off') { break }
                        Start-Sleep -Milliseconds 200
                    } while ([DateTime]::UtcNow -lt $until)
                    if ($current -and $current.State -ne 'Off') { throw }
                }
            }
            if ($current) { Remove-VM -VM $current -Force }
        }
    } finally {
        $file = [IO.File]::Open($ReportPath, [IO.FileMode]::CreateNew)
        try {
            $writer = [IO.StreamWriter]::new($file)
            try { $writer.Write($text) } finally { $writer.Dispose() }
        } finally { $file.Dispose() }
    }
}
if (!$text.Contains($ExpectedMarker)) { throw 'Expected guest completion marker did not arrive.' }
