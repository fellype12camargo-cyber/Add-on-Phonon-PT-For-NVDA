@echo off
rem Compila o processo de sintese do Phonon (64 bits), embute o modelo
rem em portugues e gera o .nvda-addon.
rem Requisito: Python 3.9 ou mais novo, 64 bits (python.org).
setlocal
cd /d "%~dp0"

rem --- Procura o Python: py launcher, depois python no PATH ---
set "PYEXE="
where py >nul 2>nul && py -3 -c "import sys" >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE where python >nul 2>nul && python -c "import sys" >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (
	echo.
	echo ERRO: o Python nao foi encontrado neste computador.
	echo Instale o Python 64 bits de https://www.python.org/downloads/
	echo Na primeira tela do instalador, marque "Add python.exe to PATH".
	echo Depois feche este Prompt, abra um novo e rode build.bat de novo.
	goto :erro
)

%PYEXE% -c "import sys,struct; sys.exit(0 if sys.version_info>=(3,9) and struct.calcsize('P')==8 else 1)"
if errorlevel 1 (
	echo.
	echo ERRO: o Python encontrado e antigo ou de 32 bits.
	%PYEXE% -c "import sys,struct; print('Versao:', sys.version.split()[0], '-', struct.calcsize('P')*8, 'bits')"
	echo Instale o Python 64 bits de https://www.python.org/downloads/
	goto :erro
)
echo Usando: %PYEXE%

if not exist .venv\Scripts\python.exe (
	%PYEXE% -m venv .venv || goto :erro
)
call .venv\Scripts\activate.bat || goto :erro

python -m pip install --upgrade pip
python -m pip install "ptts>=0.7" numpy huggingface_hub pyinstaller || goto :erro

set "DRV=addon\synthDrivers\phononPT"
set "HOSTDIR=%DRV%\host"
set "BUNDLE=%DRV%\model"
set "OLDMODEL=%APPDATA%\nvda\phononPT\model"

rem --- 1. Modelo em portugues dentro do add-on ---
if exist "%BUNDLE%\config.json" (
	echo Modelo ja esta no add-on: %BUNDLE%
	goto :modelo_ok
)
if exist "%OLDMODEL%\config.json" (
	echo Copiando o modelo ja baixado de %OLDMODEL% ...
	xcopy "%OLDMODEL%" "%BUNDLE%\" /E /I /Y /Q >nul || goto :erro
	goto :modelo_slim
)
echo.
echo O modelo sera baixado do Hugging Face e embutido no add-on.
echo Antes, aceite os termos em https://huggingface.co/gradium/phonon-40m-pt
echo e crie um token de leitura em https://huggingface.co/settings/tokens
echo (o token so e usado agora; NAO fica salvo no add-on).
echo.
set /p "HF_TOKEN=Cole o token e aperte Enter: "
if not defined HF_TOKEN goto :erro
python "%HOSTDIR%\phonon_host.py" --model "%BUNDLE%" --download || goto :erro
set "HF_TOKEN="

:modelo_slim
python "%HOSTDIR%\phonon_host.py" --model "%BUNDLE%" --slim
:modelo_ok
if not exist "%BUNDLE%\config.json" (
	echo ERRO: o modelo nao ficou completo em %BUNDLE%
	goto :erro
)

rem --- 1b. Arquivos extras (modos Ultrarrapido e Qualidade maxima) ---
if exist "%BUNDLE%\model.safetensors" goto :extras_ok
echo.
echo O modelo no add-on so tem o modo Equilibrado.
echo Para liberar os modos Ultrarrapido e Qualidade maxima, e preciso baixar
echo os arquivos extras do modelo, cerca de 160 MB a mais no add-on.
set "EXTRAS="
set /p "EXTRAS=Baixar os arquivos extras agora? Digite S ou N e aperte Enter: "
if /i not "%EXTRAS%"=="S" goto :extras_ok
if not defined HF_TOKEN set /p "HF_TOKEN=Cole o token do Hugging Face e aperte Enter: "
if not defined HF_TOKEN goto :extras_ok
python "%HOSTDIR%\phonon_host.py" --model "%BUNDLE%" --download || echo AVISO: falha ao baixar os extras; o add-on sera gerado so com o modo Equilibrado.
set "HF_TOKEN="
:extras_ok

rem --- 2. Compila o processo de sintese ---
if exist "%HOSTDIR%\phonon_host" rmdir /s /q "%HOSTDIR%\phonon_host"

rem --onedir inicia bem mais rapido que --onefile (nao descompacta a cada uso).
pyinstaller --noconfirm --clean --onedir --console ^
	--name phonon_host ^
	--collect-all ptts ^
	--collect-submodules huggingface_hub ^
	--distpath "%HOSTDIR%" ^
	--workpath build\pyinstaller ^
	--specpath build ^
	"%HOSTDIR%\phonon_host.py" || goto :erro

if not exist "%HOSTDIR%\phonon_host\phonon_host.exe" (
	echo ERRO: o PyInstaller terminou mas o phonon_host.exe nao foi criado.
	goto :erro
)

rem --- 3. Teste rapido antes de empacotar ---
echo.
echo Testando a voz...
"%HOSTDIR%\phonon_host\phonon_host.exe" --model "%BUNDLE%" --say "Phonon PT funcionando." -o build\teste.wav || goto :erro

rem --- 4. Empacota ---
python make_addon.py || goto :erro
echo.
echo Pronto. Instale o arquivo phononPT-*.nvda-addon com Enter.
echo O teste de voz ficou em build\teste.wav
goto :fim

:erro
echo.
echo Ocorreu um erro. Veja as mensagens acima.
:fim
pause
