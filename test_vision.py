"""Offline vision diagnostic. Usage: python test_vision.py path\to\board.jpg"""
import sys
from pathlib import Path
import cv2
import chess
import vision

if len(sys.argv) != 2:
    raise SystemExit("Usage: python test_vision.py path_to_start_position.jpg")
path = Path(sys.argv[1])
img = cv2.imread(str(path))
if img is None:
    raise SystemExit(f"Could not read image: {path}")
print(f"Image: {img.shape[1]}x{img.shape[0]}")
loc = vision.locate_board(img)
if loc is None:
    raise SystemExit("Board not found. Ensure all four board edges are visible and the image shows the standard start position.")
print(f"Board found; geometry score={loc.score:.3f}; rotation={loc.k * 90} degrees")
try:
    model = vision.Appearance(loc.canon)
except vision.StartError as exc:
    raise SystemExit(f"Could not learn start-position appearance: {exc}")
reading = vision.read_frame(model, loc, img)
print(f"Frame valid: {reading.valid}; reason={reading.reason}")
print(f"Uncertain squares: {len(reading.unsure or [])}")
if reading.unsure:
    print(" ".join(chess.square_name(sq) for sq in sorted(reading.unsure)))
if reading.occ:
    expected = vision.board_occ(chess.Board())
    bad = [chess.square_name(sq) for sq, value in expected.items()
           if reading.occ.get(sq) != value and sq not in (reading.unsure or set())]
    print(f"Start-position mismatches (excluding uncertain): {bad}")
cv2.imwrite(str(path.with_name(path.stem + "_canonical.png")), loc.canon)
print(f"Saved canonical board: {path.with_name(path.stem + '_canonical.png')}")
