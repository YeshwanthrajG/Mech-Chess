"""Everything that looks at a photo. No calibration: the board is found, rotated and learned from the START photo.

locate_board(img)   -> find the 8x8 board (any rotation, tilt, light) + which side is white   [start of game]
Appearance.learn()  -> learn what empty / white / black look like on THIS board from the start position
read_frame()        -> later photos: is the photo valid (no hand, sharp)? what is on each square?
detect_move()       -> which single legal move explains the change (never guesses)
"""
import itertools
from dataclasses import dataclass

import chess
import cv2
import numpy as np

SKIN_MAX = 0.03          # share of skin-coloured pixels above which a photo is rejected ("hand in view")
SHARP_MIN = 0.35         # blur limit relative to the start photo
MAX_UNSURE = 4           # squares the classifier may be unsure about before the photo is rejected
SQ = 100                 # pixels per square in the standardised 800x800 board


# ============================ finding the board (grid lines + start-position check) ============================
def _segments(gray):
    g = cv2.GaussianBlur(gray, (5, 5), 0)
    m = min(gray.shape)
    s = cv2.HoughLinesP(cv2.Canny(g, 40, 120), 1, np.pi / 360, threshold=50,
                        minLineLength=int(0.07 * m), maxLineGap=int(0.015 * m) + 4)
    return None if s is None else s.reshape(-1, 4).astype(np.float64)


def _dominant_angle(seg):
    dx, dy = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    L, a = np.hypot(dx, dy), np.arctan2(dy, dx)
    return np.arctan2((L * np.sin(4 * a)).sum(), (L * np.cos(4 * a)).sum()) / 4


def _family(seg, theta, tol=np.deg2rad(7)):
    dx, dy = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    d = np.abs(((np.arctan2(dy, dx) - theta) + np.pi / 2) % np.pi - np.pi / 2)
    sel = seg[d < tol]
    n = np.array([-np.sin(theta), np.cos(theta)])
    mid = np.stack([(sel[:, 0] + sel[:, 2]) / 2, (sel[:, 1] + sel[:, 3]) / 2], 1)
    return mid @ n, np.hypot(sel[:, 2] - sel[:, 0], sel[:, 3] - sel[:, 1])


def _peaks(rho, w, lo, hi):
    n = int(hi - lo) + 1
    h = np.zeros(n)
    np.add.at(h, np.clip((rho - lo).astype(int), 0, n - 1), w)
    hs = np.convolve(h, cv2.getGaussianKernel(9, 2.0).ravel(), "same")
    pk = [(i + lo, hs[i]) for i in range(2, n - 2) if hs[i] >= hs[i - 1] and hs[i] > hs[i + 1] and hs[i] > 0.12 * hs.max()]
    return pk, hs


def _fit_spacing(pk, dmin, dmax):
    pos = np.array([p for p, _ in pk])
    wt = np.array([w for _, w in pk])
    mw, best = wt.mean(), None
    for i in range(len(pos)):
        for j in range(i + 1, len(pos)):
            for n in range(1, 9):
                d = abs(pos[j] - pos[i]) / n
                if not dmin <= d <= dmax:
                    continue
                r = (pos - pos[i]) / d
                near = np.abs(r - np.round(r)) * d < 0.12 * d
                if near.sum() < 4:
                    continue
                E = int(round((pos[near].max() - pos[near].min()) / d)) + 1
                score = wt[near].sum() - 0.6 * mw * max(E - near.sum(), 0)
                if best is None or score > best[0]:
                    best = (score, d, pos[i], near)
    if best is None:
        return None
    _, d, p0, near = best
    k = np.round((pos[near] - p0) / d)
    sol = np.linalg.lstsq(np.stack([np.ones_like(k), k], 1), pos[near], rcond=None)[0]
    return sol[1], sol[0]


def _nine_lines(rho, L, lo, hi, dmin, dmax):
    pk, hs = _peaks(rho, L, lo, hi)
    if len(pk) < 4:
        return None
    f = _fit_spacing(pk, dmin, dmax)
    if f is None:
        return None
    d, p0 = f
    ks = range(int(np.floor((lo - p0) / d)), int(np.ceil((hi - p0) / d)) + 1)

    def sup(k):
        c = int(round(p0 + k * d - lo))
        a, b = max(c - 3, 0), min(c + 4, len(hs))
        return hs[a:b].max() if a < b else 0

    s = {k: sup(k) for k in ks}
    best = None
    for a in sorted(s):
        if all((a + i) in s for i in range(9)):
            tot = sum(s[a + i] for i in range(9)) + 0.5 * (s[a] + s[a + 8])
            if best is None or tot > best[0]:
                best = (tot, a)
    return None if best is None else (d, [p0 + (best[1] + i) * d for i in range(9)])


