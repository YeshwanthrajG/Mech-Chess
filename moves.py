"""A chess move -> paths in millimetres -> G-code. Pieces only travel through empty squares or along the lines
BETWEEN squares (with 56 mm squares and 15 mm pieces there is plenty of room on those lines)."""
import heapq
from dataclasses import dataclass, field

import chess

import config as C

S = C.SQUARE_MM
HALF = S / 2


@dataclass
class Plan:
    steps: list                                  # each step = list of (x, y) in mm; magnet engaged during the whole step
    lines: list                                  # G-code
    notes: list = field(default_factory=list)    # things the human must do (e.g. place a queen)


def _centre(sq):
    return (2 * chess.square_file(sq) + 1, 2 * chess.square_rank(sq) + 1)


def _route(start, goal_ok, blocked):
    """Shortest path on the half-square lattice (0..16)^2 that never crosses an occupied square centre; straight lines preferred."""
    heap, best, prev, tie = [(0, 0, 0, start, None)], {(start, None): (0, 0)}, {}, 0
    end = None
    while heap:
        ln, tn, _, node, d = heapq.heappop(heap)
        if (ln, tn) > best[(node, d)]:
            continue
        if goal_ok(node):
            end = (node, d)
            break
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            n = (node[0] + dx, node[1] + dy)
            if not (0 <= n[0] <= 16 and 0 <= n[1] <= 16) or n in blocked:
                continue
            c = (ln + 1, tn + (1 if d is not None and (dx, dy) != d else 0))
            if (n, (dx, dy)) not in best or c < best[(n, (dx, dy))]:
                best[(n, (dx, dy))] = c
                prev[(n, (dx, dy))] = (node, d)
                tie += 1
                heapq.heappush(heap, (c[0], c[1], tie, n, (dx, dy)))
    if end is None:
        raise ValueError("no free path for this move")
    path, st = [], end
    while True:
        path.append(st[0])
        if st not in prev:
            break
        st = prev[st]
    path.reverse()
    keep = [path[0]] + [path[i] for i in range(1, len(path) - 1)
                        if (path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]) != (path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])] + [path[-1]]
    return [(i * HALF, j * HALF) for i, j in keep]


def plan(board: chess.Board, move: chess.Move) -> Plan:
    occ = set(board.piece_map())
    steps, notes = [], []
    parked = [32 - len(occ)]                       # pieces already off the board

    def drag(src, dst):
        if dst in occ:
            raise ValueError(f"{chess.square_name(dst)} is occupied")
        blocked = {_centre(s) for s in occ if s != src}
        steps.append(_route(_centre(src), lambda n, g=_centre(dst): n == g, blocked))
        occ.discard(src)
        occ.add(dst)

    def remove(sq):
        n = parked[0]
        if n >= 8 * len(C.CAPTURE_COLUMNS_X):
            raise ValueError("the capture area is full")
        col, row = divmod(n, 8)
        sx = C.CAPTURE_COLUMNS_X[col]
        sy = HALF + row * S + (HALF if col == 1 else 0)
        blocked = {_centre(s) for s in occ if s != sq}
        edge = _route(_centre(sq), lambda nd: nd[0] == 0, blocked)           # to the left edge of the board
        ey = edge[-1][1]
        steps.append(edge + [(C.CAPTURE_LANE_X, ey), (C.CAPTURE_LANE_X, sy), (sx, sy)])
        occ.discard(sq)
        parked[0] += 1

    src, dst = move.from_square, move.to_square
    if board.is_castling(move):
        rank = chess.square_rank(src)
        king_side = chess.square_file(dst) > chess.square_file(src)
        drag(src, dst)
        drag(chess.square(7 if king_side else 0, rank), chess.square(5 if king_side else 3, rank))
    elif move.promotion:
        if board.is_capture(move):
            remove(dst)
        remove(src)
        notes.append(f"Put a queen on {chess.square_name(dst)} by hand.")
    else:
        if board.is_en_passant(move):
            remove(chess.square(chess.square_file(dst), chess.square_rank(src)))
        elif board.is_capture(move):
            remove(dst)
        drag(src, dst)

    def mm(p):
        x, y = p
        return (8 * S - x if C.MIRROR_X else x, 8 * S - y if C.MIRROR_Y else y)

    f = lambda v: f"{v:.2f}".rstrip("0").rstrip(".")
    pause = f"G4 P{C.MAGNET_PAUSE_S:g}"
    lines = ["G21", "G90", f"F{C.FEED}"]                       # same set-up lines as your Mechchess.html
    steps = [[mm(p) for p in st] for st in steps]
    for st in steps:
        lines.append(f"G1 X{f(st[0][0])} Y{f(st[0][1])}")      # travel to the piece (magnet off)
        lines += [C.MAGNET_ON, pause]
        lines += [f"G1 X{f(x)} Y{f(y)}" for x, y in st[1:]]
        lines += [C.MAGNET_OFF, pause]
    lines.append("G1 X0 Y0")                                  # back to the origin, as in your sequence
    return Plan(steps, lines, notes)
