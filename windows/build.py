"""Build the Watchwick Windows app.

    python -m venv build\\venv
    build\\venv\\Scripts\\pip install pyinstaller pillow
    build\\venv\\Scripts\\python windows\\build.py

Makes dist\\Watchwick\\ (the app: Watchwick.exe, watchwick-chain.exe and the JavaScript
side it runs), then dist\\Watchwick-Setup-<version>.exe when Inno Setup 6 is installed.
--no-installer skips that step.
"""
import glob
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD, DIST = os.path.join(ROOT, "build"), os.path.join(ROOT, "dist")
APP = os.path.join(DIST, "Watchwick")
# What the app runs besides its own programs (the hooks, dashboard, light/alerts watcher).
JS_DIRS = ["core", "hooks", "server", "web", "light"]
JS_FILES = ["setup.js", "package.json", "README.md", "LICENSE"]


def step(text):
    print("\n== " + text, flush=True)


def version():
    with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as f:
        return json.load(f)["version"]


def version_file(v):
    nums = tuple(int(x) for x in (v.split(".") + ["0", "0", "0"])[:4])
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Watchwick'),
    StringStruct('FileDescription', 'Watchwick'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductName', 'Watchwick'),
    StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""
    os.makedirs(BUILD, exist_ok=True)
    with open(os.path.join(BUILD, "version.txt"), "w", encoding="utf-8") as f:
        f.write(text)


def iscc():
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        exe = os.path.join(base, "Inno Setup 6", "ISCC.exe")
        if base and os.path.isfile(exe):
            return exe
    return shutil.which("iscc")


def main():
    v = version()
    node = shutil.which("node")
    if not node:
        sys.exit("Node.js is needed to draw the icon (and by the app itself).")
    try:
        import PyInstaller  # noqa: F401
        import PIL  # noqa: F401  (without it the widget falls back to rough, jagged drawing)
    except ImportError as e:
        sys.exit(f"{e.name} is missing. Run: build\\venv\\Scripts\\pip install pyinstaller pillow")

    step(f"Watchwick {v}: icon and version details")
    subprocess.run([node, os.path.join(ROOT, "core", "icon.js"), os.path.join(ROOT, "windows", "watchwick.ico")], check=True)
    version_file(v)

    step("Programs (PyInstaller)")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
                    "--distpath", DIST, "--workpath", os.path.join(BUILD, "pyinstaller"),
                    os.path.join(ROOT, "windows", "watchwick.spec")], check=True)

    if not glob.glob(os.path.join(APP, "_internal", "PIL", "_imaging.*.pyd")):
        sys.exit("Pillow did not make it into the app, so the widget would look jagged. Build stopped.")

    step("Hooks, dashboard and light")
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "*.tmp")
    for d in JS_DIRS:
        shutil.rmtree(os.path.join(APP, d), ignore_errors=True)
        shutil.copytree(os.path.join(ROOT, d), os.path.join(APP, d), ignore=skip)
    for f in JS_FILES:
        shutil.copy2(os.path.join(ROOT, f), APP)
    os.makedirs(os.path.join(APP, "windows"), exist_ok=True)
    shutil.copy2(os.path.join(ROOT, "windows", "watchwick.ico"), os.path.join(APP, "windows"))

    step("Check")
    out = subprocess.run([os.path.join(APP, "watchwick-chain.exe"), str(os.getpid())],
                         capture_output=True, text=True, timeout=20)
    chain = json.loads(out.stdout)
    print(f"watchwick-chain.exe found {len(chain)} parent processes")
    subprocess.run([node, "-e", "require(process.argv[1])", os.path.join(APP, "hooks", "update.js")], check=True)
    print("hooks load")

    if "--no-installer" in sys.argv:
        print(f"\nApp folder: {APP}")
        return
    compiler = iscc()
    if not compiler:
        print(f"\nApp folder: {APP}\nInno Setup 6 is not installed, so no installer was made.")
        return
    step("Installer (Inno Setup)")
    subprocess.run([compiler, "/Q", f"/DVersion={v}", f"/DSource={APP}", f"/DOutput={DIST}",
                    os.path.join(ROOT, "windows", "installer.iss")], check=True)
    print(f"\nInstaller: {os.path.join(DIST, f'Watchwick-Setup-{v}.exe')}")


if __name__ == "__main__":
    main()
