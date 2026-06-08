#!/usr/bin/env bash
set -e

echo "============================================"
echo " NTE AutoFisher - Linux build"
echo "============================================"

python -m pip install -r requirements.txt

echo ""
echo "Building NTE_AutoFisher..."
python -m PyInstaller \
    --onefile \
    --name NTE_AutoFisher \
    --collect-all dearpygui \
    --hidden-import cv2 \
    --hidden-import mss \
    --hidden-import mss.linux \
    nte_autofisher.py

chmod +x dist/NTE_AutoFisher

echo ""
echo "============================================"
echo " Done!  dist/NTE_AutoFisher"
echo " Run:   ./dist/NTE_AutoFisher"
echo "============================================"
