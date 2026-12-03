' launch_compute_governor.vbs - start the compute governor with NO window, not even a flash.
' installed layout: %USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\framework-tree\... - adjust if cloned elsewhere
Dim sh : Set sh = CreateObject("WScript.Shell")
Dim home : home = sh.ExpandEnvironmentStrings("%USERPROFILE%")
sh.CurrentDirectory = home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\framework-tree\governor"
sh.Run "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\framework-tree\governor\compute_governor.ps1""", 0, True
