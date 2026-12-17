@echo off
cd /d "%~dp0"
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Warden.lnk"
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = '%~dp0start.bat'; $s.WorkingDirectory = '%~dp0'; $s.WindowStyle = 7; $s.Save()"
if exist "%LINK%" (
    echo Done, the bot will open by itself when Windows starts.
    echo To undo it press Win+R, type shell:startup and delete "Warden".
) else (
    echo Something went wrong, the shortcut wasn't created.
)
pause