def _warp(img, corners, n=800):
    dst = np.float32([[0, 0], [n, 0], [n, n], [0, n]])
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(np.float32(corners), dst), (n, n))


def _levels_gray(g800):
    v = np.zeros((8, 8), np.float32)
    for r in range(8):
        for c in range(8):
            v[r, c] = np.median(g800[r * SQ + 30:r * SQ + 70, c * SQ + 30:c * SQ + 70])
    return v


def _start_score(raw):
    """How much does this warp (in each of 4 rotations) look like the START position? -> (score, k)"""
    g = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    best = (-9.0, 0)
    for k in range(4):
        v = _levels_gray(np.rot90(g, k))
        band = v[2:6]
        par = np.add.outer(np.arange(2, 6), np.arange(8)) % 2
        if band.std() < 1:
            continue
        corr = abs(np.corrcoef(par.ravel(), band.ravel())[0, 1])
        a, b = band[par == 0], band[par == 1]
        uni = 1 - (a.std() + b.std()) / (2 * band.std() + 1e-6)
        sep = v[6:8].mean() - v[0:2].mean()                       # white (bottom) must be the clearly brighter side
        sc = corr + uni + 0.3 * float(np.clip(sep / 100, -1, 1)) - (1.0 if sep < 25 else 0.0)
        if sc > best[0]:
            best = (sc, k)
    return best


@dataclass
class Located:
    corners: np.ndarray      # board corners in the photo (clockwise from top-left)
    k: int                   # quarter turns applied so that WHITE is at the bottom and a1 bottom-left
    canon: np.ndarray        # standardised 800x800 board
    score: float


