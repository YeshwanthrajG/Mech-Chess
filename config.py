# ---------------- edit these if needed ----------------
PORT = 8000                  # web server port
SERIAL_PORT = "SIMULATE"  # Use the actual Arduino COM port (e.g. COM3) for hardware operation
BAUD = 115200

SQUARE_MM = 56.0             # one square (board playing area = 8 x 56 = 448 mm)
# Machine origin (X0 Y0) = the OUTER lower-left corner of square a1, as seen from White's side.
# +X runs a-file -> h-file, +Y runs rank 1 -> rank 8. If your machine runs the other way, flip these:
MIRROR_X = False
MIRROR_Y = False

FEED = 10000                 # mm/min while dragging a piece
MAGNET_ON = "M3 S254"        # servo engages the magnet  (as in your Mechchess.html test sequence)
MAGNET_OFF = "M5"            # servo releases it
MAGNET_PAUSE_S = 0.5         # wait after engaging / releasing (G4 P..)

CAPTURE_COLUMNS_X = (-50.0, -100.0)   # captured pieces are parked left of the board, in two columns of 8
CAPTURE_LANE_X = -25.0                # the piece travels along this line to reach its parking spot

HUMAN_IS_WHITE = True
STOCKFISH_PATH = r"F:\ChessBot\stockfish-windows-x86-64-universal\stockfish\stockfish-windows-x86-64-universal.exe"
SKILL = 10                   # 0 (weak) .. 20 (strong)
THINK_S = 0.8                # seconds Stockfish thinks per move
SETTLE_S = 1.0               # wait after the machine stops, before the verification photo
HARDWARE_TRIES = 3           # how many times a failed move is retried

# Camera / vision acquisition
START_CAPTURE_TRIES = 5
START_CAPTURE_DELAY_S = 0.8
MIN_FRAME_WIDTH = 320
MIN_FRAME_HEIGHT = 320
