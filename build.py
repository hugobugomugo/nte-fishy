"""
Build NTE_AutoFisher into a standalone executable.

    python build.py

Output:
    dist/NTE_AutoFisher.exe   (Windows)
    dist/NTE_AutoFisher       (Linux)
"""

import sys
import os
import subprocess

NAME = "NTE_AutoFisher"

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--onefile",
    "--name", NAME,
    "--collect-all", "dearpygui",   # bundles DearPyGui's native DLLs / .so files
    "--hidden-import", "cv2",
    "--hidden-import", "mss",
    "--hidden-import", "mss.windows" if sys.platform == "win32" else "mss.linux",
]

if sys.platform == "win32":
    cmd += ["--noconsole"]          # no black terminal window; log is in the GUI

cmd.append("nte_autofisher.py")

print(f"Building {NAME} for {sys.platform}...")
print(" ".join(cmd))
print()

result = subprocess.run(cmd)

if result.returncode != 0:
    print("\nBuild failed.")
    sys.exit(1)

if sys.platform == "win32":
    exe = os.path.join("dist", NAME + ".exe")
    print(f"\nDone:  {exe}")
    print("Run:   Right-click -> Run as administrator")
else:
    exe = os.path.join("dist", NAME)
    os.chmod(exe, 0o755)
    print(f"\nDone:  {exe}")
    print("Run:   ./dist/NTE_AutoFisher")
