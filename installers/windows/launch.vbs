' Lanzador del agente en Windows: usa el Python de LibreOffice sin abrir ventana.
' Uso: wscript launch.vbs [orden]   (orden: ejecutar, vincular, estado...)
Option Explicit
Dim sh, fso, app, prog, py, args, i, env
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
app = fso.GetParentFolderName(WScript.ScriptFullName)
On Error Resume Next
prog = sh.RegRead("HKLM\SOFTWARE\LibreOffice\UNO\InstallPath\")
If prog = "" Then prog = sh.RegRead("HKCU\SOFTWARE\LibreOffice\UNO\InstallPath\")
If prog = "" Then prog = sh.RegRead("HKLM\SOFTWARE\WOW6432Node\LibreOffice\UNO\InstallPath\")
On Error GoTo 0
If prog = "" Then prog = sh.ExpandEnvironmentStrings("%ProgramFiles%") & "\LibreOffice\program"
py = prog & "\python.exe"
If Not fso.FileExists(py) Then
  MsgBox "No se encontró LibreOffice 24.2 o superior. Instálalo y vuelve a intentarlo.", 16, "OfiAgente"
  WScript.Quit 1
End If
args = ""
For i = 0 To WScript.Arguments.Count - 1
  args = args & " """ & WScript.Arguments(i) & """"
Next
Set env = sh.Environment("Process")
env("PYTHONPATH") = app
env("OFIAGENTE_BUNDLE_DIR") = app
If InStr(args, "estado") > 0 Or InStr(args, "vincular") > 0 Then
  ' Órdenes interactivas: ventana visible para leer el resultado (también con lector de pantalla).
  sh.Run "cmd /k """"" & py & """ -m ofiagente_agent" & args & """", 1, False
Else
  sh.Run """" & py & """ -m ofiagente_agent" & args, 0, False
End If
