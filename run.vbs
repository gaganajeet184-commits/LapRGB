Option Explicit

Dim shell, fso
Dim folder, pythonw, script, builtExe

Set shell = CreateObject("Shell.Application")
Set fso = CreateObject("Scripting.FileSystemObject")

folder = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = "pythonw.exe"
script = folder & "\main.py"
builtExe = folder & "\dist\LapRGB.exe"

If fso.FileExists(builtExe) Then
    ' The EXE already has an administrator manifest. ShellExecute "runas"
    ' produces the single UAC prompt, then the app starts.
    shell.ShellExecute builtExe, "", folder, "runas", 1
    WScript.Quit 0
End If

If Not fso.FileExists(script) Then
    MsgBox "main.py was not found at:" & vbCrLf & script, _
           vbCritical, "LapRGB"
    WScript.Quit 1
End If

' Python source fallback: one UAC prompt, no console window.
shell.ShellExecute pythonw, """" & script & """", folder, "runas", 1
WScript.Quit 0
