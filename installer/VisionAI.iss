; Saturn — Instalador nativo para Windows 10/11 (Inno Setup 6)
; Instalación por usuario (%LOCALAPPDATA%\Saturn) sin requerir UAC/administrador.

#define MyAppName "Saturn"
#define MyAppVersion "3.1.0"
#define MyAppPublisher "Angel Acosta — Saturn"
#define MyAppURL "https://github.com/AngelAcosta09/visionai-studio-3"
#define MyAppExeName "Saturn.exe"

[Setup]
AppId={{8D7E4A6F-5B21-4D8C-9F3A-2C6E1A94B703}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Saturn
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Saturn-Setup
SetupIconFile=..\src\visionai\gui_web\web\assets\visionai.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"

[Files]
; Ejecutable lanzador nativo con el icono oficial de Saturn
Source: "..\dist\bin\Saturn.exe"; DestDir: "{app}"; Flags: ignoreversion
; Archivos raíz del proyecto
Source: "..\launcher.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\VisionAI_Studio.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README_es.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\SECURITY.md"; DestDir: "{app}"; Flags: ignoreversion
; Licencias de componentes de terceros (incluye rf-glass MIT)
Source: "..\THIRD_PARTY_LICENSES\*"; DestDir: "{app}\THIRD_PARTY_LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs
; Asistente de configuración y dependencias base
Source: "setup_env.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "requirements-base.txt"; DestDir: "{app}\installer"; Flags: ignoreversion
; Código fuente completo + interfaz web + temas + iconos (excluyendo cachés)
Source: "..\src\*"; DestDir: "{app}\src"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc,*.pyo"
; Extensión nativa compilada en Rust (PyO3 + Rayon + rf-glass GPU) para Windows x64 + Python 3.12
Source: "..\dist\wheels\visionai_rust-*.whl"; DestDir: "{app}\wheels"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "Abrir Saturn"
Name: "{group}\Reparar entorno Saturn"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--setup"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "Reinstalar o reparar el entorno Python/GPU"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; Comment: "Abrir Saturn"

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--setup"; Description: "Configurar entorno automático y abrir {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\wheels"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\installer"
Type: filesandordirs; Name: "{app}\THIRD_PARTY_LICENSES"
