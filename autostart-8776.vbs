' Start the original workroom's publication server (8776) hidden at Windows logon.
' Called by a shortcut in the Startup folder. Logs go to data\local-services\publication-8776.log.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
sh.Run "cmd /c """"" & dir & "\.venv\Scripts\python.exe"" -X utf8 -m hotpost.publication_server --port 8776 >> """ & dir & "\data\local-services\publication-8776.log"" 2>&1""", 0, False
