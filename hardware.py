"""The Arduino (GRBL). Every line waits for 'ok' - that reply is the take-back signal."""
import time

import config as C


class HardwareError(Exception):
    pass


class FakeGrbl:
    """Stands in for the Arduino when SERIAL_PORT = "SIMULATE". Answers 'ok' to everything."""
    is_open = True

    def __init__(self):
        self.out, self.fail_next, self.log = [], None, []

    def write(self, data):
        if data == b"\x18":
            self.out += [b"\r\n", b"Grbl 1.1h ['$' for help]\r\n"]
            return
        if data == b"?":
            self.out.append(b"<Idle|MPos:0.000,0.000,0.000|FS:0,0>\r\n")
            return
        for line in data.decode().splitlines():
            self.log.append(line)
            if self.fail_next and line.startswith(self.fail_next):
                self.fail_next = None
                self.out.append(b"error:20\r\n")
            else:
                self.out.append(b"ok\r\n")

    def readline(self):
        if self.out:
            return self.out.pop(0)
        time.sleep(0.01)
        return b""

    def reset_input_buffer(self):
        self.out.clear()

    def close(self):
        self.is_open = False


class Hardware:
    SETUP = ["G21", "G90", f"F{C.FEED}"]          # the same set-up lines as your Mechchess.html

    def __init__(self):
        self.ser = None
        self.origin_set = False                   # the head must be put on a1's corner and "Set origin here" pressed

    @property
    def connected(self):
        return self.ser is not None and getattr(self.ser, "is_open", False)

    def _wait(self, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            raw = self.ser.readline()
            if raw:
                text = raw.decode("ascii", "replace").strip()
                if text and test(text):
                    return text
        return None

    def connect(self):
        try:
            if C.SERIAL_PORT == "SIMULATE":
                self.ser = FakeGrbl()
            else:
                import serial
                self.ser = serial.Serial(C.SERIAL_PORT, C.BAUD, timeout=0.1)
            self.ser.write(b"\x18")                                       # soft reset
        except Exception as e:
            self.ser = None
            raise HardwareError(f"cannot open {C.SERIAL_PORT}: {e}")
        if self._wait(lambda t: t.startswith("Grbl"), 5) is None:
            self.close()
            raise HardwareError(f"the Arduino on {C.SERIAL_PORT} did not answer (wrong port, or Serial Monitor/UGS still open?)")
        self.origin_set = C.SERIAL_PORT == "SIMULATE"                     # a reset forgets the origin on a real machine

    def _send(self, line, timeout=20):
        self.ser.reset_input_buffer()
        self.ser.write((line + "\n").encode())
        reply = self._wait(lambda t: t == "ok" or t.startswith("error") or t.startswith("ALARM"), timeout)
        if reply is None:
            raise HardwareError(f"no reply to '{line}' (timeout)")
        if reply != "ok":
            raise HardwareError(f"{reply} on '{line}'")

    def _wait_idle(self, timeout=90):
        """'ok' only means a line was QUEUED. Wait until GRBL reports Idle so the move has really finished."""
        end = time.time() + timeout
        while time.time() < end:
            self.ser.write(b"?")
            st = self._wait(lambda t: t.startswith("<"), 1)
            if st and "Idle" in st:
                return
            time.sleep(0.15)
        raise HardwareError("the machine did not stop moving (never reported Idle)")

    def run(self, lines, need_origin=True):
        if not self.connected:
            raise HardwareError("hardware not connected")
        if need_origin and not self.origin_set:
            raise HardwareError("origin not set: put the head on the lower-left corner of a1 and press 'Set origin here'")
        try:
            for line in lines:
                self._send(line)
            self._wait_idle()
        except HardwareError:
            self.release()
            raise
        except Exception as e:
            self.release()
            raise HardwareError(f"serial failure: {e}")

    def set_origin(self):
        self.run(self.SETUP + ["G92 X0 Y0"], need_origin=False)
        self.origin_set = True

    def release(self):
        try:
            self.ser.write((C.MAGNET_OFF + "\n").encode())
        except Exception:
            pass

    def recover(self):
        """After an error: magnet off, let the machine finish what is queued. Only if it will not stop is the controller
        reset - and then the position is lost, so the origin must be set again."""
        try:
            self.release()
            try:
                self._wait_idle(10)
            except HardwareError:
                self.ser.write(b"\x18")
                self._wait(lambda t: t.startswith("Grbl"), 3)
                if C.SERIAL_PORT != "SIMULATE":
                    self.origin_set = False
        except Exception:
            pass

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass
        self.ser = None
