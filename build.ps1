# Builds dist\DeskSpan.exe: one windowed file with no console, nothing to install.
# Run from the project folder after:  python -m venv .venv ; .\.venv\Scripts\pip install -r requirements-dev.txt
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "No virtualenv found at .venv - create it first (see README)." }

$exclude = 'tkinter', 'numpy', 'pytest', 'PySide6.QtNetwork', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtSql',
           'PySide6.QtOpenGL', 'PySide6.QtPdf', 'PySide6.QtSvg', 'PySide6.QtTest', 'PySide6.QtDBus'
$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--name', 'DeskSpan',
             '--distpath', (Join-Path $root 'dist'), '--workpath', (Join-Path $root 'build'), '--specpath', (Join-Path $root 'build'))
foreach ($m in $exclude) { $pyiArgs += @('--exclude-module', $m) }
$pyiArgs += (Join-Path $root 'DeskSpan.pyw')

& $python @pyiArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
$exe = Get-Item (Join-Path $root 'dist\DeskSpan.exe')
"Built {0} ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)
