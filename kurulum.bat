@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo GabiOS kurulumu
echo.

rem 1) Python 3.11 veya ustu
set "PY="
where py >nul 2>nul && (py -3.12 -c "" >nul 2>nul && set "PY=py -3.12")
if not defined PY where py >nul 2>nul && (py -3.11 -c "" >nul 2>nul && set "PY=py -3.11")
if not defined PY where python >nul 2>nul && (python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=python")
if not defined PY (
  echo Python 3.11 veya ustu bulunamadi. https://www.python.org/downloads/ adresinden kurup tekrar dene.
  goto :fail
)

if not exist ".venv\Scripts\python.exe" (
  echo Python ortami olusturuluyor...
  %PY% -m venv .venv || goto :fail
)
echo Python paketleri kuruluyor...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.lock.txt -r requirements-media.txt || goto :fail

rem 2) Arayuz: Node.js 20 veya ustu
where node >nul 2>nul || (
  echo Node.js bulunamadi. https://nodejs.org/ adresinden LTS surumunu kurup tekrar dene.
  goto :fail
)
echo Arayuz derleniyor...
call npx --yes pnpm@11 install --frozen-lockfile || goto :fail
call npx --yes pnpm@11 build || goto :fail

rem 3) Ilk ayarlar: ad, klasorler, ajan baglantilari, baslangic
".venv\Scripts\python.exe" scripts\setup.py || goto :fail
echo.
pause
exit /b 0

:fail
echo.
echo Kurulum tamamlanamadi. Yukaridaki mesaja bak, sorunu giderip kurulum.bat'i yeniden calistir.
pause
exit /b 1
