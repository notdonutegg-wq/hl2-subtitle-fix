#!/usr/bin/env python3
"""Fix Half-Life 2 subtitles disappearing when many addons are enabled.

The game lists everything it has mounted into a 4096-byte buffer before looking
for the caption files. Workshop addons come first in that list, so with enough of
them the folders holding the captions are cut off. This enlarges the buffer to
64 KiB in the game's client.dll (Windows, Proton) or client.so (native Linux).

    python hl2_subtitle_fix.py             apply the fix
    python hl2_subtitle_fix.py --status    show whether it is applied
    python hl2_subtitle_fix.py --restore   undo it

On Linux the command is python3.
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

OLD_SIZE, NEW_SIZE = 0x1000, 0x10000


def dword(value):
    return struct.pack("<i", value)


def linux_build():
    """client.so: GCC, `sub esp`, with the GetSearchPath call copied five times."""
    def code(frame, offset, size):
        return [(b"\x81\xec" + dword(frame), 1),      # sub esp, frame
                (b"\x8d\x9d" + dword(offset), 5),     # lea ebx, [ebp+offset]
                (b"\x68" + dword(size), 5)]           # push size
    return (0xC00,
            code(0x119C, -0x101C, OLD_SIZE),
            code(0x119C + NEW_SIZE, -0x11A8 - NEW_SIZE, NEW_SIZE))


def windows_build():
    """client.dll: MSVC, frame size passed to the stack probe in eax."""
    def code(frame, offset, size):
        return [(b"\xb8" + dword(frame) + b"\xe8", 1),  # mov eax, frame; call __chkstk
                (b"\x8d\x95" + dword(offset), 1),       # lea edx, [ebp+offset]
                (b"\x8d\x85" + dword(offset), 1),       # lea eax, [ebp+offset]
                (b"\x68" + dword(size), 1)]             # push size
    extra = NEW_SIZE - OLD_SIZE
    return (0x300,
            code(0x1144, -0x1144, OLD_SIZE),
            code(0x1144 + extra, -0x1144 - extra, NEW_SIZE))


BUILDS = {"client.so": linux_build(), "client.dll": windows_build()}


def find_all(data, needle, start, end):
    hits, i = [], data.find(needle, start, end)
    while i != -1:
        hits.append(i)
        i = data.find(needle, i + len(needle), end)
    return hits


def locate(data, span, code):
    """Return the offsets of each instruction if exactly one function matches."""
    matches = []
    anchor, _ = code[0]
    for start in find_all(data, anchor, 0, len(data)):
        offsets = [find_all(data, needle, start, start + span) for needle, _ in code]
        if all(len(found) == count for found, (_, count) in zip(offsets, code)):
            matches.append(offsets)
    return matches[0] if len(matches) == 1 else None


def convert(data, span, source, target):
    offsets = locate(data, span, source)
    if offsets is None:
        return None
    out = bytearray(data)
    for found, (new, _) in zip(offsets, target):
        for at in found:
            out[at:at + len(new)] = new
    return bytes(out)


def state(data, span, original, patched):
    """'original', 'patched', or None for a version this doesn't know."""
    if locate(data, span, original) is not None:
        return "original"
    if locate(data, span, patched) is not None:
        return "patched"
    return None


STEAM_ROOTS = (
    ".local/share/Steam",
    ".steam/steam",
    ".steam/root",
    ".steam/debian-installation",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",   # Flatpak
    ".var/app/com.valvesoftware.Steam/data/Steam",           # older Flatpak
    "snap/steam/common/.local/share/Steam",                  # Snap
)
# Steam launches the game as hl2_complete, which has its own client file.
# The one in hl2 is only used when starting with -game hl2.
GAME_FOLDERS = ("hl2_complete", "hl2")


def windows_steam_roots():
    roots = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            roots.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except (ImportError, OSError):
        pass
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(variable):
            roots.append(Path(os.environ[variable]) / "Steam")
    return roots


