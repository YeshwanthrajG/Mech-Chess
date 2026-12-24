# MechChess --- Installation, Setup, Running and Validation Guide

This guide covers the Windows setup used for the MechChess project, from
installing dependencies to validating the board through a real
mobile-phone camera.

> **Recommended first test:** use the phone camera and Stockfish with
> `SERIAL_PORT = "SIMULATE"`. This exercises the software workflow
> without moving the physical gantry.

------------------------------------------------------------------------

## 1. System overview

MechChess connects three components:

1.  **Laptop:** runs the Python/FastAPI server, OpenCV vision
    processing, `python-chess`, Stockfish and the dashboard.
2.  **Mobile phone:** opens a secure camera page in its browser and
    sends a still image when the laptop requests one.
3.  **Hardware:** an Arduino/GRBL-controlled XY gantry and magnet move
    the computer's selected piece. Hardware can be simulated during
    initial testing.

The phone and laptop must be on the same Wi-Fi network for the normal
camera connection.

## 2. Project folder

Extract the project ZIP into a folder. The examples in this guide use:

``` powershell
F:\ChessBot\New\mechchess
```

Your folder should contain the main files and folders, including:

``` text
mechchess/
├── server.py
├── vision.py
├── moves.py
├── hardware.py
├── config.py
├── requirements.txt
├── test_vision.py
└── static/
    ├── dashboard.html
    └── camera.html
```

If your project is in a different location, replace the example path in
the commands below.

## 3. Install Python

Use Python 3.12 if available for this setup. During installation from
the official Python installer, enable **Add Python to PATH**.

Check the installed version:

``` powershell
py --version
py -0p
```

If Python 3.12 is installed, this should work:

``` powershell
py -3.12 --version
```

If it is not installed, install Python 3.12 before continuing. Do not
assume that `py -3.12` will work if the launcher reports that no
matching runtime is installed.

## 4. Open PowerShell in the project folder

``` powershell
cd "F:\ChessBot\New\mechchess"
```

Check that the project files are present:

``` powershell
dir
```

## 5. Create and activate the virtual environment

Create the environment once:

``` powershell
py -3.12 -m venv .venv
```

Activate it:

``` powershell
.\.venv\Scripts\Activate.ps1
```

The prompt should now begin with `(.venv)`.

If PowerShell blocks activation, allow scripts for this PowerShell
process only, then activate again:

``` powershell
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
```

Whenever you open a **new** PowerShell window, go to the project folder
and activate the environment again.

## 6. Install Python dependencies

With `(.venv)` active, run:

``` powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Wait for installation to finish. If a package installation fails, keep
the complete error output for troubleshooting.

Check that Python is using the virtual environment:

``` powershell
python --version
python -m pip --version
```

## 7. Install Stockfish

Download the Windows Stockfish build from the official Stockfish
website, extract it, and locate the actual `.exe` file.

This setup uses the following example path:

``` text
F:\ChessBot\stockfish-windows-x86-64-universal\stockfish\stockfish-windows-x86-64-universal.exe
```

Confirm that the file exists:

``` powershell
Test-Path "F:\ChessBot\stockfish-windows-x86-64-universal\stockfish\stockfish-windows-x86-64-universal.exe"
```

Expected output:

``` text
True
```

If it prints `False`, find the actual executable and update the path in
`config.py`.

## 8. Configure MechChess for safe software testing

Open the configuration file:

``` powershell
notepad config.py
```

Set the Stockfish path to the actual executable. On Windows, use a raw
string (`r"..."`) so backslashes are interpreted correctly:

``` python
STOCKFISH_PATH = r"F:\ChessBot\stockfish-windows-x86-64-universal\stockfish\stockfish-windows-x86-64-universal.exe"
```

For initial testing without the physical gantry, set:

``` python
SERIAL_PORT = "SIMULATE"
```

Save `config.py`.

**Important:** `SIMULATE` is not a physical hardware test. It does not
move the real gantry. Do not change to a real COM port until the machine
has been checked safely.

## 9. Optional: validate a saved board image first

This is an offline vision test. It does not require the phone or the
server.

Use the actual path to your chessboard image:

``` powershell
python test_vision.py "F:\ChessBot\New\mechchess\initial.jpeg"
```

For the initial image already tested in this project, the reported
output was:

``` text
Image: 1596x1600
Board found; geometry score=2.179; rotation=0 degrees
Frame valid: True; reason=ok
Uncertain squares: 0
Start-position mismatches (excluding uncertain): []
Saved canonical board: F:\ChessBot\New\mechchess\initial_canonical.png
```

The canonical image is saved at the path printed by the test. Open it
and visually confirm that the full 8×8 board is present, correctly
oriented, and not clipped.

This result validates that particular saved image only. It does not yet
validate the live phone-camera connection.

## 10. Start the MechChess server

Make sure: - The virtual environment is active (`(.venv)` is visible). -
`config.py` contains the correct Stockfish path. -
`SERIAL_PORT = "SIMULATE"` for this first test.

Start the server:

``` powershell
python server.py
```

Keep this terminal open while using MechChess. The server prints two
addresses similar to:

``` text
Dashboard (this computer): https://localhost:8000
Phone camera page:          https://192.168.1.23:8000/camera
```

The IP address shown on your computer may be different. **Use the exact
phone URL printed by your server**, not the example address above.

If Windows Firewall asks, allow Python on private networks.

## 11. Open the laptop dashboard

On the laptop, open Chrome or Edge and visit:

``` text
https://localhost:8000
```

The server uses a self-generated HTTPS certificate. The browser may show
a privacy/certificate warning. For this local development setup, use the
browser's **Advanced** option and proceed to the local address.

The dashboard should load. Before connecting the phone, the mobile
status may say `Not connected`; that is expected.

## 12. Connect the mobile phone camera

1.  Connect the phone and laptop to the same Wi-Fi network.

2.  On the phone, open Chrome (Android) or a compatible browser.

3.  Enter the exact camera URL printed by the server, for example:

    ``` text
    https://192.168.1.23:8000/camera
    ```

4.  Accept the local certificate warning if prompted.

5.  Allow camera permission.

6.  Keep the camera page open and in the foreground. Prevent the phone
    from locking during testing.

The phone page should show the camera preview and its green framing
guide. Position the phone so the whole chessboard fills the guide. Keep
the phone steady and avoid glare, strong shadows, hands, and objects
covering squares.

The laptop dashboard should change the mobile-camera status to
`Connected` (or an equivalent connection-success message).

If the phone cannot connect: - Confirm both devices are on the same
Wi-Fi network. - Avoid guest Wi-Fi networks that isolate devices. -
Allow Python through Windows Firewall on private networks. - Recheck the
IP address printed by the server. - Keep the phone browser in the
foreground and reload the camera page.

## 13. Check the board position

Set up all 32 chess pieces in the standard starting position. Remove
hands and other objects from the board.

On the laptop dashboard, press **Check board position**.

The system should request a still image from the phone. The dashboard
should show a captured/valid frame and report that the start position
was recognised. Inspect the standardised board image: White should be at
the bottom.

If the position is not accepted: - Make sure all 32 pieces are on their
correct starting squares. - Ensure the board edges fit inside the
phone's green guide. - Improve lighting and reduce reflections. - Keep
the phone fixed and the board unobstructed. - Press **Check board
position** again.

Do not start a game until the start position is accepted.

## 14. Test one complete human-versus-engine turn

Keep `SERIAL_PORT = "SIMULATE"`.

1.  Confirm the dashboard has accepted the starting position.
2.  Make one legal chess move by hand. For example, move the white pawn
    from **e2 to e4**.
3.  Remove your hand completely from the board.
4.  On the dashboard, press **I moved**.
5.  Wait while the system captures a photo, validates the board, and
    identifies the move.
6.  Check the dashboard's move text and board images.
7.  Stockfish should choose a reply.
8.  In simulation mode, the hardware layer simulates the reply; the
    physical chess piece will **not** move.
9.  The software may request a confirmation image. Since the simulated
    gantry did not physically move the piece, do not interpret a missing
    physical move as a successful physical robot action.

For a complete physical robot turn, the real Arduino/gantry must be
connected and configured correctly. Follow the hardware commissioning
procedure in the project documentation before enabling it.

## 15. What counts as validated output?

Use these checkpoints to record the test result.

### A. Offline image validation

A successful result for the tested photograph includes: - Image loaded
successfully. - Board found. - `Frame valid: True`. -
`Uncertain squares: 0` (for the previously tested sample). - No
start-position mismatches. - Canonical board image saved and visually
correct.

### B. Live phone-camera validation

A successful camera connection includes: - Phone page opens using the
server's camera URL. - Camera permission is granted. - Dashboard reports
the mobile camera as `Connected`. - A requested capture reaches the
laptop. - The dashboard displays the captured/standardised board frame.

### C. Live starting-position validation

A successful starting-position check includes: - All 64 squares are
represented in the detected board. - The start position is recognised. -
White is oriented at the bottom of the standardised image. - The
dashboard reports no start-position error.

### D. Human move recognition

After a legal human move: - The dashboard accepts the new board image. -
It identifies exactly one legal move. - The move text and board state
update. - The FEN reflects the updated chess position.

If the image is ambiguous or does not correspond to exactly one legal
move, the system should refuse to guess. Correct the board and try
again.

### E. Engine and hardware validation

-   Stockfish should return a legal reply.
-   With `SERIAL_PORT = "SIMULATE"`, only the simulated hardware
    workflow is tested.
-   Physical movement is validated only after connecting the actual
    Arduino/gantry and confirming that the piece reaches the expected
    square.
-   A successful simulated response is **not** proof that the physical
    machine is calibrated or safe.

## 16. Stop the server

Return to the PowerShell window running `python server.py` and press:

``` text
Ctrl+C
```

Close the phone camera tab when finished.

## 17. Running MechChess next time

You do not need to recreate the virtual environment or reinstall
packages every time.

Open PowerShell and run:

``` powershell
cd "F:\ChessBot\New\mechchess"
.\.venv\Scripts\Activate.ps1
python server.py
```

Then: 1. Open `https://localhost:8000` on the laptop. 2. Open the
printed `/camera` URL on the phone. 3. Check the board position. 4.
Start or continue the test as appropriate.

