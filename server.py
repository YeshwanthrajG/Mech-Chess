"""MechChess system: serves the dashboard + phone camera page, runs Stockfish, reads photos, drives the Arduino.
Run:  python server.py     Dashboard: https://localhost:8000     Phone: https://<this-computer-ip>:8000/camera"""
import asyncio
from contextlib import asynccontextmanager
import base64
import datetime
import ipaddress
import json
import shutil
import socket
from pathlib import Path

import chess
import chess.engine
import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

import config as C
import moves
import vision
from hardware import Hardware, HardwareError

BASE = Path(__file__).parent


class PhoneGone(Exception):
    pass


# ------------------------------------------------------------------ shared state shown on the dashboard
class Hub:
    def __init__(self):
        self.dash, self.phone, self.waiter, self.busy = set(), None, None, False
        self.s = {"system": ["Idle", "Press “Start game” when the start position is set up."],
                  "mobile": ["Not connected", "Open the camera page on the phone."],
                  "hardware": ["Not connected", ""]}
        self.prev = self.curr = None
        self.text, self.fen = "No frames yet.", ""
        self._tok = {}
        self.snap_lock = asyncio.Lock()

    def view(self):
        return {"type": "state", "status": {k: {"state": v[0], "detail": v[1]} for k, v in self.s.items()},
                "prev": self.prev, "curr": self.curr, "text": self.text, "fen": self.fen, "busy": self.busy}

    async def push(self):
        msg = json.dumps(self.view())
        for ws in list(self.dash):
            try:
                await ws.send_text(msg)
            except Exception:
                self.dash.discard(ws)

    async def set(self, who, state, detail=""):
        self.s[who] = [state, detail]
        self._tok[who] = self._tok.get(who, 0) + 1
        await self.push()

    def flash(self, who, state, detail, secs, then):
        async def run():
            await self.set(who, state, detail)
            tok = self._tok[who]
            await asyncio.sleep(secs)
            if self._tok[who] == tok:
                await self.set(who, *then)
        return asyncio.create_task(run())

    async def hold(self, who, state, detail, secs):
        await self.set(who, state, detail)
        await asyncio.sleep(secs)

    async def snap(self):
        """Request and decode one fresh JPEG from the connected phone."""
        async with self.snap_lock:
            phone = self.phone
            if phone is None:
                raise PhoneGone("The phone is not connected. Open the camera page on it.")
            loop = asyncio.get_running_loop()
            waiter = loop.create_future()
            self.waiter = waiter
            await self.set("mobile", "Capturing frame", "Taking a photo…")
            try:
                await phone.send_text('{"cmd":"snap"}')
                data = await asyncio.wait_for(waiter, 15)
            except asyncio.TimeoutError:
                await self.set("mobile", "Connected", "The phone did not send a photo in time.")
                raise PhoneGone("The phone did not send a photo in time.")
            except Exception as exc:
                raise PhoneGone("The phone disconnected while capturing a photo.") from exc
            finally:
                if self.waiter is waiter:
                    self.waiter = None
            if not data or len(data) < 1000:
                raise PhoneGone("The phone sent an empty or unusually small photo.")
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise PhoneGone("The phone sent an unreadable JPEG photo.")
            h, w = img.shape[:2]
            if w < C.MIN_FRAME_WIDTH or h < C.MIN_FRAME_HEIGHT:
                raise PhoneGone(f"The phone photo is too small ({w}x{h}).")
            self.flash("mobile", "Frame captured", f"{w}×{h} photo received", 3,
                       ("Connected", "Ready for the next photo"))
            return img


hub, hw = Hub(), Hardware()


def b64(canon):
    ok, buf = cv2.imencode(".jpg", cv2.resize(canon, (480, 480), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 82])
    return base64.b64encode(buf).decode()


