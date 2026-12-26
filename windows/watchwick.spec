# PyInstaller recipe for the Windows app. Run through windows/build.py, which also copies
# the JavaScript side (hooks, dashboard, light) next to the programs and builds the installer.
#
#   Watchwick.exe          the widget and tray icon (no console window)
#   watchwick-chain.exe    the process lookup the hooks run to find an agent's window
#                          (windows/process_table.py), so the app needs no Python
import os

HERE = os.path.abspath(SPECPATH)
ICON = os.path.join(HERE, "watchwick.ico")

app = Analysis([os.path.join(HERE, "pill.pyw")], pathex=[HERE], excludes=["unittest", "pydoc", "test"])
chain = Analysis([os.path.join(HERE, "process_table.py")], pathex=[HERE],
                 excludes=["tkinter", "unittest", "pydoc", "test"])

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="Watchwick",
              console=False, icon=ICON, version=os.path.join(HERE, "..", "build", "version.txt"))
chain_exe = EXE(PYZ(chain.pure), chain.scripts, [], exclude_binaries=True, name="watchwick-chain",
                console=True, icon=ICON)

COLLECT(app_exe, app.binaries, app.datas, chain_exe, chain.binaries, chain.datas, name="Watchwick")
