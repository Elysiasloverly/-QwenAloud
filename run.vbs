Set objShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")

scriptPath = objFSO.GetParentFolderName(WScript.ScriptFullName) & "\tts_reader.py"
pythonPath = "C:\Users\Elysia\AppData\Local\Programs\Python\Python310\pythonw.exe"

If Not objFSO.FileExists(pythonPath) Then
    MsgBox "Python not found:" & vbCrLf & pythonPath & vbCrLf & "Edit run.vbs to fix the path.", 16, "Error"
    WScript.Quit 1
End If

If Not objFSO.FileExists(scriptPath) Then
    MsgBox "Script not found: " & scriptPath, 16, "Error"
    WScript.Quit 1
End If

Q = Chr(34)
cmd = Q & pythonPath & Q & " " & Q & scriptPath & Q
returnCode = objShell.Run(cmd, 0, False)

If returnCode <> 0 Then
    MsgBox "Launch failed (code " & returnCode & ")", 16, "Error"
End If