def stockfish_path():
    p = C.STOCKFISH_PATH
    if p != "auto":
        if not Path(p).is_file():
            raise RuntimeError(f"Stockfish executable not found: {p}. Check STOCKFISH_PATH in config.py")
        return str(Path(p))
    for cand in (shutil.which("stockfish"), shutil.which("stockfish.exe"), "/usr/games/stockfish", "/usr/local/bin/stockfish", "/opt/homebrew/bin/stockfish"):
        if cand and Path(cand).exists():
            return cand
    raise RuntimeError("Stockfish not found. Install it and set STOCKFISH_PATH in config.py")


# ------------------------------------------------------------------ the game
class Game:
    def __init__(self):
        self.board = self.model = self.geom = self.engine = self.pending = None

    # ---- helpers
    def commit(self, canon, text):
        hub.prev, hub.curr = hub.curr, b64(canon)
        hub.text, hub.fen = text, self.board.fen()

    async def waiting(self, detail):
        await hub.set("system", "Waiting for input", detail)

    async def observe(self, tries=5, delay=1.5):
        """A VALID photo (no hand, sharp, readable) or None."""
        self.last_reason = "no photo"
        for t in range(tries):
            img = await hub.snap()
            await hub.set("system", "Processing", "Checking the photo…" if t == 0 else f"Checking the photo… (try {t + 1}/{tries})")
            rd = await asyncio.to_thread(vision.read_frame, self.model, self.geom, img)
            if rd.valid:
                return rd
            self.last_reason = rd.reason
            await hub.set("system", "Processing", f"Photo not usable: {rd.reason}. Taking another one…")
            await asyncio.sleep(delay)
        return None

    def mismatches(self, rd):
        want = vision.board_occ(self.board)
        return [chess.square_name(s) for s, v in want.items() if rd.occ[s] != v and s not in rd.unsure]

    async def ready(self):
        await hub.set("system", "Idle", "")
        await asyncio.sleep(1.2)
        await self.waiting("Your move. Make it on the board, then press “I moved”.")

    async def finish_if_over(self):
        if self.board.is_game_over(claim_draw=True):
            await hub.set("system", "Output", f"Game over: {self.board.result(claim_draw=True)}")
            return True
        return False

    # ---- commands
    async def start(self):
        """Acquire several candidate start frames; only initialise on a fully valid one."""
        tries = max(1, int(getattr(C, "START_CAPTURE_TRIES", 5)))
        delay = max(0.0, float(getattr(C, "START_CAPTURE_DELAY_S", 0.8)))
        last_reason = "No usable photo was received."
        await hub.set("system", "Processing", f"Checking the starting position (up to {tries} photos)")
        for attempt in range(1, tries + 1):
            try:
                img = await hub.snap()
            except PhoneGone as exc:
                last_reason = str(exc)
                if attempt == tries:
                    return await self.waiting(last_reason)
                await hub.set("system", "Processing", f"Camera capture failed: {last_reason} Retrying ({attempt}/{tries})…")
                await asyncio.sleep(delay)
                continue

            await hub.set("system", "Processing", f"Finding board and orientation ({attempt}/{tries})")
            loc = await asyncio.to_thread(vision.locate_board, img)
            if loc is None:
                last_reason = "Board boundary/grid not found. Check that all four board edges are inside the green guide."
            else:
                try:
                    model = vision.Appearance(loc.canon)
                    rd = await asyncio.to_thread(vision.read_frame, model, loc, img)
                    want = vision.board_occ(chess.Board())
                    mismatches = [chess.square_name(s) for s, v in want.items()
                                  if rd.occ is not None and rd.occ.get(s) != v and s not in (rd.unsure or set())]
                    if rd.valid and not mismatches and not rd.unsure:
                        self.model, self.geom, self.board, self.pending = model, loc, chess.Board(), None
                        hub.prev = hub.curr = None
                        self.commit(rd.canon, "Start position recognised. White is at the bottom of the standardised board.")
                        if not hw.connected:
                            await connect_hardware()
                        if not C.HUMAN_IS_WHITE:
                            await self.bot_turn()
                        await self.ready()
                        return
                    if not rd.valid:
                        last_reason = rd.reason
                    elif rd.unsure:
                        names = " ".join(chess.square_name(s) for s in sorted(rd.unsure))
                        last_reason = f"Uncertain squares: {names}. Keep the board still and improve focus."
                    else:
                        last_reason = "The detected pieces do not match the standard starting position: " + " ".join(mismatches)
                except vision.StartError as exc:
                    last_reason = str(exc)
            if attempt < tries:
                await hub.set("system", "Processing", f"Start photo {attempt}/{tries} rejected: {last_reason}. Retrying…")
                await asyncio.sleep(delay)

        self.board = self.model = self.geom = self.pending = None
        await self.waiting(f"Could not validate the starting position after {tries} photos. Last reason: {last_reason}")
    async def moved(self):
        if self.board is None:
            return await self.waiting("Press “Start game” first.")
        if self.pending:
            return await self.waiting("The robot's last move is not finished. Press “Retry”.")
        await hub.set("system", "Processing", "Asking the phone for a photo")
        rd = await self.observe()
        if rd is None:
            return await self.waiting(f"I could not get a usable photo ({self.last_reason}). Press “I moved” again.")
        await hub.set("system", "Processing", "Validating the board state and finding your move")
        mv, why = await asyncio.to_thread(vision.detect_move, self.board, rd.occ, rd.unsure)
        if mv is None:
            return await self.waiting(f"I could not tell your move ({why}). Fix the board, then press “I moved” again.")
        san = self.board.san(mv)
        self.board.push(mv)
        self.commit(rd.canon, f"You played {mv.uci()[:2]} → {mv.uci()[2:4]}   ({san})")
        if await self.finish_if_over():
            return
        await self.bot_turn()
        if self.pending is None and not await self.finish_if_over():
            await self.ready()

    async def bot_turn(self):
        await hub.set("system", "Connecting with Stockfish", "Choosing the next move")
        mv, score = await asyncio.to_thread(self.best_move)
        if mv.promotion not in (None, chess.QUEEN):
            mv = chess.Move(mv.from_square, mv.to_square, chess.QUEEN)
        try:
            plan = moves.plan(self.board, mv)
        except ValueError as e:
            await hub.set("hardware", "Failed", f"Cannot plan {mv.uci()}: {e}")
            return await self.waiting(f"The robot cannot make {mv.uci()} ({e}). Make it by hand, then press “I moved”… (bot move: {mv.uci()})")
        self.pending = {"move": mv, "plan": plan, "san": self.board.san(mv), "stage": "hardware"}
        await self.continue_pending()

    def best_move(self):
        r = self.engine.play(self.board, chess.engine.Limit(time=C.THINK_S))
        return r.move, None

    async def continue_pending(self):
        p = self.pending
        if p is None:
            return await self.waiting("Nothing to retry.")
        mv, plan, san = p["move"], p["plan"], p["san"]
        if p["stage"] == "hardware":
            before = vision.board_occ(self.board)
            for attempt in range(1, C.HARDWARE_TRIES + 1):
                if not hw.connected:
                    await connect_hardware()
                await hub.set("system", "Output", f"Sending {san} ({mv.uci()}) to the hardware")
                await hub.set("hardware", "Moving chess piece", f"{san}  (try {attempt}/{C.HARDWARE_TRIES})")
                try:
                    await asyncio.to_thread(hw.run, plan.lines)
                    break
                except HardwareError as e:
                    await asyncio.to_thread(hw.recover)
                    await hub.set("hardware", "Failed", f"{e}. Checking the board…")
                    rd = await self.observe(tries=3)
                    if rd is None or any(rd.occ[s] != v and s not in rd.unsure for s, v in before.items()):
                        await hub.set("hardware", "Failed", f"{e}. The board changed or cannot be read.")
                        return await self.waiting("The robot's move failed and the board is not as before. Fix the pieces (undo the half-made move), then press “Retry”.")
                    if attempt < C.HARDWARE_TRIES:
                        await hub.set("hardware", "Retrying", f"after: {e}")
                    else:
                        await hub.set("hardware", "Failed", f"{e} (gave up after {attempt} tries)")
                        return await self.waiting("The robot's move failed 3 times. Check the machine, then press “Retry”.")
            hub.flash("hardware", "Move done successfully", san, 3, ("Idle", "Waiting for input"))
            self.board.push(mv)
            await asyncio.sleep(C.SETTLE_S)
            p["stage"] = "verify"
        # verify with a fresh valid photo
        await hub.set("system", "Processing", "Checking that the piece really moved")
        rd = await self.observe()
        if rd is None:
            return await self.waiting(f"The move was sent but I could not confirm it ({self.last_reason}). Press “Retry” to check again.")
        bad = self.mismatches(rd)
        if bad:
            return await self.waiting(f"The board does not match the move {san}: check squares {' '.join(bad)}. Fix them, then press “Retry” to check again.")
        self.commit(rd.canon, f"Bot played {mv.uci()[:2]} → {mv.uci()[2:4]}   ({san})  — confirmed by photo"
                    + ("   •  " + " ".join(plan.notes) if plan.notes else ""))
        self.pending = None
        await hub.hold("system", "Output", f"Bot played {san}" + ("  —  " + " ".join(plan.notes) if plan.notes else ""), 4)
        if await self.finish_if_over():
            return
        await self.ready()

    # ---- dispatcher
    async def command(self, cmd):
        if hub.busy:
            return
        hub.busy = True
        await hub.push()
        try:
            if cmd == "start":
                await self.start()
            elif cmd == "moved":
                await self.moved()
            elif cmd == "retry":
                await self.continue_pending()
        except PhoneGone as e:
            await self.waiting(str(e))
        except Exception as e:                       # never leave the dashboard stuck
            await hub.set("system", "Waiting for input", f"Unexpected error: {type(e).__name__}: {e}")
        finally:
            hub.busy = False
            await hub.push()


