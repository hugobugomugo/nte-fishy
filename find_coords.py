"""
NTE Coordinate Finder — Windows
================================
Captures the game monitor and lets you click elements to read coordinates and colors.

Usage:
    python find_coords.py

    A window shows the top 300px of the configured monitor.
    LEFT CLICK any element → prints its coordinates and HSV/BGR color.
    S = save annotated image to %TEMP%\nte_annotated.png
    Q = quit

Set MONITOR_INDEX below to match whichever monitor the game runs on.
"""

import os
import sys
import tempfile
import cv2
import numpy as np
import mss

MONITOR_INDEX = 1   # 1 = primary, 2 = first secondary, etc.

TMP = tempfile.gettempdir()

with mss.mss() as sct:
    monitor = sct.monitors[MONITOR_INDEX]
    shot    = sct.grab(monitor)
    img     = cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)

hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
h, w = img.shape[:2]
print(f"Monitor {MONITOR_INDEX}: {w}x{h}")

SHOW_H = 300
SCALE  = 1.0
if w > 1800:
    SCALE = 0.6

display_region = img[0:SHOW_H, 0:w].copy()
dh = int(SHOW_H * SCALE)
dw = int(w * SCALE)

clicks = []
display_scaled = cv2.resize(display_region, (dw, dh))

WIN_TITLE = "NTE Coord Finder — Click elements, Q to quit"


def on_mouse(event, mx, my, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        ox = int(mx / SCALE)
        oy = int(my / SCALE)
        if 0 <= oy < h and 0 <= ox < w:
            b, g, r = img[oy, ox]
            hv, s, v = hsv[oy, ox]
            print(f"  CLICK x={ox:4d}, y={oy:3d} | BGR=({b:3d},{g:3d},{r:3d}) | HSV=({hv:3d},{s:3d},{v:3d})")
            clicks.append((ox, oy))
            cv2.circle(display_scaled, (mx, my), 5, (0, 0, 255), -1)
            cv2.putText(display_scaled, f"({ox},{oy})", (mx + 7, my + 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)


cv2.imshow(WIN_TITLE, display_scaled)
cv2.setMouseCallback(WIN_TITLE, on_mouse)

print("\nWindow open. Click on bar elements to get coordinates.")
print("Q = quit | S = save annotated image\n")

while True:
    key = cv2.waitKey(50) & 0xFF
    cv2.imshow(WIN_TITLE, display_scaled)
    if key == ord('q') or key == 27:
        break
    if key == ord('s'):
        out = os.path.join(TMP, "nte_annotated.png")
        cv2.imwrite(out, display_scaled)
        print(f"Saved {out}")

cv2.destroyAllWindows()

if clicks:
    xs = [c[0] for c in clicks]
    ys = [c[1] for c in clicks]
    print(f"\nAll clicks: {clicks}")
    print(f"X range: {min(xs)} – {max(xs)}")
    print(f"Y range: {min(ys)} – {max(ys)}")