def locate_board(img):
    """Find the board in a photo of the START position. Returns Located or None."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    seg = _segments(g)
    if seg is None or len(seg) < 20:
        return None
    th, (H, W), m = _dominant_angle(seg), g.shape, min(g.shape)
    fam = []
    for t in (th, th + np.pi / 2):
        rho, L = _family(seg, t)
        if len(rho) < 8:
            return None
        n = np.array([-np.sin(t), np.cos(t)])
        pts = np.array([[0, 0], [W, 0], [W, H], [0, H]]) @ n
        r = _nine_lines(rho, L, pts.min(), pts.max(), 0.03 * m, 0.2 * m)
        if r is None:
            return None
        fam.append((t, r))
    (t1, (d1, l1)), (t2, (d2, l2)) = fam

    def inter(a, b):
        n1, n2 = np.array([-np.sin(t1), np.cos(t1)]), np.array([-np.sin(t2), np.cos(t2)])
        return np.linalg.solve(np.stack([n1, n2]), np.array([a, b]))

    cands = []
    for s1, s2 in itertools.product((-1, 0, 1), (-1, 0, 1)):          # the 9-line window may be off by one square
        cs = np.array([inter(x + s1 * d1, y + s2 * d2) for x in (l1[0], l1[8]) for y in (l2[0], l2[8])], np.float32)
        cen = cs.mean(0)
        cs = cs[np.argsort(np.arctan2(cs[:, 1] - cen[1], cs[:, 0] - cen[0]))]
        cs = np.roll(cs, -int(np.argmin(cs[:, 0] + cs[:, 1])), axis=0)
        raw = _warp(img, cs)
        sc, k = _start_score(raw)
        cands.append((sc, k, cs, raw))
    sc, k, cs, raw = max(cands, key=lambda c: c[0])
    if sc < 1.4:
        return None
    return Located(cs, k, np.ascontiguousarray(np.rot90(raw, k)), sc)


# ============================ learning what pieces look like on this board ============================
def _square_features(canon):
    """Extract colour-independent shape/texture features from the central part of each square.

    The central crop avoids most grid lines. Brightness is retained as one cue, but
    saturation is no longer a hard requirement for recognising ivory plastic pieces.
    """
    gray = cv2.cvtColor(canon, cv2.COLOR_BGR2GRAY)
    # Local contrast normalisation helps under uneven room lighting. Keep raw gray
    # for absolute brightness and use CLAHE only for texture/edge descriptors.
    gray_detail = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    hsv = cv2.cvtColor(canon, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(canon, cv2.COLOR_BGR2LAB)
    features = np.zeros((8, 8, 8), dtype=np.float32)
    for r in range(8):
        for c in range(8):
            y, x = r * SQ, c * SQ
            # Keep the crop inside the square and away from the grid lines.
            g = gray[y + 20:y + 80, x + 20:x + 80]
            gd = gray_detail[y + 20:y + 80, x + 20:x + 80]
            h = hsv[y + 20:y + 80, x + 20:x + 80]
            lab_crop = lab[y + 20:y + 80, x + 20:x + 80]
            features[r, c] = (
                float(np.median(g)),
                float(np.percentile(g, 15)),
                float(np.std(gd)),
                float(cv2.Laplacian(gd, cv2.CV_32F).var()),
                float(np.mean(cv2.Canny(gd, 45, 110) > 0)),
                float(np.median(h[:, :, 1])),
                float(np.mean(lab_crop[:, :, 1])),
                float(np.mean(lab_crop[:, :, 2])),
            )
    return features


def _sharp(img):
    return float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


class StartError(ValueError):
    """The photo does not look like a correctly set-up starting position."""


class Appearance:
    """Learn six appearance classes (empty/white/black on each square colour).

    The initial position supplies real samples from this exact board and piece set.
    Classification uses robust, scaled nearest-neighbour distances over brightness,
    texture, edges and colour. Saturation is a feature, never a mandatory threshold.
    """

    LABELS = ("e", "w", "b")

    def __init__(self, canon_start):
        if canon_start is None or canon_start.shape[:2] != (800, 800):
            raise StartError("the corrected board image is not 800 x 800")
        feats = _square_features(canon_start)
        rr, cc = np.indices((8, 8))
        parity = (rr + cc) % 2
        kind = np.where(rr < 2, "b", np.where(rr > 5, "w", "e"))
        self.dark_par = int(np.argmin([
            np.median(feats[:, :, 0][(parity == p) & (kind == "e")])
            for p in (0, 1)
        ]))
        self.samples = {}
        self.scales = {}
        # Per-feature minimum scales prevent nearly constant dimensions dominating.
        floors = np.array([18., 18., 10., 35., 0.035, 22., 9., 9.], np.float32)
        for p in (0, 1):
            for label in self.LABELS:
                sample = feats[(parity == p) & (kind == label)]
                if len(sample) < 4:
                    raise StartError("not enough reference squares; ensure all 32 pieces are on their starting squares")
                self.samples[(p, label)] = sample.copy()
            all_samples = np.concatenate([self.samples[(p, label)] for label in self.LABELS])
            med = np.median(all_samples, axis=0)
            mad = np.median(np.abs(all_samples - med), axis=0) * 1.4826
            self.scales[p] = np.maximum(mad, floors)
        self.reference_median = {p: float(np.median(feats[parity == p, 0])) for p in (0, 1)}
        self.sharp_ref = max(_sharp(canon_start), 1.0)
        # Ensure the supplied start frame itself is separable enough to be useful.
        for p in (0, 1):
            centers = {label: np.median(self.samples[(p, label)], axis=0) for label in self.LABELS}
            # If every category has effectively identical texture and luminance, no
            # classical classifier can safely infer occupancy from this image.
            d_ew = np.linalg.norm((centers["e"] - centers["w"]) / self.scales[p])
            d_eb = np.linalg.norm((centers["e"] - centers["b"]) / self.scales[p])
            if min(d_ew, d_eb) < 0.12:
                raise StartError("the pieces and empty squares look almost identical; improve focus or camera framing")

    def read(self, canon, margin=0.18):
        """Return occupancy, uncertain squares and sharpness ratio."""
        feats = _square_features(canon)
        rr, cc = np.indices((8, 8))
        parity = (rr + cc) % 2
        occ = [[None] * 8 for _ in range(8)]
        unsure = []
        self.last_confidence = {}
        for r in range(8):
            for c in range(8):
                p = int(parity[r, c])
                f = feats[r, c].copy()
                # Compensate a moderate global exposure shift separately for each
                # board-square colour. The median is robust to a few moved pieces.
                delta = float(np.median(feats[:, :, 0][parity == p])) - self.reference_median[p]
                f[0] -= delta
                f[1] -= delta
                distances = {}
                for label in self.LABELS:
                    samples = self.samples[(p, label)]
                    z = (samples - f) / self.scales[p]
                    d = np.sqrt(np.mean(z * z, axis=1))
                    distances[label] = float(np.min(d))
                ordered = sorted(distances.items(), key=lambda item: item[1])
                label, best = ordered[0]
                second = ordered[1][1]
                margin_score = (second - best) / max(second, 1e-6)
                # A calibrated probability would require a labelled validation set;
                # this is a bounded confidence indicator, not a statistical probability.
                confidence = float(np.clip(0.5 + 0.5 * margin_score, 0.0, 0.99))
                self.last_confidence[(r, c)] = confidence
                occ[r][c] = None if label == "e" else label
                if best > 1.35 or margin_score < margin:
                    unsure.append((r, c))
        return occ, unsure, _sharp(canon) / self.sharp_ref

def occ_to_squares(occ):
    return {chess.square(c, 7 - r): occ[r][c] for r in range(8) for c in range(8)}


def board_occ(board):
    return {sq: (None if board.piece_at(sq) is None else ("w" if board.piece_at(sq).color else "b")) for sq in chess.SQUARES}


# ============================ one photo -> valid? what is on the board? ============================
@dataclass
class Reading:
    valid: bool
    reason: str
    canon: np.ndarray = None
    occ: dict = None          # chess.Square -> 'w' / 'b' / None
    unsure: set = None        # chess squares the classifier is unsure about
    confidence: dict = None   # (row, col) -> confidence indicator (not calibrated probability)


def skin_fraction(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.countNonZero(cv2.inRange(hsv, (0, 90, 40), (17, 220, 200))) / (img.shape[0] * img.shape[1])


def _refine(canon, ref):
    """Absorb a small camera shift by aligning this board image to the start photo's board image."""
    def prep(x):
        g = cv2.GaussianBlur(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (0, 0), 2)
        return cv2.resize(g, (400, 400), interpolation=cv2.INTER_AREA).astype(np.float32)
    M = np.eye(2, 3, dtype=np.float32)
    try:
        cv2.findTransformECC(prep(ref), prep(canon), M, cv2.MOTION_AFFINE,
                             (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5), None, 5)
    except cv2.error:
        return canon
    if abs(M[0, 2]) > 60 or abs(M[1, 2]) > 60:             # >0.3 square (in 400px): implausible, do not trust
        return canon
    M[:, 2] *= 2
    return cv2.warpAffine(canon, M, (800, 800), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


def read_frame(model: Appearance, geom: Located, img):
    sk = skin_fraction(img)
    if sk > SKIN_MAX:
        return Reading(False, f"a hand or arm is in the picture ({sk:.0%} skin colour)")
    canon = _refine(np.ascontiguousarray(np.rot90(_warp(img, geom.corners), geom.k)), geom.canon)
    occ, unsure, sharp = model.read(canon)
    if sharp < SHARP_MIN:
        return Reading(False, f"the picture is blurry (sharpness {sharp:.2f}; minimum {SHARP_MIN:.2f})", canon)
    if sum(v is not None for row in occ for v in row) > 32:
        return Reading(False, "too many pieces seen: the board moved or something is on it", canon)
    if len(unsure) > MAX_UNSURE:
        return Reading(False, f"{len(unsure)} squares are unclear (shadow or something in the way)", canon)
    return Reading(True, "ok", canon, occ_to_squares(occ), {chess.square(c, 7 - r) for r, c in unsure}, dict(model.last_confidence))


# ============================ the move ============================
def detect_move(board, occ, unsure=frozenset()):
    """Single legal move that explains the photo, else (None, why). Unsure squares do not vote.
    A real move changes >= 2 confident squares; more than one candidate = refuse."""
    keep = (1 << 64) - 1
    for sq in unsure:
        keep &= ~(1 << sq)
    ow = sum(1 << s for s, v in occ.items() if v == "w")
    ob = sum(1 << s for s, v in occ.items() if v == "b")
    cw, cb = board.occupied_co[chess.WHITE], board.occupied_co[chess.BLACK]
    if bin(((cw ^ ow) | (cb ^ ob)) & keep).count("1") < 2:
        return None, "no change seen (or the change is hidden in unclear squares)"
    work, outs = board.copy(stack=False), {}
    for mv in list(work.legal_moves):
        work.push(mv)
        key = (work.occupied_co[chess.WHITE], work.occupied_co[chess.BLACK])
        work.pop()
        if key not in outs or mv.promotion == chess.QUEEN:                  # promotions look identical: queen
            outs[key] = mv
    scored = sorted((bin(((w ^ ow) | (b ^ ob)) & keep).count("1"), mv.uci(), mv) for (w, b), mv in outs.items())
    if not scored or scored[0][0] > 1:
        return None, "no legal move matches the picture"
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None, f"two moves fit equally ({scored[0][1]}, {scored[1][1]})"
    return scored[0][2], "ok"
