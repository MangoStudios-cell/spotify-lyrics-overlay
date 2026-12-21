' Silent launcher for Spotify Lyrics Overlay (no console window).
' Double-click this file, or use the Desktop shortcut.
Option Explicit
Dim fso, shell, here, pythonw, mainpy
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

here = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = here & "\.venv\Scripts\pythonw.exe"
mainpy = here & "\main.py"

If Not fso.FileExists(pythonw) Then
    MsgBox "The Python environment for Spotify Lyrics Overlay was not found." & vbCrLf & vbCrLf & _
           "Open a terminal in:" & vbCrLf & here & vbCrLf & vbCrLf & _
           "and run:" & vbCrLf & _
           "  python -m venv .venv" & vbCrLf & _
           "  .venv\Scripts\pip install -r requirements.txt", _
           vbCritical, "Spotify Lyrics Overlay"
    WScript.Quit 1
End If

shell.CurrentDirectory = here
shell.Run """" & pythonw & """ """ & mainpy & """", 0, False
