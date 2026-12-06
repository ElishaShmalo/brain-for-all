' hook_reaper launcher - 0 = SW_HIDE (never visible), True = wait
' the script path is single-quoted for PowerShell: a profile folder with a space split it
Dim sh : Set sh = CreateObject("WScript.Shell")
sh.Run "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command ""python -s '%USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\dreaming\hook_reaper.py'""", 0, True
