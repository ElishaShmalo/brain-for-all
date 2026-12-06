# governor_alive_check.ps1 - watchdog for the watchdog (runs every 30 min, hidden).
# If the governor loop is dead or its heartbeat is stale, relaunch it via the SW_HIDE VBS.
# Deliberately minimal: one read, one liveness check, at most one relaunch. It stops only a wedged governor: a process
# whose command line shows it runs compute_governor.ps1 while its heartbeat is over 10 minutes old (6 Dec 2026, the
# owner's yes, Q107 of the sweep; before, a wedged governor was never replaced, because the relaunched one exits while
# the old pid runs the script).

$ErrorActionPreference = 'SilentlyContinue'
$StateDir  = "$env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\compute"
$StateFile = Join-Path $StateDir 'compute_state.json'
$PidFile   = Join-Path $StateDir 'governor.pid'
$LogFile   = Join-Path $StateDir 'governor.log'
$Launcher  = "$env:USERPROFILE\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\compute_governor\launch_compute_governor.vbs"

function Log([string]$m) {
    Add-Content -Path $LogFile -Value ("{0}  [alive-check] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8
}

$fresh = $false
$age = -1
if (Test-Path $StateFile) {
    $age = ((Get-Date) - (Get-Item $StateFile).LastWriteTime).TotalSeconds
    if ($age -lt 180) { $fresh = $true }
}

$alive = $false
if (Test-Path $PidFile) {
    $gpid = [int](Get-Content $PidFile | Select-Object -First 1)
    if ($gpid) {
        # the pid must still be running the governor script, not any PowerShell that reused the pid
        # (when the command line cannot be read, the old process-name test decides, as before)
        $p = $null; $known = $true
        try { $p = Get-CimInstance Win32_Process -Filter "ProcessId=$gpid" -ErrorAction Stop } catch { $known = $false }
        if ($known -and $p -and [string]::IsNullOrEmpty($p.CommandLine)) { $known = $false }
        if ($known) {
            $alive = [bool]($p -and $p.Name -match 'powershell' -and $p.CommandLine -match '-File\s+"?([^"]*[\\/])?compute_governor\.ps1')
        } else {
            $gp = Get-Process -Id $gpid -ErrorAction SilentlyContinue
            $alive = [bool]($gp -and $gp.ProcessName -match 'powershell')
        }
    }
}

if ($fresh -and $alive) { return }

# alive but wedged: stop it, so the relaunch below can start a governor that runs
if ($alive -and $known -and $age -gt 600) {
    Log ("governor pid {0} alive but its heartbeat is {1:N0} s old; stopping it" -f $gpid, $age)
    Stop-Process -Id $gpid -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}

Log ("governor unhealthy (fresh={0} alive={1}); relaunching" -f $fresh, $alive)
Start-Process -FilePath 'wscript.exe' -ArgumentList @('//B', $Launcher) -WindowStyle Hidden
