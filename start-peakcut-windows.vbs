Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c python -m studio.server", 0, False
WScript.Sleep 8000
sh.Run "http://127.0.0.1:8765"