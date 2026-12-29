@echo off
setlocal EnableExtensions
rem Installs FreeCode without prompts and runs the automated tests. Results go to selftest.log.
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "LOG=%ROOT%\selftest.log"
set PYTHONUTF8=1
echo FreeCode self-test %date% %time% > "%LOG%"
echo Running FreeCode self-test, please wait (about 1-3 minutes)...
call "%ROOT%\install.bat" /quiet >> "%LOG%" 2>&1
set "VPY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%VPY%" (
  echo ==== NO VENV >> "%LOG%"
  goto end
)
echo ==== version >> "%LOG%"
call "%ROOT%\bin\freecode.cmd" --version >> "%LOG%" 2>&1
echo ==== tools on PATH >> "%LOG%"
where git bash python py node npm rg winget >> "%LOG%" 2>&1
"%VPY%" -c "import sys, platform; print(sys.version); print(platform.platform())" >> "%LOG%" 2>&1
echo ==== tool tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_tools.py" >> "%LOG%" 2>&1
echo ==== routing + scout tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_routing.py" >> "%LOG%" 2>&1
echo ==== savings tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_savings.py" >> "%LOG%" 2>&1
echo ==== quota tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_quota.py" >> "%LOG%" 2>&1
echo ==== model stats tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_modelstats.py" >> "%LOG%" 2>&1
echo ==== lessons tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_lessons.py" >> "%LOG%" 2>&1
echo ==== eval runner tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_evals.py" >> "%LOG%" 2>&1
echo ==== github action tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_ghaction.py" >> "%LOG%" 2>&1
echo ==== update tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_update.py" >> "%LOG%" 2>&1
echo ==== self-improve tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_selfimprove.py" >> "%LOG%" 2>&1
echo ==== failure report + tuning tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_events.py" >> "%LOG%" 2>&1
echo ==== serve --stdio tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_serve.py" >> "%LOG%" 2>&1
echo ==== 2.0.1 fixes tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_fixes.py" >> "%LOG%" 2>&1
echo ==== secret guard tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_secrets.py" >> "%LOG%" 2>&1
echo ==== git checkpoint tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_checkpoints.py" >> "%LOG%" 2>&1
echo ==== planner + worker tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_team.py" >> "%LOG%" 2>&1
echo ==== skills tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_skills.py" >> "%LOG%" 2>&1
echo ==== GitHub integration tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_github.py" >> "%LOG%" 2>&1
echo ==== packaging tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_packaging.py" >> "%LOG%" 2>&1
echo ==== routing benchmark >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_routing_bench.py" >> "%LOG%" 2>&1
echo ==== smarter model choice tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_smart_routing.py" >> "%LOG%" 2>&1
echo ==== e2e tests >> "%LOG%"
"%VPY%" "%ROOT%\tests\test_e2e.py" >> "%LOG%" 2>&1
echo ==== models without keys >> "%LOG%"
call "%ROOT%\bin\freecode.cmd" models >> "%LOG%" 2>&1
echo ==== live model scout >> "%LOG%"
call "%ROOT%\bin\freecode.cmd" scout >> "%LOG%" 2>&1
echo ==== windows notification >> "%LOG%"
"%VPY%" -c "import sys; sys.path.insert(0, r'%ROOT%\src'); from freecode.scout import toast_selftest; print(toast_selftest())" >> "%LOG%" 2>&1
echo ==== interactive REPL test (see selftest_repl.log) >> "%LOG%"
cls
"%VPY%" "%ROOT%\tests\test_repl_pipe.py"
type "%ROOT%\selftest_repl.log" >> "%LOG%"
:end
echo ==== DONE >> "%LOG%"
echo Self-test finished. See selftest.log
timeout /t 90
