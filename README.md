# EmuBridge

EmuBridge is a fullscreen game library for PlayStation 2, GameCube, Wii, Xbox,
and Xbox 360. Browse and launch your games with a controller, keyboard, or
mouse, and find new games to try in the **For You** tab.

![EmuBridge library showing games from several consoles](images/EmuBridge.png)

## Getting started on Linux

### 1. Install and configure your emulators

Install the emulator for each console you want to play. Open each emulator on
its own, configure your controller and any required system files, and make
sure you can launch a game there first.

| Console | Emulator and setup | Default Linux command | Game folder |
| --- | --- | --- | --- |
| PlayStation 2 | [PCSX2 setup guide](https://pcsx2.net/docs/setup/running/) | `pcsx2` | `Games/ps2/` |
| GameCube | [Dolphin downloads](https://dolphin-emu.org/download/) | `dolphin-emu` | `Games/gamecube/` |
| Wii | [Dolphin downloads](https://dolphin-emu.org/download/) | `dolphin-emu` | `Games/wii/` |
| Xbox | [xemu downloads](https://xemu.app/docs/download/) and [required files](https://xemu.app/docs/required-files/) | `xemu` | `Games/xbox/` |
| Xbox 360 | [Xenia Canary quickstart](https://github.com/xenia-canary/xenia-canary/wiki/Quickstart) | `xenia` | `Games/xbox360/` |

PCSX2 needs a PS2 BIOS dump. xemu needs an MCPX boot ROM, a flash ROM (BIOS),
and a hard disk image. In Dolphin, configure a **Standard Controller** for
GameCube games and an **Emulated Wii Remote** for Wii games if you're using a
gamepad.

EmuBridge looks for emulator commands on your `PATH` and recognizes the Linux
Flatpaks for PCSX2, Dolphin, and xemu. If it can't find an emulator, set its
`exe` entry in [`config.py`](config.py) to the full path to the executable or
AppImage. An AppImage must have execute permission.

### 2. Add your games

In the EmuBridge project folder, create the game folders you need from the table
above and copy your game images into them. For example, a PS2 game might be at
`Games/ps2/My Game.iso`. EmuBridge scans these folders and their subfolders when
it starts. If you keep your games elsewhere, point `rom_dirs` in
[`config.py`](config.py) to your existing folders.

### 3. Start EmuBridge

With Python 3 and its `venv` module available, open a terminal in the EmuBridge
project folder (the one containing `main.py`) and run the following commands.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

On later runs, use `.venv/bin/python main.py` from the same folder. In the
**All** tab, select a game and press **Enter** or click its card to play. If the
library is empty, check the folder names and the game's file extension against
`rom_dirs` and `extensions` in [`config.py`](config.py), then restart EmuBridge.

## Controls

| Action | Xbox controller | Switch Pro controller | Keyboard |
| --- | --- | --- | --- |
| Move | D-pad or left stick | D-pad or left stick | Arrow keys or WASD |
| Select | A | B | Enter or Space |
| Back or open the quit prompt | B | A | Esc or Backspace |
| Switch tabs | LB / RB | L / R | Page Up / Page Down or `[` / `]` |
| Sort library or refresh recommendations | Y | X | Tab or Q |
| Refresh the game library | X | — | X |
| Close the running game | Hold Back + Start for one second | Hold Minus + Plus for one second | Use the emulator's quit controls |

With a mouse, click tabs, game cards, or the **Sort** button. Scroll the library
with the mouse wheel.

## For You

Open **For You** to discover games based on your play history. EmuBridge shows
highly rated games when it can't match your play history to its catalog. After
playing a few games, select **Refresh** to update the recommendations. Selecting
a recommendation opens it in your browser.

![For You tab showing recommended games and why they were picked](images/recommender.png)

## Development

Run the test suite from the project folder.

```bash
.venv/bin/python -m unittest discover tests
```

- [`main.py`](main.py) runs the application loop and manages the scene stack.
- [`scenes.py`](scenes.py) defines the library and quit prompt.
- [`input_system.py`](input_system.py) maps keyboard and controller input to actions.
- [`ui_grid.py`](ui_grid.py) handles grid layout, selection, and scrolling.
- [`library.py`](library.py) scans your game folders, tracks play history, and launches games.