## 18. Troubleshooting

  ----------------------------------------------------------------------------------
  Symptom                             Checks and action
  ----------------------------------- ----------------------------------------------
  `py -3.12` cannot find Python       Install Python 3.12, or use the Python version
                                      for which the project environment was created.

  PowerShell refuses environment      Run
  activation                          `Set-ExecutionPolicy -Scope Process Bypass`,
                                      then activate again.

  `No module named ...`               Activate `.venv` and run
                                      `python -m pip install -r requirements.txt`.

  Stockfish executable not found      Check the `.exe` path in `config.py` and
                                      verify it with `Test-Path`.

  Phone cannot open `/camera`         Check same Wi-Fi, correct laptop IP, Windows
                                      Firewall and local certificate warning.

  Dashboard says mobile not connected Keep the phone page open in the foreground;
                                      reload it and check Wi-Fi.

  Phone does not send a photo in time Prevent screen lock/backgrounding; reload the
                                      camera page and retry.

  Board not found                     Make the board fill the green guide; check
                                      focus, lighting and all board edges.

  Start position not clear            Reduce glare/shadows, improve lighting and
                                      verify piece placement.

  Move not recognised                 Finish exactly one legal move, remove your
                                      hand, and press **I moved** again.

  `COM3` cannot be opened             Keep `SIMULATE` for software-only testing. For
                                      hardware, identify the actual COM port in
                                      Device Manager and close other serial
                                      applications.

  `WinError 10054` / connection reset The phone/browser may have reloaded, lost
                                      Wi-Fi or gone into the background. Reopen
                                      `/camera` and reconnect.
  ----------------------------------------------------------------------------------

## 19. Before enabling physical hardware

Do not switch from simulation to a real COM port until all of the
following have been checked:

-   Correct Arduino COM port identified in Windows Device Manager.
-   Arduino is running the expected GRBL firmware and communicates at
    the configured baud rate (the documented setup uses 115200).
-   No other program is holding the serial port.
-   Machine origin and coordinate directions verified.
-   Travel limits and emergency stop checked.
-   Magnet/servo polarity and engage/release commands checked.
-   First movement tested with the board clear and under direct
    supervision.

Only then set `SERIAL_PORT` to the actual port (for example, `"COM3"` if
that is the port shown on your computer), save `config.py`, and restart
the server.

------------------------------------------------------------------------

## Validation record

Fill this in when testing:

  -----------------------------------------------------------------------
  Test                    Result                  Notes
  ----------------------- ----------------------- -----------------------
  Python environment      Pending                 
  installed                                       

  Dependencies installed  Pending                 

  Stockfish path verified Pending                 

  Offline image test      Passed for the supplied 1596×1600; geometry
                          sample                  score 2.179; valid;
                                                  zero uncertain squares

  Server starts           Pending                 

  Laptop dashboard opens  Pending                 

  Phone camera connects   Pending                 

  Live frame captured     Pending                 

  Starting position       Pending                 
  recognised                                      

  Human move identified   Pending                 

  Stockfish reply         Pending                 
  generated                                       

  Simulated hardware      Pending                 
  workflow                                        

  Physical gantry         Not tested by           Requires hardware
  movement                simulation              commissioning
  -----------------------------------------------------------------------

**Current known result:** the supplied static starting-position
photograph passed the offline `test_vision.py` check. Live phone
capture, Stockfish integration on the user's machine, and physical
gantry movement must be tested separately using the steps above.
