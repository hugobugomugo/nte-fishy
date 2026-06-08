@echo off
echo ============================================
echo  NTE AutoFisher - Windows EXE Builder
echo ============================================

pip install -r requirements.txt

echo.
echo Building NTE_AutoFisher.exe ...
pyinstaller ^
    --onefile ^
    --noconsole ^
    --name NTE_AutoFisher ^
    --collect-all dearpygui ^
    --hidden-import cv2 ^
    --hidden-import mss ^
    --hidden-import mss.windows ^
    nte_autofisher.py

echo.
echo ============================================
echo  Done!  dist\NTE_AutoFisher.exe
echo  Right-click the exe and run as Administrator
echo ============================================
pause