game = Game()


async def connect_hardware():
    try:
        await asyncio.to_thread(hw.connect)
        await hub.set("hardware", "Connected successfully", f"on {C.SERIAL_PORT}")
        await asyncio.sleep(2)
        await hardware_idle()
    except HardwareError as e:
        await hub.set("hardware", "Not connected", str(e))


async def hardware_idle():
    if hw.origin_set:
        await hub.set("hardware", "Idle", "Waiting for input")
    else:
        await hub.set("hardware", "Connected successfully", "Origin not set: put the head on a1's lower-left corner, then press “Set origin here”.")


async def hardware_manual(msg):
    """Small setup area on the dashboard (same functions as your Mechchess.html)."""
    if hub.busy:
        return
    do = msg.get("do")
    try:
        if not hw.connected:
            await connect_hardware()
        if do == "origin":
            lines, label = None, "Set origin here"
        elif do == "servo_on":
            lines, label = [C.MAGNET_ON], "Servo on"
        elif do == "servo_off":
            lines, label = [C.MAGNET_OFF], "Servo off"
        elif do == "go_origin":
            lines, label = hw.SETUP + ["G1 X0 Y0"], "Return to origin"
        elif do == "goto":
            x, y = float(msg["x"]), float(msg["y"])
            if not (-450 <= x <= 450 and -450 <= y <= 450):
                raise HardwareError("X and Y must be between -450 and 450 mm")
            lines, label = hw.SETUP + [f"G1 X{x:g} Y{y:g}"], f"Move to X{x:g} Y{y:g}"
        else:
            return
        await hub.set("hardware", "Moving chess piece" if do in ("goto", "go_origin") else "Processing", label)
        if lines is None:
            await asyncio.to_thread(hw.set_origin)
        else:
            await asyncio.to_thread(hw.run, lines, False)
        await hub.set("hardware", "Done", label + " — acknowledged")
        await asyncio.sleep(2)
    except (HardwareError, KeyError, ValueError) as e:
        await asyncio.to_thread(hw.recover) if hw.connected else None
        await hub.set("hardware", "Failed", str(e))
        await asyncio.sleep(3)
    await hardware_idle()


