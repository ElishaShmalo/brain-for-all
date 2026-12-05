' launch_alive_check.vbs - run the governor alive-check with NO window (SW_HIDE), wait for exit
' installed layout: %USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\compute_governor (the one governor tree) - adjust if cloned elsewhere
Dim sh : Set sh = CreateObject("WScript.Shell")
Dim home : home = sh.ExpandEnvironmentStrings("%USERPROFILE%")
sh.CurrentDirectory = home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\compute_governor"
sh.Run """C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\compute_governor\governor_alive_check.ps1""", 0, True
