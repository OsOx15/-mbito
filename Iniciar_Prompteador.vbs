' Abre el Prompteador Claude Code sin consola (rutas relativas a esta carpeta)
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
carpeta = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(carpeta, "prompteador_claude.py")
sh.CurrentDirectory = carpeta
sh.Run "pythonw """ & script & """", 0, False