def default_steam_roots():
    if os.name == "nt":
        return windows_steam_roots()
    return [Path.home() / root for root in STEAM_ROOTS]


def find_games(roots):
    """Return every Half-Life 2 folder in every Steam library under roots."""
    games = []
    for root in roots:
        steam = root / "steamapps"
        libraries = [steam]
        vdf = steam / "libraryfolders.vdf"
        if vdf.is_file():
            for line in vdf.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.split('"')
                if len(parts) >= 4 and parts[1] == "path":
                    # Backslashes are doubled in this file.
                    libraries.append(Path(parts[3].replace("\\\\", "\\")) / "steamapps")
        for library in libraries:
            game = library / "common" / "Half-Life 2"
            if game.is_dir() and game.resolve() not in games:
                games.append(game.resolve())
    return games


def clients_in(game):
    clients = [game / folder / "bin" / name for folder in GAME_FOLDERS for name in BUILDS]
    return [client for client in clients if client.is_file()]


def game_is_running():
    if os.name == "nt":
        try:
            tasks = subprocess.check_output(["tasklist"], universal_newlines=True,
                                            errors="replace")
        except (OSError, subprocess.CalledProcessError):
            return False
        return any(line.lower().startswith(("hl2.exe ", "hl2_complete.exe "))
                   for line in tasks.splitlines())
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text().strip() in ("hl2_linux", "hl2.exe"):
                return True
        except OSError:
            pass
    return False


def replace_file(path, data):
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(data)
        shutil.copymode(str(path), str(temp))
        os.replace(str(temp), str(path))
    finally:
        if temp.exists():
            temp.unlink()


def handle(client, args):
    """Apply, check or undo the fix for one file. False if it isn't recognised."""
    build = BUILDS.get(client.name.lower().replace("_hl2", ""))
    data = client.read_bytes()
    current = state(data, *build) if build else None
    if current is None:
        print("Unrecognised game version, nothing changed: {}".format(client))
        return False
    span, original, patched = build

    if args.status:
        print("Fix is {}applied: {}".format("" if current == "patched" else "not ", client))
    elif args.restore:
        if current == "patched":
            # Reverse the edit in place, so a stale backup can't undo a game update.
            replace_file(client, convert(data, span, patched, original))
            print("Restored {}".format(client))
        else:
            print("Nothing to restore: {}".format(client))
    elif current == "patched":
        print("Fix is already applied: {}".format(client))
    else:
        backup = client.with_name(client.name + ".orig")
        shutil.copy2(str(client), str(backup))
        replace_file(client, convert(data, span, original, patched))
        print("Fixed {}\nBackup: {}".format(client, backup))
    return True


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true")
    action.add_argument("--restore", action="store_true")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--game", type=Path,
                        help='your "Half-Life 2" folder, if it isn\'t found automatically')
    target.add_argument("--client", type=Path, help="one client.dll or client.so to patch")
    args = parser.parse_args(argv)

    if args.client:
        clients = [args.client] if args.client.is_file() else []
    else:
        games = [args.game] if args.game else find_games(default_steam_roots())
        clients = [client for game in games for client in clients_in(game)]
    if not clients:
        print("Could not find Half-Life 2. Point to it with:\n"
              '  --game "path/to/steamapps/common/Half-Life 2"')
        return 1

    if not args.status and game_is_running():
        print("Half-Life 2 seems to be running. Close it, or restart it afterwards.")
    failed = False
    for client in clients:
        try:
            failed |= not handle(client, args)
        except OSError as error:
            print("Could not update {}: {}\nIs the game still running?".format(client, error))
            failed = True
    return 1 if failed else 0


def main():
    code = run()
    # Keep the window open when the script was double-clicked on Windows.
    if os.name == "nt" and len(sys.argv) == 1 and sys.stdin and sys.stdin.isatty():
        input("\nPress Enter to close.")
    sys.exit(code)


if __name__ == "__main__":
    main()
