@echo off
rem PyCubeMX build script - run from this directory
set PY=C:\python\python.exe
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name PyCubeMX --noupx ^
  --hidden-import pycubemx.gui --hidden-import pycubemx.mcudb --hidden-import pycubemx.project ^
  --distpath dist --workpath build --specpath . run.pyw
"%PY%" tests\smoke_model.py
dist\PyCubeMX.exe --selftest
