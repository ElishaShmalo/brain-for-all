' hidden launcher (SW_HIDE at process creation; True = wait)
' installed layout: %USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\... - adjust if cloned elsewhere
Dim sh : Set sh = CreateObject("WScript.Shell")
Dim home : home = sh.ExpandEnvironmentStrings("%USERPROFILE%")
sh.CurrentDirectory = home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\resilience"
' powershell.exe by absolute path: a scheduled task inherits a PATH it does not
' control, so a bare name is resolvable to something else entirely.
sh.Run "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\resilience\run_backup.ps1""", 0, True
