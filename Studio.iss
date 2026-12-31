#define VersionFile FileOpen("src\version.txt")
#define Version Trim(FileRead(VersionFile))
#expr FileClose(VersionFile)
[Setup]
; The ID and mutex keep their original values so setup updates existing 2.0 installations.
AppId=XyncStudioImage
AppName=Xync Upscale
AppVersion={#Version}
AppPublisher=dexterR35
AppPublisherURL=https://github.com/dexterR35/xync-image-upscale
VersionInfoVersion={#Version}
DefaultDirName={code:InstallFolder}
DefaultGroupName=Xync Upscale
UsePreviousGroup=no
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0
WizardStyle=modern
SetupIconFile=src\logo.ico
WizardSmallImageFile=src\setup\logo-55.bmp,src\setup\logo-110.bmp,src\setup\logo-138.bmp
OutputDir=dist
OutputBaseFilename=Xync-Upscale-Setup-x64
Compression=lzma2
SolidCompression=yes
AppMutex=Local\XyncStudioPreview2
UninstallDisplayIcon={app}\app\Xync Upscale.exe
DisableWelcomePage=no
WizardSizePercent=115
SetupLogging=yes
[InstallDelete]
Type: files; Name: "{app}\app\Xync Studio.exe"
Type: files; Name: "{autodesktop}\Xync Studio.lnk"
Type: files; Name: "{autoprograms}\Xync Studio\Xync Studio.lnk"
Type: dirifempty; Name: "{autoprograms}\Xync Studio"
[Files]
Source: "src\Xync Upscale.exe"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\*.dll"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "build\python\*"; DestDir: "{app}\runtime"; Flags: ignoreversion
Source: "src\*.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\*.txt"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\LICENSE"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\models.json"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\packages.json"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "src\web\*"; DestDir: "{app}\app\web"; Flags: ignoreversion
[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\app\.runtime"
[Icons]
Name: "{group}\Xync Upscale"; Filename: "{app}\app\Xync Upscale.exe"
Name: "{autodesktop}\Xync Upscale"; Filename: "{app}\app\Xync Upscale.exe"
[Run]
Filename: "{app}\app\Xync Upscale.exe"; Description: "Open Xync Upscale"; Flags: postinstall nowait skipifsilent; Check: CanLaunch
[Code]
var
  ModelsPage: TInputDirWizardPage;
  SourcePage: TInputOptionWizardPage;
  SystemPage: TOutputMsgWizardPage;
  Passed, Configured, Paused, Started: Boolean;

function OpenProcess(Access: Cardinal; Inherit: Boolean; Pid: Integer): Integer;
external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: Integer; Milliseconds: Cardinal): Cardinal;
external 'WaitForSingleObject@kernel32.dll stdcall';
function GetExitCodeProcess(Handle: Integer; var Code: Integer): Boolean;
external 'GetExitCodeProcess@kernel32.dll stdcall';
function TerminateProcess(Handle: Integer; Code: Cardinal): Boolean;
external 'TerminateProcess@kernel32.dll stdcall';
function CloseHandle(Handle: Integer): Boolean;
external 'CloseHandle@kernel32.dll stdcall';

{ The app starts setup with /UPDATE=1 and the process IDs of its window and server. }
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function WaitForExit(Param: String): Boolean;
var
  Handle: Integer;
begin
  Result := True;
  Handle := OpenProcess($100000, False, StrToIntDef(ExpandConstant('{param:' + Param + '|0}'), 0));
  if Handle <> 0 then begin
    Result := WaitForSingleObject(Handle, 120000) = 0;
    CloseHandle(Handle);
  end;
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if IsUpdate then begin
    Result := WaitForExit('APPPID') and WaitForExit('WORKERPID');
    if not Result then
      SuppressibleMsgBox('Xync Upscale is still running. Close it and update again.', mbError, MB_OK, IDOK);
  end;
end;

procedure OpenApp;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{app}\app\Xync Upscale.exe'), '', ExpandConstant('{app}\app'), SW_SHOWNORMAL, ewNoWait, Code);
end;

function InstallFolder(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\Programs\Xync Upscale');
end;

procedure InitializeWizard;
var
  Code: Integer;
  Report: AnsiString;
  Details: String;
begin
  ExtractTemporaryFile('Xync Upscale.exe');
  ExtractTemporaryFile('Microsoft.Web.WebView2.Core.dll');
  ExtractTemporaryFile('Microsoft.Web.WebView2.WinForms.dll');
  ExtractTemporaryFile('WebView2Loader.dll');
  Passed := Exec(ExpandConstant('{tmp}\Xync Upscale.exe'), '--preflight', ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if LoadStringFromFile(ExpandConstant('{tmp}\system-check.txt'), Report) then
    Details := String(Report)
  else begin
    Passed := False;
    Details := 'Check Microsoft .NET Framework 4.8 and your graphics driver.';
  end;
  Log(Details);
  if Passed then
    Details := Details + #13#10 + 'Ready to install. Setup downloads Python packages with CUDA libraries (2.3 GB).' + #13#10 +
      'Setup tests GPU calculations after installation.'
  else
    Details := Details + #13#10 + 'Resolve the requirements above and restart setup.';
  SystemPage := CreateOutputMsgPage(wpWelcome, 'System check', 'Graphics card and Windows components', Details);
  SourcePage := CreateInputOptionPage(wpSelectDir, 'Image models',
    'Choose when to get the image models',
    'Xync needs 8.9 GB of image models. They are free to download and need no account.', True, False);
  SourcePage.Add('Download them in Xync after installation');
  SourcePage.Add('Import them from a previous installation');
  ModelsPage := CreateInputDirPage(SourcePage.ID, 'Import image models',
    'Choose your previous Xync or models folder',
    'Only files matching the expected size and SHA-256 checksum are imported.', False, '');
  ModelsPage.Add('Source folder');
  ModelsPage.Values[0] := ExpandConstant('{param:MODELS|}');
  if ModelsPage.Values[0] <> '' then SourcePage.SelectedValueIndex := 1
  else SourcePage.SelectedValueIndex := 0;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = ModelsPage.ID) and (SourcePage.SelectedValueIndex = 0);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = SystemPage.ID) and not Passed then begin
    SuppressibleMsgBox('This PC did not pass the system check. Review the requirements above.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  FreeMB, TotalMB: Cardinal;
  Needed: Cardinal;
begin
  Result := '';
  if not Passed then Result := 'The graphics or Windows component check failed.'
  else begin
    Needed := 6900;
    if FileExists(ExpandConstant('{app}\runtime\.packages\torch.txt')) then Needed := 1100;
    if not FileExists(ExpandConstant('{app}\models\diffusion_models\kandinsky-imagesr-2.0-bf16.safetensors')) then Needed := Needed + 8500;
    if GetSpaceOnDisk(ExpandConstant('{app}'), True, FreeMB, TotalMB) and (FreeMB < Needed) then
      Result := 'Allow ' + IntToStr(Needed) + ' MB of free space for Xync and local models.';
  end;
end;

function CanLaunch: Boolean;
begin
  Result := Configured;
end;

function GetCustomSetupExitCode: Integer;
begin
  if Configured then Result := 0 else Result := 10;
end;

procedure PauseSetup(Sender: TObject);
begin
  Paused := True;
  WizardForm.CancelButton.Enabled := False;
end;

function RunProvision(Params: String): Boolean;
var
  Page: TOutputProgressWizardPage;
  Tries, Handle, Code: Integer;
  Lines: TArrayOfString;
  Status: String;
begin
  Result := False;
  Status := ExpandConstant('{app}\app\setup-status.txt');
  DeleteFile(Status);
  if not Exec(ExpandConstant('{app}\runtime\python.exe'), Params, ExpandConstant('{app}\app'), SW_HIDE, ewNoWait, Code) then exit;
  { Exec does not return the process ID, so provision.py reports its own. }
  Handle := 0;
  for Tries := 1 to 300 do begin
    if LoadStringsFromFile(Status, Lines) and (GetArrayLength(Lines) = 3) then
      Handle := OpenProcess($101001, False, StrToIntDef(Lines[2], 0));
    if Handle <> 0 then break;
    Sleep(100);
  end;
  if Handle = 0 then exit;
  Page := CreateOutputProgressPage('Setting up Xync Upscale',
    'Downloading PyTorch and image libraries from their publishers. Pause keeps finished downloads.');
  Page.SetText('Starting...', '');
  Page.Show;
  WizardForm.CancelButton.Caption := 'Pause';
  WizardForm.CancelButton.OnClick := @PauseSetup;
  WizardForm.CancelButton.Visible := True;
  WizardForm.CancelButton.Enabled := True;
  try
    while WaitForSingleObject(Handle, 250) = 258 do begin
      if LoadStringsFromFile(Status, Lines) and (GetArrayLength(Lines) = 3) then begin
        Page.SetText(Lines[1], '');
        Page.SetProgress(StrToIntDef(Lines[0], 0), 1000);
      end else
        Page.SetProgress(Page.ProgressBar.Position, 1000);
      if Paused then TerminateProcess(Handle, 2);
    end;
    Result := GetExitCodeProcess(Handle, Code) and (Code = 0);
    Log('Provisioning exit code ' + IntToStr(Code));
  finally
    CloseHandle(Handle);
    WizardForm.CancelButton.Visible := False;
    Page.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Params, Reason: String;
  Details: AnsiString;
begin
  if CurStep = ssInstall then Started := True;
  if (CurStep = ssDone) and IsUpdate and Configured then OpenApp;
  if CurStep = ssPostInstall then begin
    if SourcePage.SelectedValueIndex = 0 then ModelsPage.Values[0] := '';
    Params := '-B -u "' + ExpandConstant('{app}\app\provision.py') + '" "' + RemoveBackslashUnlessRoot(ModelsPage.Values[0]) + '"';
    Configured := RunProvision(Params);
    if not Configured then begin
      if Paused then Reason := 'Setup is paused.'
      else if LoadStringFromFile(ExpandConstant('{app}\app\setup-error.log'), Details) then Reason := String(Details)
      else Reason := 'Setup stopped unexpectedly.';
      WizardForm.FinishedHeadingLabel.Caption := 'Xync is not ready yet';
      WizardForm.FinishedLabel.Caption := Reason + #13#10#13#10 + 'Run this installer again to continue. Finished downloads are kept.';
      if not Paused then SuppressibleMsgBox(Reason + #13#10#13#10 + 'Run setup again to continue where it stopped.', mbError, MB_OK, IDOK);
    end;
  end;
end;

procedure DeinitializeSetup;
var
  Code: Integer;
  Folder: String;
begin
  { Reopen the current version when an update stops before it changes any file. }
  Folder := ExpandConstant('{param:DIR|}');
  if IsUpdate and not Started and (Folder <> '') then
    Exec(Folder + '\app\Xync Upscale.exe', '', Folder + '\app', SW_SHOWNORMAL, ewNoWait, Code);
end;
