Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
bat = dir & "\launch_owlmanager76.bat"
exe = dir & "\OwlManager76.exe"
If fso.FileExists(exe) Then
    sh.Run """" & exe & """", 1, False
ElseIf fso.FileExists(dir & "\.venv\Scripts\pythonw.exe") Then
    sh.Run """" & dir & "\.venv\Scripts\pythonw.exe"" """ & dir & "\main.py""", 0, False
Else
    sh.Run """" & bat & """", 1, False
End If
