' high_broadcast_launcher.vbs - hidden hourly High-method mesh reminder.
' installed layout: %USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\... - adjust if cloned elsewhere
Dim sh : Set sh = CreateObject("WScript.Shell")
Dim home : home = sh.ExpandEnvironmentStrings("%USERPROFILE%")
sh.CurrentDirectory = home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\delegation"
sh.Run "pythonw.exe """ & home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\brain-repo\12_cognitive_architecture\delegation\high_broadcast.py""", 0, True
