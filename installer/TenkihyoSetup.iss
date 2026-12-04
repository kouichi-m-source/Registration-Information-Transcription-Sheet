#define MyAppName "転記表作成アプリ"
#ifndef MyAppVersion
  #define MyAppVersion "0.2.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\TenkihyoApp"
#endif

[Setup]
AppId={{B3E5F6A2-6C1D-4B8E-9C7A-2F0D5E1A9C31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\TenkihyoApp
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ChangesAssociations=yes
OutputDir=..\out
OutputBaseFilename=TenkihyoSetup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "デスクトップにアイコンを作る"; GroupDescription: "追加のアイコン:"

[Files]
; 辞書や作業データ(data フォルダ)は、このインストーラーでは作らず・消さない(入れ直しても残る)
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; 拡張子 .chiban のアイコン。地番変遷図作成アプリと同じ場所・同じファイルを共有する(どちらを消しても残る)
Source: "..\assets\chiban-file.ico"; DestDir: "{userappdata}\ChibanCommon"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tenkihyo_app.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tenkihyo_app.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Tasks: desktopicon

[Registry]
; .chiban のアイコン(既定のアプリは設定しない。「プログラムから開く」で選ぶ)
Root: HKCU; Subkey: "Software\Classes\.chiban\DefaultIcon"; ValueType: string; ValueData: "{userappdata}\ChibanCommon\chiban-file.ico"
; 「プログラムから開く」の候補に出す
Root: HKCU; Subkey: "Software\Classes\.chiban\OpenWithProgids"; ValueType: string; ValueName: "Tenkihyo.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\Tenkihyo.File"; ValueType: string; ValueData: "地番データ(転記表作成アプリで開く)"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Tenkihyo.File\DefaultIcon"; ValueType: string; ValueData: "{userappdata}\ChibanCommon\chiban-file.ico"
Root: HKCU; Subkey: "Software\Classes\Tenkihyo.File\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#MyAppName}"
Root: HKCU; Subkey: "Software\Classes\Tenkihyo.File\shell\open\command"; ValueType: string; ValueData: """{app}\python\pythonw.exe"" ""{app}\tenkihyo_app.pyw"" ""%1"""

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tenkihyo_app.pyw"""; WorkingDir: "{app}"; Description: "転記表作成アプリを起動する"; Flags: nowait postinstall skipifsilent
