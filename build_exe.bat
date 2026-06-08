@echo off
echo ============================================
echo  NTE AutoFisher - Windows EXE Builder
echo ============================================

pip install -r requirements_windows.txt

echo.
echo Building NTE_AutoFisher.exe ...
pyinstaller ^
    --onefile ^
    --console ^
    --name NTE_AutoFisher ^
    --hidden-import mss ^
    --hidden-import cv2 ^
    --hidden-import numpy ^
    nte_autofisher.py

echo.
echo Building NTE_FindCoords.exe ...
pyinstaller ^
    --onefile ^
    --console ^
    --name NTE_FindCoords ^
    --hidden-import mss ^
    --hidden-import cv2 ^
    --hidden-import numpy ^
    find_coords.py

echo.
echo ============================================
echo  Done!
echo  dist\NTE_AutoFisher.exe  - main bot
echo  dist\NTE_FindCoords.exe  - coordinate helper
echo ============================================
pause
