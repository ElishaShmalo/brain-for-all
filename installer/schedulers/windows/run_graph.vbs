' Runs the brain graph's capture or build with no window at all: SW_HIDE at creation, and pythonw has no console.
' Task action: wscript.exe //B "%USERPROFILE%\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\brain_graph\bin\run_graph.vbs" capture   (or build, or fast)
' The run's exit code becomes the task's result, so a failed run shows in Task Scheduler instead of reading as 0.
' The creator's run_graph.vbs (the framework's docs/brain_for_all/windows_tasks), mapped to this brain's layout by
' installer/install.py, which writes it into local\runtime\brain_graph\bin: the brain folder under the home, the
' pythonw beside the Python the brain was installed with (that Python itself when there is none), and BRAIN_SLUG, the
' Claude Code project folder the capture reads, which the graph scripts would otherwise derive from the home folder.
Dim sh, fs, mode, home, py, pyw
Set sh = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
home = sh.ExpandEnvironmentStrings("%USERPROFILE%")
py = "{{PYTHON}}"
pyw = fs.BuildPath(fs.GetParentFolderName(py), "pythonw.exe")
If Not fs.FileExists(pyw) Then pyw = py
sh.Environment("PROCESS")("BRAIN_SLUG") = "{{BRAIN_SLUG}}"
mode = "capture"
If WScript.Arguments.Count > 0 Then mode = WScript.Arguments(0)
sh.CurrentDirectory = home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\brain_graph"
WScript.Quit sh.Run("""" & pyw & """ """ & home & "\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\local\runtime\brain_graph\bin\run_graph.py"" " & mode, 0, True)
