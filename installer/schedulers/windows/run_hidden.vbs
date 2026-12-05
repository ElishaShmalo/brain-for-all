' run_hidden.vbs - the package's hidden launcher, for the scheduled jobs whose own launcher the framework does not
' ship (the math transport, the owner-prompt layers, the recall refresh, the slow probe, the recall keeper, the
' fleet kit's supervisor). Same pattern as the framework's
' launchers: 0 = SW_HIDE at process creation (no window, not even a flash); True = wait, so the task's IgnoreNew
' policy and its time limit see the real run.
'
'   wscript.exe //B //Nologo run_hidden.vbs /dir:"<folder>" [/log:"<file>"] [/off:"<flag file>"]
'                                           [/env:"NAME=value|NAME=value"] "<program>" ["<argument>" ...]
'
' /dir   working folder of the run
' /log   stdout and stderr appended here (through cmd /c), its folder made if missing
' /off   when this file exists the run is skipped (exit 0): the job's flag file, as on the Mac
' /env   variables set for the run, separated by '|' (a character no Windows path holds)
' The installer writes this file to <brain folder>\local\scheduler beside the task XML files.
Option Explicit
Dim sh, fs, named, args, i, cmd, envs, kv, p, logFile
Set sh = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
Set named = WScript.Arguments.Named
Set args = WScript.Arguments.Unnamed
If args.Count = 0 Then WScript.Quit 2

Sub MakeDirs(d)
    If d = "" Then Exit Sub
    If Not fs.FolderExists(d) Then
        MakeDirs fs.GetParentFolderName(d)
        fs.CreateFolder d
    End If
End Sub

If named.Exists("off") Then
    If fs.FileExists(named("off")) Then WScript.Quit 0
End If
If named.Exists("dir") Then sh.CurrentDirectory = named("dir")
If named.Exists("env") Then
    Set envs = sh.Environment("PROCESS")
    For Each kv In Split(named("env"), "|")
        p = InStr(kv, "=")
        If p > 1 Then envs(Left(kv, p - 1)) = Mid(kv, p + 1)
    Next
End If

cmd = """" & args(0) & """"
For i = 1 To args.Count - 1
    cmd = cmd & " """ & args(i) & """"
Next
If named.Exists("log") Then
    logFile = named("log")
    MakeDirs fs.GetParentFolderName(logFile)
    ' cmd /c strips the outer pair of quotes and runs the rest as written
    cmd = "cmd /c """ & cmd & " >> """ & logFile & """ 2>&1"""
End If
WScript.Quit sh.Run(cmd, 0, True)
