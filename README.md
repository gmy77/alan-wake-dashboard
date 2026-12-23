<div align="center">
  <img src="assets/icon-256.png" width="112" alt="Alan Wake Control Panel icon">
  <h1>Alan Wake Control Panel</h1>
  <p><strong>A local, safe dashboard for every hidden and visible setting of Alan Wake (2012, Epic Games Store).</strong></p>

  [![Release](https://img.shields.io/github/v/release/gmy77/alan-wake-dashboard?display_name=tag&style=flat-square&color=8b5cf6)](https://github.com/gmy77/alan-wake-dashboard/releases)
  [![CI](https://img.shields.io/github/actions/workflow/status/gmy77/alan-wake-dashboard/ci.yml?branch=main&style=flat-square&label=tests)](https://github.com/gmy77/alan-wake-dashboard/actions/workflows/ci.yml)
  ![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?style=flat-square)
  ![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib%20only-3776AB?style=flat-square&logo=python&logoColor=white)
  [![License](https://img.shields.io/github/license/gmy77/alan-wake-dashboard?style=flat-square&color=22c55e)](LICENSE)
</div>

> **Italiano:** dashboard locale (server Python + interfaccia web) per leggere e modificare tutte le opzioni nascoste e non di **Alan Wake** versione Epic Games Store: audio, sottotitoli, controlli, grafica, risoluzione, tasti e flag di avvio segreti (`-developermenu`, `-freecamera`, `-showfps`, …). Ogni scrittura crea prima un backup; i dati interni del profilo (collezionabili, progressi, campi sconosciuti) vengono preservati byte per byte.

The dashboard decodes the binary `config` file of Alan Wake (version `0x92`) at field level, turns it into normal controls, and writes it back **in place** without changing a single unknown byte. It also edits `resolution.xml`, `keybinds.xml` and the hidden launch flags in `CommandLine.txt`. Everything runs locally on `127.0.0.1`, uses only the Python standard library and has no telemetry or external requests.

This is an unofficial, fan-made companion tool. It is not affiliated with Remedy Entertainment, Epic Games or Microsoft.

## Interface

| Overview | Graphics |
|---|---|
| [![Overview](docs/screenshots/overview.png)](docs/screenshots/overview.png) | [![Graphics](docs/screenshots/graphics.png)](docs/screenshots/graphics.png) |

| Launch flags | Options |
|---|---|
| [![Launch flags](docs/screenshots/flags.png)](docs/screenshots/flags.png) | [![Options](docs/screenshots/options.png)](docs/screenshots/options.png) |

| Resolution | Internal data & backups |
|---|---|
| [![Resolution](docs/screenshots/resolution.png)](docs/screenshots/resolution.png) | [![Internal data](docs/screenshots/internal.png)](docs/screenshots/internal.png) |

More views: [keybinds](docs/screenshots/keybinds.png) · [console & cheat reference](docs/screenshots/reference.png)

## Features

- **Full `config` codec** — reads and patches the three serialized blocks of the Epic version (`0x92`) field by field, preserving collectibles, progress counters, internal lists and unknown fields byte for byte.
- **Options & audio** — music, effects, dialogue, cinematic volumes, subtitles, director commentary, vibration, vertical/horizontal inversion, controller sensitivity, mouse X/Y sensitivity, FOV, color profile string, forced English speech.
- **Graphics** — quality preset selector (Low / Medium / High / Custom) with the exact values used by the game, plus individual controls for backdrop, shadows, god rays, SSAO, MSAA, anisotropic filtering, SSAA, volumetric lights, LOD distance, draw distance and grass distance.
- **Hidden launch flags** — writes the game's own `CommandLine.txt` parser flags: `-window`, `-wN`, `-hN`, `-showfps`, `-noblur`, `-largeshadowmaps`, `-novsync`, `-nosound`, `-forcestereo`, `-forcesurround`, `-sensscale=`, `-nativekeys`, `-rigidcamera`, `-directaiming`, `-freecamera`, `-developermenu`, `-verbose`, `-gpucount=`, `-locale=`, `-cleanaccount`, `-cleancloud`. Each flag has an Italian description and a risk badge.
- **Resolution & keybinds** — edit `resolution.xml` (width, height, fullscreen) and `keybinds.xml` (per-action hex key codes) from the browser.
- **Developer reference** — lists `cheat_*`, `DEBUG_*` and menu command strings found in the executable, useful together with `-developermenu` (read-only, never applied automatically).
- **Internal data viewer** — shows the read-only parts of `config`: collectible groups, profile counters and unknown fields.
- **Crash dump awareness** — lists any `.dmp` crash files in the save folder without touching them.
- **Backup & restore** — every write first copies the current file to `backups\<file>\` with a timestamp; the UI can restore any backup (and backs up the current state first).
- **Game-running guard** — refuses to write `config`, `resolution.xml` or `keybinds.xml` while `alanwake.exe` is running, so the game cannot overwrite changes.
- **Zero dependencies** — Python standard library only; vanilla JavaScript/CSS front end.

## What the dashboard edits

| File | Location | Editable |
|---|---|---|
| `config` | `…\Remedy\AlanWake_EGS_Version\` | Player options, graphics settings, custom preset fields and the `colorprofile` string |
| `resolution.xml` | same folder | `width`, `height`, `fullscreen` |
| `keybinds.xml` | same folder | `key` value (hex key code) for every existing action |
| `CommandLine.txt` | Alan Wake install folder, next to `alanwake.exe` | Launch flags (single line, max 255 bytes) |
| `savegames\` | same folder | Not modified; open from the UI for manual backups |
| `*.dmp` | same folder | Listed on the overview, never modified or deleted |

### Graphics presets

Applying a preset writes the values below straight to `config` (with backup):

| Setting | Low | Medium | High |
|---|---|---|---|
| `graphicsquality` | 0 | 1 | 2 |
| `drawdistance` | 0.0 | 0.5 | 1.0 |
| `backdropquality` | 0 | 2 | 2 |
| `shadowquality` | 0 | 1 | 2 |
| `rendergodrays` | off | on | on |
| `godrayquality` | 2 | 2 | 2 |
| `renderssao` | off | on | on |
| `ssaoquality` | — | 0 | 3 |
| `antialiasing` / `antialiasinglevel` | on / 2x | on / 4x | on / 4x |
| `anisotropiclevel` | 0 | 4 | 8 |
| `ssaa` / `ssaaquality` | off / 0 | off / 0 | on / 2 |
| `volumetriclightquality` | 0 | 0 | 1 |
| `loddistance` | 50 | 70 | 100 |
| `grassdistance` | 15 | 20 | 25 |

The **Custom** preset (`graphicsquality = 3`) reads every individual value above plus brightness, FOV and direct aiming from the fields edited in the UI.

### Launch flags (`CommandLine.txt`)

The binary parses `CommandLine.txt` from its own folder at startup when launched without command-line arguments (up to 255 characters, CR/LF converted to NUL). Recognized flags:

| Flag | Effect | Risk |
|---|---|---|
| `-window` | Start in a window instead of fullscreen | Low |
| `-w<num>` / `-h<num>` | Window width / height (with `-window`) | Low |
| `-m<num>` | Integer parameter `M<num>` (undocumented, probably monitor index) | Medium |
| `-novsync` | Force VSync off for this launch | Low |
| `-showfps` | Show the FPS counter | Low |
| `-noblur` | Disable motion blur | Low |
| `-largeshadowmaps` | Larger shadow maps (more VRAM) | Medium |
| `-nosound` | Disable all audio | Low |
| `-forcestereo` / `-forcesurround` | Force stereo / surround output | Low |
| `-sensscale=<float>` | Scale mouse sensitivity at startup | Low |
| `-nativekeys` | Use native key codes | Low |
| `-rigidcamera` | Disable some camera effects | Medium |
| `-directaiming` | Align aiming directly with the camera | Medium |
| `-freecamera` | Enable debug free camera | High |
| `-developermenu` | Enable the developer menu | High |
| `-verbose` | Verbose logging | Medium |
| `-gpucount=<n>` | Force GPU count | Medium |
| `-locale=<code>` | Force language (`en`, `it`, `de`, `fr`, `es`, `jp`, `ko`, `cht`, `pl`, `ru`, `cz`, `esm`) | Low |
| `-cleanaccount` / `-cleancloud` | Clean local account / cloud data at startup | High |

Unknown tokens already present in `CommandLine.txt` are preserved when saving.

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or newer available as `python`
- Alan Wake (2012) original PC release, Epic Games Store edition (`alanwake.exe` 01.07)
- A modern browser (Edge, Chrome, Firefox)

## Quick start

1. Download the latest ZIP from [Releases](https://github.com/gmy77/alan-wake-dashboard/releases) and extract it to a normal folder (or clone this repository).
2. Double-click **`launch.bat`** (or the **Alan Wake Control Panel** desktop shortcut created by the installer/ZIP instructions below).
3. Accept the **UAC** prompt. Administrator rights are required because Alan Wake stores its saves in OneDrive (`Documenti\Remedy\AlanWake_EGS_Version`): without elevation the files are read-only and saving is refused with a clear message.
4. The dashboard opens at `http://127.0.0.1:8770` (if busy, the next free port is used).
5. Close the console window to stop the local server.

Manual start:

```powershell
python server.py --open
```

Without administrator rights everything is still readable, but writes return an explanatory error.

### Desktop shortcut

Create a shortcut to `launch.bat` with the icon `assets\alanwake.ico`:

```powershell
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Alan Wake Control Panel.lnk'))
$sc.TargetPath = (Resolve-Path .\launch.bat).Path
$sc.WorkingDirectory = (Get-Location).Path
$sc.IconLocation = (Resolve-Path .\assets\alanwake.ico).Path + ',0'
$sc.Save()
```

## Paths

By default the dashboard detects both folders automatically:

- **Saves** — `Remedy\AlanWake_EGS_Version` inside the user's real Documents folder (so OneDrive-redirected Documents work too), with fallbacks in `OneDrive\Documents`.
- **Game** — reads Epic's `%LOCALAPPDATA%\com.epicgames.eglv2\installations.jsonl` and picks the installation containing `alanwake.exe`.

Override them when needed:

```powershell
python server.py --save-dir "D:\Backup\AlanWake_EGS_Version" --game-dir "D:\Games\AlanWake"
```

Environment variables `AW_SAVE_DIR`, `AW_GAME_DIR`, `AW_BACKUP_DIR` and `AW_PORT` are also supported. `--version` prints the version.

## How the `config` codec works

`config` is a compact binary profile (391–392 bytes for a standard profile, version integer `0x92` at offset 0), not padding-aligned:

- `int` = little-endian `int32`, `float` = little-endian IEEE 754 `float32`;
- `bool` = 1 byte (`0`/`1`);
- `String` = `int32` length followed by raw characters (no NUL terminator);
- `List` = 1-byte count followed by elements; collectible groups are a list of `String` name + byte list.

The file contains three blocks:

1. **Player settings** — audio/video/gameplay options, color profile string, mouse sensitivity, FOV, custom graphics values and several internal lists/flags.
2. **Progress & collectibles** — read-only for the dashboard: collectible category lists (`CANPYRAMIDS`, `CHESTS`, `COCONUTSONGS`, `DLC1_ALARMCLOCKS`, `DLC1_CARDBOARDCUTOUTS`, `DLC2_NIGHTSPRINGSVIDEOGAMES`, `RADIOSHOWS`, `SIGNS`, `THERMOS`, `TVSHOWS`), profile counters and unknown fields.
3. **Graphics settings** — VSync, HUD, backdrop/shadow/god-ray/SSAO/SSAA/volumetric-light quality, MSAA, anisotropic filtering, LOD and grass distance, forced English speech and reserved fields.

Safeguards in `server.py`:

- rejects unknown config versions or files that are not consumed exactly to the last byte;
- validates every value against its allowed range/choices before writing;
- verifies the written buffer parses back to the expected values;
- never changes the file length and never touches read-only fields;
- `colorprofile` can only be edited while keeping the same string length (in-place safe edit).

The field order, presets and flag parser were derived by reverse-engineering `alanwake.exe` (`FUN_005b83b0`, `FUN_005ad460`, `FUN_005b9520`, `FUN_005b7fe0`, `FUN_0041b7b0`, `FUN_00401070`).

## Backups and restore

Every write (options, preset, resolution, keybinds, flags) first copies the current file to:

```text
backups\
  config\<timestamp>_config
  resolution\<timestamp>_resolution.xml
  keybinds\<timestamp>_keybinds.xml
  flags\<timestamp>_CommandLine.txt
```

The **Internal data & backups** page lists the latest backups per file and restores them with one click; restoring also backs up the current state first. Clearing all launch flags removes `CommandLine.txt` (or truncates it if the file cannot be deleted).

## Local security model

- HTTP server binds only to `127.0.0.1`; non-local `Host` headers are rejected.
- Every `POST` requires the custom `X-AW: 1` header and a JSON body of max 1 MB.
- Static files are served only from `web/` with path traversal checks.
- No downloads, no telemetry, no external network calls, no registry changes, no permission changes.
- The dashboard only reads/writes inside the configured save folder, game folder and its own `backups/`.

See [SECURITY.md](SECURITY.md) for reporting a vulnerability.

## Project layout

```text
alan-wake-dashboard/
├─ server.py              Python stdlib HTTP server, config codec, file editors
├─ web/
│  ├─ index.html          Single-page dashboard shell
│  ├─ app.js              Vanilla JS UI (no dependencies, no build step)
│  ├─ style.css           Dark violet theme
│  └─ favicon.ico
├─ assets/
│  ├─ alanwake.ico        Multi-size Windows icon (256…16 px)
│  └─ icon-256.png        Icon preview used in this README
├─ tools/make-icon.py     Regenerates the icon with Pillow
├─ tests/test_server.py   Unit tests (codec, presets, XML, flags, backups)
├─ launch.bat             UAC-elevated launcher for Windows
├─ docs/screenshots/      UI screenshots
├─ VERSION                Semantic version (1.0.0)
├─ LICENSE                MIT
└─ .github/workflows/ci.yml
```

## Development

```powershell
python -m unittest discover -s tests -v
node --check web/app.js
python server.py --version
python tools\make-icon.py      # requires Pillow, only to regenerate the icon
```

Runtime has no third-party Python dependencies. The CI workflow runs the unit tests and checks the JavaScript syntax on `windows-latest`.

## Notes and limitations

- Close the game before saving. The dashboard blocks writes while `alanwake.exe` is running because the game may rewrite `config` and `resolution.xml` on exit.
- The developer menu and debug commands are not triggered by the dashboard: enabling `-developermenu` and typing them in game is up to you. Save games can be affected; backups exist for `config`, not for `savegames`.
- `CommandLine.txt` only applies when the game is started without explicit command-line arguments.
- The `config` format is tied to the original 2012 Epic edition (`0x92`). A different game build/version is rejected instead of risking corruption.
- Screenshots use a clean demo profile under `C:\Users\Public\Documents`, not personal save data.

## License

Released under the [MIT License](LICENSE).

Copyright © 2026 Gimmy ([gmy77](https://github.com/gmy77)). Alan Wake and all related trademarks belong to their respective owners.
