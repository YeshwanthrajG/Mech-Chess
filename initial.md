# MechChess

You play White on a real board. A phone above the board takes photos, this program (on your laptop) reads your move,
Stockfish answers, and the Arduino/GRBL machine plays the answer. A final photo confirms the piece really moved.

    Phone camera page --Wi-Fi photo-->  Laptop (server.py)  --USB G-code-->  Arduino (GRBL-Servo)
                                         Dashboard in the laptop browser      <-- ok / error --

## One-time setup
1. Python 3.10+ and: `pip install -r requirements.txt`
2. Stockfish: Windows - download from stockfishchess.org and put the full path in `config.py` (STOCKFISH_PATH);
   macOS `brew install stockfish`; Ubuntu `sudo apt install stockfish` (then "auto" finds it).
3. Open `config.py`: set `SERIAL_PORT` (e.g. COM3). Everything else is already set for 56 mm squares and your servo (`M3 S254` / `M5`).
   Close Arduino Serial Monitor / UGS / your old Mechchess.html - only one program may use the port.

## Every session
1. `python server.py`  -> it prints two web addresses.
2. Laptop browser: open the Dashboard address. Phone (same Wi-Fi): open the Phone address.
   Both browsers warn about the certificate once: Advanced -> Proceed. Allow the camera on the phone.
3. Mount the phone above the board. Move it until the board's edges touch the green box. Tap "Check board position":
   it should say "Board found".
4. Hardware: in the dashboard's Hardware card open "Hardware setup", move the head to the OUTER lower-left corner of
   square a1 (use "Go to X,Y" from where it is), press "Set origin here". (Board: white's side nearest Y=0, a-file at X=0.)
5. Put all 32 pieces on the start squares, press "Start game". Make your move, press "I moved". Repeat.
   If something fails the dashboard says what and which button to press ("Retry" / "I moved").

If your machine's X or Y runs the opposite way, flip MIRROR_X / MIRROR_Y in `config.py`.
No machine yet? Set `SERIAL_PORT = "SIMULATE"` to try everything with a pretend Arduino.