async def check_mount():
    """Phone button: is the board inside the green box and recognisable?"""
    try:
        img = await hub.snap()
        loc = await asyncio.to_thread(vision.locate_board, img)
        ok = loc is not None
        text = (f"Board found ✓ (geometry score {loc.score:.2f}). Start game can perform full position validation." if ok else
                "Board grid not found. Keep all four board edges inside the green guide, reduce glare, and hold the phone steady.")
    except PhoneGone as e:
        ok, text = False, str(e)
    if hub.phone:
        await hub.phone.send_text(json.dumps({"type": "check_result", "ok": ok, "text": text}))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create and release Stockfish and hardware resources with the ASGI app."""
    game.engine = chess.engine.SimpleEngine.popen_uci(stockfish_path())
    game.engine.configure({"Skill Level": C.SKILL})
    hardware_task = asyncio.create_task(connect_hardware())
    try:
        yield
    finally:
        if not hardware_task.done():
            hardware_task.cancel()
            try:
                await hardware_task
            except asyncio.CancelledError:
                pass
        if game.engine is not None:
            try:
                await asyncio.to_thread(game.engine.quit)
            except Exception:
                pass
            game.engine = None
        hw.close()


app = FastAPI(lifespan=lifespan)

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return (BASE / "static" / "dashboard.html").read_text(encoding="utf-8")


@app.get("/camera", response_class=HTMLResponse)
async def camera():
    return (BASE / "static" / "camera.html").read_text(encoding="utf-8")


@app.websocket("/ws/dash")
async def ws_dash(ws: WebSocket):
    await ws.accept()
    hub.dash.add(ws)
    await ws.send_text(json.dumps(hub.view()))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("cmd") in ("start", "moved", "retry"):
                asyncio.create_task(game.command(msg["cmd"]))
            elif msg.get("cmd") == "hw":
                asyncio.create_task(hardware_manual(msg))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.dash.discard(ws)


@app.websocket("/ws/phone")
async def ws_phone(ws: WebSocket):
    await ws.accept()
    previous = hub.phone
    hub.phone = ws
    if previous is not None and previous is not ws:
        try:
            await previous.close(code=1000, reason="A newer camera session connected")
        except Exception:
            pass
    await hub.set("mobile", "Connected", "Phone camera connected. Keep this page open in the foreground.")
    try:
        while True:
            m = await ws.receive()
            if m.get("type") == "websocket.disconnect":
                break
            if m.get("bytes") is not None:
                if hub.waiter and not hub.waiter.done():
                    hub.waiter.set_result(m["bytes"])
            elif m.get("text"):
                try:
                    message = json.loads(m["text"])
                except json.JSONDecodeError:
                    continue
                if message.get("type") == "check":
                    asyncio.create_task(check_mount())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if hub.phone is ws:
            hub.phone = None
            if hub.waiter and not hub.waiter.done():
                hub.waiter.set_exception(PhoneGone("The phone disconnected during capture."))
            await hub.set("mobile", "Not connected", "The phone disconnected. Reopen the camera page.")

# ------------------------------------------------------------------ https (the phone camera needs it)
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def ensure_cert(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    crt, key = BASE / "cert.pem", BASE / "key.pem"
    if crt.exists() and key.exists():
        try:
            san = x509.load_pem_x509_certificate(crt.read_bytes()).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if ipaddress.ip_address(ip) in san.get_values_for_type(x509.IPAddress):
                return str(crt), str(key)
        except Exception:
            pass
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MechChess")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                                                        x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
            .sign(k, hashes.SHA256()))
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return str(crt), str(key)


if __name__ == "__main__":
    ip = lan_ip()
    crt, key = ensure_cert(ip)
    print(f"\n  Dashboard (this computer):  https://localhost:{C.PORT}")
    print(f"  Phone camera page:          https://{ip}:{C.PORT}/camera")
    print("  (the browser warns about the certificate once: Advanced -> Proceed)\n")
    uvicorn.run(app, host="0.0.0.0", port=C.PORT, ssl_keyfile=key, ssl_certfile=crt, log_level="warning")
