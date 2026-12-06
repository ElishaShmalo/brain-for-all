# uninstall_compute_governor.ps1 - remove the governor cleanly (tasks, loop, no orphans).
# State/ledger files in $env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\compute are kept as the audit record.

$ErrorActionPreference = 'SilentlyContinue'

foreach ($t in 'ComputeGovernor', 'ComputeGovernorAliveCheck') {
    Unregister-ScheduledTask -TaskName $t -Confirm:$false
    "unregistered $t"
}

$gpid = Get-Content $env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\compute\governor.pid -ErrorAction SilentlyContinue | Select-Object -First 1
if ($gpid) {
    # stop it only while that pid still runs the governor script; a recycled pid may be the user's own shell
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$gpid" -ErrorAction SilentlyContinue
    if ($p -and $p.Name -match 'powershell' -and "$($p.CommandLine)" -match '-File\s+"?([^"]*[\\/])?compute_governor\.ps1') { Stop-Process -Id $gpid -Force -Confirm:$false; "stopped loop pid $gpid" }
}

# lift any Idle-escalated AI processes back to BelowNormal so nothing stays orphaned
foreach ($p in (Get-Process | Where-Object { @('python','pythonw','node','codex','claude','uv','julia','Rscript','deno','rg','grep') -contains $_.ProcessName })) {
    try { if ("$($p.PriorityClass)" -eq 'Idle') { $p.PriorityClass = 'BelowNormal'; "lifted $($p.Id) $($p.ProcessName)" } } catch {}
}

# retire the state file so compute_sense never nags sessions about a deliberate uninstall
$retired = @{ ts = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); host = $env:COMPUTERNAME; status = 'retired';
              reasons = @(); note = 'governor uninstalled deliberately; reinstall via install_compute_governor.ps1' } | ConvertTo-Json
# no BOM (Set-Content -Encoding UTF8 writes one on 5.1): plain json.load readers fail on it, as the governor's own writer notes
[IO.File]::WriteAllText("$env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\compute\compute_state.json", $retired, (New-Object Text.UTF8Encoding $false))
"uninstalled (state retired; ledger kept in $env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\compute)"
