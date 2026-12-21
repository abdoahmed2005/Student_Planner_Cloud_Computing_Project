# ---------------------------------------------------------------------------
# StudyHub - run the EC2 verification checklist from your workstation
#
#   .\scripts\ec2-verify.ps1
#   .\scripts\ec2-verify.ps1 -SendTestEmailTo you@example.com
#   .\scripts\ec2-verify.ps1 -WithRestore
#
# What it does
#   1. checks that TCP 22 answers on the instance
#   2. makes a private copy of the .pem with an ACL OpenSSH accepts
#   3. uploads scripts/ec2-verify.sh in one SSH session and runs it
#   4. saves the whole transcript to evidence\ec2-verify-<UTC>.log
#   5. copies any aws-cli-*.txt evidence files back from the instance
#
# Read-only by default. -SendTestEmailTo sends one real email; -WithRestore
# runs the backup/restore drill against the scratch database only.
# ---------------------------------------------------------------------------
[CmdletBinding()]
param(
    [string]$InstanceHost = '44.196.208.78',
    [string]$SshUser      = 'ec2-user',
    [string]$KeyPath      = (Join-Path $PSScriptRoot '..\StudyHub-Key.pem'),
    [string]$OutDir       = (Join-Path $PSScriptRoot '..\evidence'),
    [string]$SendTestEmailTo,
    [switch]$WithRestore
)

$ErrorActionPreference = 'Stop'

function Write-Step { param($Text) Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-Ok   { param($Text) Write-Host "   $Text" -ForegroundColor Green }
function Write-Warn { param($Text) Write-Host "   $Text" -ForegroundColor Yellow }

function Test-Port {
    param([string]$Target, [int]$Port, [int]$TimeoutMs = 8000)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($Target, $Port)
        if (-not $task.Wait($TimeoutMs)) { return $false }
        return $client.Connected
    } catch { return $false } finally { $client.Dispose() }
}

Write-Step "Preflight"
if (-not (Test-Path -LiteralPath $KeyPath)) {
    throw "SSH key not found: $KeyPath (pass -KeyPath 'C:\path\to\StudyHub-Key.pem')"
}
$KeyPath = (Resolve-Path -LiteralPath $KeyPath).Path
Write-Ok "key: $KeyPath"

if (-not (Test-Port -Target $InstanceHost -Port 22)) {
    Write-Warn "TCP 22 did not answer on $InstanceHost."
    Write-Warn "Check, in the AWS console: instance state = running, Elastic IP still associated,"
    Write-Warn "security group allows inbound 22 from your current IP, and your network allows outbound SSH."
    exit 1
}
Write-Ok "TCP 22 reachable on $InstanceHost"

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) { throw 'ssh.exe not found in PATH.' }
if (-not (Get-Command scp -ErrorAction SilentlyContinue)) { throw 'scp.exe not found in PATH.' }

Write-Step "Preparing key with private permissions"
$keyDir = Join-Path $env:TEMP 'studyhub-ssh-verify'
New-Item -ItemType Directory -Path $keyDir -Force | Out-Null
$keyCopy = Join-Path $keyDir 'studyhub-key.pem'
Copy-Item -LiteralPath $KeyPath -Destination $keyCopy -Force
& icacls.exe $keyCopy /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null
Write-Ok "temporary key: $keyCopy"

Write-Step "Encoding remote script"
$remoteScript = Join-Path $PSScriptRoot 'ec2-verify.sh'
if (-not (Test-Path -LiteralPath $remoteScript)) { throw "Missing $remoteScript" }
$body = [System.IO.File]::ReadAllText($remoteScript) -replace "`r`n", "`n"
$payload = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($body))
$remoteArgs = @()
if ($WithRestore) { $remoteArgs += '--restore' }
if ($SendTestEmailTo) { $remoteArgs += "--send-to $SendTestEmailTo" }
$remoteCommand = "echo '$payload' | base64 -d | bash -s -- $($remoteArgs -join ' ')"
Write-Ok "$([math]::Round($body.Length / 1024, 1)) KB script, $($remoteArgs.Count) option(s)"

New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$log = Join-Path $OutDir "ec2-verify-$stamp.log"

$sshArgs = @(
    '-i', $keyCopy,
    '-o', 'StrictHostKeyChecking=accept-new',
    '-o', 'ConnectTimeout=20',
    '-o', 'ServerAliveInterval=15',
    '-o', 'ServerAliveCountMax=4',
    "$SshUser@$InstanceHost",
    $remoteCommand
)

Write-Step "Running verification on the instance (transcript: $log)"
$exitCode = 0
try {
    & ssh @sshArgs 2>&1 | Tee-Object -FilePath $log
    $exitCode = $LASTEXITCODE
} catch {
    Write-Warn $_.Exception.Message
    $exitCode = 1
}
# PowerShell 5.1's Tee-Object writes UTF-16; rewrite the transcript as UTF-8.
if (Test-Path -LiteralPath $log) {
    Get-Content -LiteralPath $log | Out-File -LiteralPath $log -Encoding utf8
}

Write-Step "Copying AWS CLI evidence back"
$evidenceDir = Join-Path $OutDir 'aws-cli'
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
try {
    & scp -i $keyCopy -o StrictHostKeyChecking=accept-new `
        "${SshUser}@${InstanceHost}:~/aws-cli-evidence/aws-cli-*.txt" $evidenceDir 2>&1 |
        Tee-Object -FilePath (Join-Path $OutDir "scp-$stamp.log")
} catch {
    Write-Warn "scp failed: $($_.Exception.Message)"
} finally {
    Remove-Item -LiteralPath $keyDir -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Step "Result"
Write-Ok "transcript : $log"
Write-Ok "evidence   : $evidenceDir"
if ($exitCode -ne 0) {
    Write-Warn "ssh exited with code $exitCode - open the transcript above and check the failing step."
    exit $exitCode
}
Write-Ok 'done'
