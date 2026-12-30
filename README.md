# Half-Life 2 subtitle fix

Stops subtitles and closed captions disappearing when you have many Workshop
addons enabled.

Works on **Windows**, **Linux** and **Proton** (including Steam Deck). Not macOS.

## Install

You need [Python](https://www.python.org/downloads/) 3.6 or newer. Download
`hl2_subtitle_fix.py` from this page and close the game.

**Windows:** double-click the file, or in a terminal in its folder run:

```
python hl2_subtitle_fix.py
```

**Linux and Steam Deck:** in a terminal in its folder run:

```bash
python3 hl2_subtitle_fix.py
```

| Option | What it does |
| --- | --- |
| (none) | Apply the fix |
| `--status` | Show whether it is applied |
| `--restore` | Undo it |
| `--game "path/to/Half-Life 2"` | Use this game folder, if it isn't found automatically |

A game update or "Verify integrity of game files" removes the fix. Run it again
afterwards.

## What it changes

It edits a few bytes in each of the game's two client files (`client.dll` or
`client.so`, in `hl2_complete/bin` and `hl2/bin`) and saves each original next to
it with `.orig` added.
Your addons, saves and settings are not touched. If the game's code doesn't match
what the fix expects, the script says so and changes nothing.

Use it at your own risk: it modifies a game binary.

## Why subtitles break

`CHudCloseCaption::InitCaptionDictionary`
([hud_closecaption.cpp](https://github.com/ValveSoftware/source-sdk-2013/blob/master/src/game/client/hud_closecaption.cpp))
reads the list of everything the game has mounted into a 4096-character buffer,
then looks in each entry for the caption files. Workshop addons go at the front of
the list and the game's own folders near the end, so enough addons push the
captions off it. The number of addons it takes depends on how long your Steam
library path is.

The script enlarges the buffer to 65536 characters. A Workshop addon or `custom`
folder can't do this, because they can't change game code.

Valve bug report: [ValveSoftware/Source-1-Games#6671](https://github.com/ValveSoftware/Source-1-Games/issues/6671)

## Tested on

| Version | How |
| --- | --- |
| Native Linux, Steam build 19307283 | In-game, on CachyOS with 47 addons |
| Windows files | In-game through Proton, on CachyOS |

## Development

```bash
python3 -m unittest discover tests
```

Not affiliated with Valve. No game files are included.
