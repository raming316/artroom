' Starts the artroom server hidden (log: log\server.log). Called by the start .bat.
' Python: .venv\Scripts\python.exe (made by install.bat). Falls back to "python" on PATH.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
If Not fso.FolderExists(here & "\log") Then fso.CreateFolder(here & "\log")
py = here & "\.venv\Scripts\python.exe"
If Not fso.FileExists(py) Then py = "python"
cmd = "cmd /c """"" & py & """ -I """ & here & "\server.py"" >> """ & here & "\log\server.log"" 2>&1"""
sh.CurrentDirectory = here
sh.Run cmd, 0, False

