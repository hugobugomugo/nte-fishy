"""
NTE Coordinate Finder
=====================
Run this with the fishing bar visible, click on elements to get coordinates.

Usage:
    grim -o DP-1 /tmp/nte_full.png
    /path/to/venv/bin/python3 find_coords.py

Instructions:
    A window will open showing the top portion of your screen.
    LEFT CLICK on any element to print its coordinates and color.
    Press S to save a full annotated image.
    Press Q to quit.

    Click on:
      1. Left edge of bar track
      2. Right edge of bar track  
      3. Top of bar track
      4. Bottom of bar track
      5. Center of cyan/teal moving zone
      6. Center of yellow indicator tick
      7. Center of bite popup text (when fish bites)
"""

import cv2
import numpy as np
import sys

IMG_PATH = "/tmp/nte_full.png"

img = cv2.imread(IMG_PATH)
if img is None:
    print(f"ERROR: Could not read {IMG_PATH}")
    print("Run first:  grim -o DP-1 /tmp/nte_full.png")
    sys.exit(1)

hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
h, w = img.shape[:2]
print(f"Image size: {w}x{h}")

# Show top 300px for the bar, full width but scaled to fit screen
SHOW_H = 300
SCALE  = 1.0  # show at 1:1 if it fits, else scale down
if w > 1800:
    SCALE = 0.6

display_region = img[0:SHOW_H, 0:w].copy()
dh = int(SHOW_H * SCALE)
dw = int(w * SCALE)

clicks = []

def on_mouse(event, mx, my, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        # Convert display coords back to original
        ox = int(mx / SCALE)
        oy = int(my / SCALE)
        if 0 <= oy < h and 0 <= ox < w:
            b, g, r = img[oy, ox]
            hv, s, v = hsv[oy, ox]
            print(f"  CLICK x={ox:4d}, y={oy:3d} | BGR=({b:3d},{g:3d},{r:3d}) | HSV=({hv:3d},{s:3d},{v:3d})")
            clicks.append((ox, oy))
            # Draw marker on display
            dx, dy = mx, my
            cv2.circle(display_scaled, (dx, dy), 5, (0, 0, 255), -1)
            cv2.putText(display_scaled, f"({ox},{oy})", (dx+7, dy+5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)

display_scaled = cv2.resize(display_region, (dw, dh))
cv2.imshow("NTE Coord Finder — Click elements, Q to quit", display_scaled)
cv2.setMouseCallback("NTE Coord Finder — Click elements, Q to quit", on_mouse)

print("\nWindow open. Click on bar elements to get coordinates.")
print("Q = quit | S = save annotated image\n")

while True:
    key = cv2.waitKey(50) & 0xFF
    cv2.imshow("NTE Coord Finder — Click elements, Q to quit", display_scaled)
    if key == ord('q'):
        break
    if key == ord('s'):
        cv2.imwrite("/tmp/nte_annotated.png", display_scaled)
        print("Saved /tmp/nte_annotated.png")

cv2.destroyAllWindows()

if clicks:
    xs = [c[0] for c in clicks]
    ys = [c[1] for c in clicks]
    print(f"\nAll clicks: {clicks}")
    print(f"X range: {min(xs)} - {max(xs)}")
    print(f"Y range: {min(ys)} - {max(ys)}")
