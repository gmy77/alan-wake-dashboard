#!/usr/bin/env python3
"""
Alan Wake Control Panel - server locale.

Dashboard web per leggere e modificare le opzioni di Alan Wake (EGS):
- decodifica e modifica byte-per-byte del file binario `config` (opzioni gioco,
  grafica e profilo) preservando tutti i campi sconosciuti;
- editor di `resolution.xml` e `keybinds.xml`;
- gestione dei flag di avvio nascosti tramite `CommandLine.txt` nella cartella
  del gioco;
- backup automatico di ogni file prima di ogni scrittura e possibilita' di
  ripristino.

Solo libreria standard di Python. Ascolta su 127.0.0.1.
La cartella salvataggi di Alan Wake (OneDrive) e' scrivibile solo con permessi
di amministratore: avviare con `launch.bat` (richiede UAC) per salvare.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

APP_NAME = "Alan Wake Control Panel"
APP_VERSION = "1.0.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
BACKUP_DIR = os.environ.get("AW_BACKUP_DIR") or os.path.join(BASE_DIR, "backups")


def _expand_path(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(path))


def _documents_dir() -> str:
    """Cartella Documenti dell'utente (anche se ridiretta su OneDrive)."""
    if os.name == "nt":
        try:
            import winreg  # type: ignore[import-not-found]
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
                if isinstance(value, str) and value:
                    return _expand_path(value)
        except OSError:
            pass
    return os.path.join(_expand_path("~"), "Documents")


def _candidate_save_dirs() -> list[str]:
    home = _expand_path("~")
    docs = _documents_dir()
    raw = [
        os.path.join(docs, "Remedy", "AlanWake_EGS_Version"),
        os.path.join(home, "OneDrive", "Documenti", "Remedy", "AlanWake_EGS_Version"),
        os.path.join(home, "OneDrive", "Documents", "Remedy", "AlanWake_EGS_Version"),
        os.path.join(home, "Documents", "Remedy", "AlanWake_EGS_Version"),
    ]
    out: list[str] = []
    seen: set[str] = set()
    for cand in raw:
        norm = os.path.normcase(os.path.abspath(cand))
        if norm not in seen:
            seen.add(norm)
            out.append(os.path.abspath(cand))
    return out


def _detect_epic_game_dir() -> str | None:
    """Trova l'installazione di Alan Wake (2012) leggendo il manifest di Epic."""
    local = os.environ.get("LOCALAPPDATA") or os.path.join(_expand_path("~"), "AppData", "Local")
    manifest = os.path.join(local, "com.epicgames.eglv2", "installations.jsonl")
    found: list[str] = []
    try:
        with open(manifest, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict) or entry.get("deleted"):
                    continue
                directory = entry.get("dir")
                if not isinstance(directory, str) or not directory:
                    continue
                if not os.path.isfile(os.path.join(directory, "alanwake.exe")):
                    continue
                if directory not in found:
                    found.append(directory)
    except OSError:
        return None
    return found[-1] if found else None


def _candidate_game_dirs() -> list[str]:
    home = _expand_path("~")
    out: list[str] = []
    detected = _detect_epic_game_dir()
    if detected:
        out.append(detected)
    for cand in (
        os.path.join(home, "Epic Games", "AlanWake"),
        os.path.join("C:\\Program Files", "Epic Games", "AlanWake"),
        os.path.join("C:\\Program Files (x86)", "Epic Games", "AlanWake"),
    ):
        norm = os.path.normcase(os.path.abspath(cand))
        if all(os.path.normcase(os.path.abspath(x)) != norm for x in out):
            out.append(cand)
    return out


def _pick_existing(candidates: list[str]) -> str:
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return candidates[0]


DEFAULT_SAVE_DIR = _pick_existing(_candidate_save_dirs())
DEFAULT_GAME_DIR = _pick_existing(_candidate_game_dirs())
SAVE_DIR = os.environ.get("AW_SAVE_DIR") or DEFAULT_SAVE_DIR
GAME_DIR = os.environ.get("AW_GAME_DIR") or DEFAULT_GAME_DIR

CONFIG_PATH = os.path.join(SAVE_DIR, "config")
RESOLUTION_PATH = os.path.join(SAVE_DIR, "resolution.xml")
KEYBINDS_PATH = os.path.join(SAVE_DIR, "keybinds.xml")
COMMANDLINE_PATH = os.path.join(GAME_DIR, "CommandLine.txt")

CONFIG_VERSION = 0x92
COMMANDLINE_MAX_BYTES = 255

# File gestiti dalla dashboard: chiave -> (etichetta, percorso)
MANAGED_FILES = {
    "config": ("config", CONFIG_PATH),
    "resolution": ("resolution", RESOLUTION_PATH),
    "keybinds": ("keyboard", KEYBINDS_PATH),
    "flags": ("flags", COMMANDLINE_PATH),
}


def set_paths(save_dir: str | None = None, game_dir: str | None = None, backup_dir: str | None = None) -> None:
    """Riconfigura i percorsi (usato da CLI e test)."""
    global SAVE_DIR, GAME_DIR, BACKUP_DIR, CONFIG_PATH, RESOLUTION_PATH, KEYBINDS_PATH, COMMANDLINE_PATH, MANAGED_FILES
    if save_dir:
        SAVE_DIR = os.path.abspath(_expand_path(save_dir))
    if game_dir:
        GAME_DIR = os.path.abspath(_expand_path(game_dir))
    if backup_dir:
        BACKUP_DIR = os.path.abspath(_expand_path(backup_dir))
    CONFIG_PATH = os.path.join(SAVE_DIR, "config")
    RESOLUTION_PATH = os.path.join(SAVE_DIR, "resolution.xml")
    KEYBINDS_PATH = os.path.join(SAVE_DIR, "keybinds.xml")
    COMMANDLINE_PATH = os.path.join(GAME_DIR, "CommandLine.txt")
    MANAGED_FILES = {
        "config": ("config", CONFIG_PATH),
        "resolution": ("resolution", RESOLUTION_PATH),
        "keybinds": ("keyboard", KEYBINDS_PATH),
        "flags": ("flags", COMMANDLINE_PATH),
    }


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------------------------------------------------------------------------
# Metadati delle opzioni (decodificati da alanwake.exe con REA/Ghidra)
# ---------------------------------------------------------------------------
#
# Ordine esatto dei campi nel file `config` (versione 0x92), ricavato dalle
# funzioni di lettura/scrittura:
#   FUN_005b83b0 / FUN_005b7a90  -> blocco impostazioni giocatore
#   FUN_005ad460 / FUN_005abf20  -> blocco progressi/collezionabili
#   FUN_005b9520 / FUN_005b7fe0  -> blocco opzioni grafiche e vsync
#
# I nomi dei campi vengono dai binding menu (FUN_0041ede0 / FUN_0041fe40) e dal
# parser dei flag (FUN_00401070).

FIELD_DEFS: dict[str, dict] = {
    # ----- Blocco impostazioni giocatore -----
    "commentary": {
        "label": "Commento del regista", "section": "audio", "tier": "visible",
        "kind": "bool", "default": False,
        "help": "Attiva i commenti audio del regista (voce menu 'commentary').",
    },
    "brightness": {
        "label": "Luminosita'", "section": "video", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.5,
        "help": "Slider 'brightness' del menu video (0-1).",
    },
    "subtitles": {
        "label": "Sottotitoli", "section": "gameplay", "tier": "visible",
        "kind": "bool", "default": False,
        "help": "Voce menu 'subtitles'. Il default dipende dalla lingua (0 per l'italiano).",
    },
    "music": {
        "label": "Volume musica", "section": "audio", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 1.0,
        "help": "Volume musica (0-1).",
    },
    "effects": {
        "label": "Volume effetti", "section": "audio", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 1.0,
        "help": "Volume effetti sonori (0-1).",
    },
    "speech": {
        "label": "Volume dialoghi", "section": "audio", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 1.0,
        "help": "Volume voci/dialoghi (0-1).",
    },
    "cinematic": {
        "label": "Volume cinematiche", "section": "audio", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 1.0,
        "help": "Volume delle sequenze cinematiche (0-1).",
    },
    "vertical": {
        "label": "Inverti asse verticale (vertical)", "section": "gameplay", "tier": "visible",
        "kind": "bool", "default": False,
        "help": "Voce menu 'vertical' (inversione verticale).",
    },
    "horizontal": {
        "label": "Inverti asse orizzontale (horizontal)", "section": "gameplay", "tier": "visible",
        "kind": "bool", "default": False,
        "help": "Voce menu 'horizontal' (inversione orizzontale).",
    },
    "sensitivity": {
        "label": "Sensibilita' (pad)", "section": "gameplay", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 1.0,
        "help": "Voce menu 'sensitivity' (0-1).",
    },
    "vibration": {
        "label": "Vibrazione controller", "section": "gameplay", "tier": "visible",
        "kind": "bool", "default": False,
        "help": "Voce menu 'vibration'.",
    },
    "schema": {
        "label": "Schema controlli (schemafoot / schemadrive)", "section": "gameplay", "tier": "advanced",
        "kind": "int", "min": 0, "max": 3, "default": 0,
        "choices": [
            {"value": 0, "label": "0 - nessuno"},
            {"value": 1, "label": "1 - schemafoot"},
            {"value": 2, "label": "2 - schemadrive"},
            {"value": 3, "label": "3 - entrambi"},
        ],
        "help": "Intero letto dal menu come bit 0 = schemafoot, bit 1 = schemadrive.",
    },
    "colorprofile": {
        "label": "Profilo colore / preset (stringa)", "section": "gameplay", "tier": "advanced",
        "kind": "string", "default": "default",
        "help": "Stringa salvata nel profilo (valore attuale: 'default'). Modificabile solo mantenendo la stessa lunghezza.",
    },
    "mousesensitivityx": {
        "label": "Sensibilita' mouse X", "section": "gameplay", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.5,
        "help": "Slider 'mousesensitivityx' (0-1).",
    },
    "mousesensitivityy": {
        "label": "Sensibilita' mouse Y", "section": "gameplay", "tier": "visible",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.5,
        "help": "Slider 'mousesensitivityy' (0-1).",
    },
    "drawdistance": {
        "label": "Distanza di disegno (personalizzata)", "section": "video", "tier": "advanced",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.0,
        "help": "Voce 'drawdistance' (0-1) usata dal preset Personalizzata.",
    },
    "graphicsquality": {
        "label": "Qualita' grafica (preset)", "section": "video", "tier": "visible",
        "kind": "int", "min": 0, "max": 3, "default": 3,
        "choices": [
            {"value": 0, "label": "0 - Bassa"},
            {"value": 1, "label": "1 - Media"},
            {"value": 2, "label": "2 - Alta"},
            {"value": 3, "label": "3 - Personalizzata"},
        ],
        "help": "Indice preset (switch di FUN_0041b7b0: 0/1/2 preset, 3 personalizzato).",
    },
    "fov": {
        "label": "Campo visivo (FOV)", "section": "video", "tier": "advanced",
        "kind": "float", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.5,
        "help": "Slider 'fov' (valore normalizzato 0-1, non in gradi).",
    },
    "directaiming": {
        "label": "Mira diretta (directaiming)", "section": "gameplay", "tier": "hidden",
        "kind": "bool", "default": False,
        "help": "Voce 'directaiming' (presente anche come flag di avvio -directaiming).",
    },
    # ----- Blocco grafico (dopo i collezionabili) -----
    "vsync": {
        "label": "VSync", "section": "video", "tier": "visible",
        "kind": "int", "min": 0, "max": 1, "default": 0,
        "choices": [{"value": 0, "label": "Off"}, {"value": 1, "label": "On"}],
        "help": "Sincronia verticale (menu 'vsync').",
    },
    "hud": {
        "label": "HUD (interfaccia in gioco)", "section": "video", "tier": "visible",
        "kind": "bool", "default": True,
        "help": "Voce 'hud' (MENU_VIDEO_PC_HUD): mostra/nasconde l'HUD.",
    },
    "backdropquality": {
        "label": "Qualita' scenario (backdropquality)", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 2, "default": 2,
        "choices": [{"value": 0, "label": "0 - Bassa"}, {"value": 1, "label": "1 - Media"}, {"value": 2, "label": "2 - Alta"}],
        "help": "Voce 'backdropquality' del preset Personalizzata.",
    },
    "shadowquality": {
        "label": "Qualita' ombre (shadowquality)", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 2, "default": 2,
        "choices": [{"value": 0, "label": "0"}, {"value": 1, "label": "1"}, {"value": 2, "label": "2"}],
        "help": "Voce 'shadowquality' (0-2).",
    },
    "godrayquality": {
        "label": "Qualita' god rays (godrayquality)", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 2, "default": 2,
        "choices": [{"value": 0, "label": "0"}, {"value": 1, "label": "1"}, {"value": 2, "label": "2"}],
        "help": "Valore memorizzato 0-2; i preset lo fissano a 2 e accendono/spegnono con 'God rays attivi'.",
    },
    "rendergodrays": {
        "label": "God rays attivi", "section": "video", "tier": "advanced",
        "kind": "bool", "default": True,
        "help": "Flag RenderGodrays (0 = disattivati).",
    },
    "ssaoquality": {
        "label": "Qualita' SSAO (ssaoquality)", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 3, "default": 3,
        "choices": [{"value": 0, "label": "0 - Bassa"}, {"value": 1, "label": "1"}, {"value": 2, "label": "2"}, {"value": 3, "label": "3 - Alta"}],
        "help": "Valore SSAOQuality: il preset Alta usa 3, Media 0.",
    },
    "renderssao": {
        "label": "SSAO attivo", "section": "video", "tier": "advanced",
        "kind": "bool", "default": True,
        "help": "Flag RenderSSAO.",
    },
    "antialiasing": {
        "label": "Antialiasing MSAA attivo", "section": "video", "tier": "advanced",
        "kind": "bool", "default": True,
        "help": "Flag Antialiasing.",
    },
    "antialiasinglevel": {
        "label": "Livello MSAA", "section": "video", "tier": "advanced",
        "kind": "int", "min": 2, "max": 8, "default": 4,
        "choices": [{"value": 2, "label": "2x"}, {"value": 4, "label": "4x"}, {"value": 8, "label": "8x"}],
        "help": "AntialiasingLevel (2, 4 o 8).",
    },
    "anisotropiclevel": {
        "label": "Filtro anisotropico", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 16, "default": 8,
        "choices": [
            {"value": 0, "label": "Off"}, {"value": 2, "label": "2x"}, {"value": 4, "label": "4x"},
            {"value": 8, "label": "8x"}, {"value": 16, "label": "16x"},
        ],
        "help": "AnisotropicLevel: 0, 2, 4, 8, 16.",
    },
    "ssaa": {
        "label": "SSAA (Screen Space AA) attivo", "section": "video", "tier": "advanced",
        "kind": "bool", "default": True,
        "help": "Flag ScreenSpaceAntialiasing.",
    },
    "ssaaquality": {
        "label": "Qualita' SSAA", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 2, "default": 2,
        "choices": [{"value": 0, "label": "0"}, {"value": 1, "label": "1"}, {"value": 2, "label": "2"}],
        "help": "ScreenSpaceAntialiasingQuality (0-2).",
    },
    "volumetriclightquality": {
        "label": "Qualita' luci volumetriche", "section": "video", "tier": "advanced",
        "kind": "int", "min": 0, "max": 1, "default": 1,
        "choices": [{"value": 0, "label": "0 - Bassa"}, {"value": 1, "label": "1 - Alta"}],
        "help": "VolumetricLightQuality (0-1; il valore 2 viene mappato a 1).",
    },
    "loddistance": {
        "label": "Distanza LOD", "section": "video", "tier": "advanced",
        "kind": "float", "min": 50.0, "max": 100.0, "step": 1.0, "default": 50.0,
        "help": "Slider 'loddistance': nel menu vale LOD/50 - 1 (range 50-100).",
    },
    "force_english": {
        "label": "Forza parlato in inglese (force_english)", "section": "audio", "tier": "advanced",
        "kind": "bool", "default": False,
        "help": "Voce menu 'force_english' (condizionale): usa sempre il doppiaggio inglese.",
    },
    "grassdistance": {
        "label": "Distanza erba", "section": "video", "tier": "advanced",
        "kind": "float", "min": 0.0, "max": 100.0, "step": 0.5, "default": 20.0,
        "help": "Slider 'grassdistance'; nei preset va da 15 a 25.",
    },
}

# Sequenza esatta dei campi nel file config, con il tipo.
# "reserved" = dati non modificabili; "list*" = liste binarie interne.
CONFIG_SEQUENCE: list[tuple[str, str]] = [
    # --- blocco impostazioni giocatore ---
    ("commentary", "bool"),
    ("brightness", "float"),
    ("subtitles", "bool"),
    ("music", "float"),
    ("effects", "float"),
    ("speech", "float"),
    ("cinematic", "float"),
    ("vertical", "bool"),
    ("horizontal", "bool"),
    ("sensitivity", "float"),
    ("vibration", "bool"),
    ("schema", "int"),
    ("colorprofile", "string"),
    ("mousesensitivityx", "float"),
    ("mousesensitivityy", "float"),
    ("list_a1", "bytelist"),
    ("list_a2", "bytelist"),
    ("list_a3", "bytelist"),
    ("list_a4", "ushortlist"),
    ("list_a5", "bytelist"),
    ("unknown_flag_134", "bool"),
    ("unknown_flag_135", "bool"),
    ("unknown_byte_208", "uint8"),
    ("drawdistance", "float"),
    ("graphicsquality", "int"),
    ("fov", "float"),
    ("directaiming", "bool"),
    # --- blocco progressi / collezionabili (sola lettura) ---
    ("profile_list_18", "bytelist"),
    ("profile_list_38", "bytelist"),
    ("collectible_groups", "groups"),
    ("profile_ints", "ints11"),
    ("profile_list_78", "bytelist"),
    # --- blocco opzioni grafiche ---
    ("vsync", "int"),
    ("hud", "bool"),
    ("backdropquality", "int"),
    ("shadowquality", "int"),
    ("godrayquality", "int"),
    ("ssaoquality", "int"),
    ("antialiasing", "bool"),
    ("antialiasinglevel", "int"),
    ("anisotropiclevel", "int"),
    ("ssaa", "bool"),
    ("ssaaquality", "int"),
    ("rendergodrays", "bool"),
    ("renderssao", "bool"),
    ("volumetriclightquality", "int"),
    ("loddistance", "float"),
    ("force_english", "bool"),
    ("reserved_floats", "floats2"),
    ("reserved_ints", "ints8"),
    ("grassdistance", "float"),
]

READONLY_IDS = {
    "list_a1", "list_a2", "list_a3", "list_a4", "list_a5",
    "unknown_flag_134", "unknown_flag_135", "unknown_byte_208",
    "profile_list_18", "profile_list_38", "collectible_groups",
    "profile_ints", "profile_list_78",
    "reserved_floats", "reserved_ints",
}


# ---------------------------------------------------------------------------
# Codec del file config
# ---------------------------------------------------------------------------

class ConfigError(Exception):
    pass


def parse_config(data: bytes) -> dict:
    """Decodifica il file `config` e restituisce campi con offset e valori."""
    p = 0
    n = len(data)

    def need(cnt: int) -> None:
        if p + cnt > n:
            raise ConfigError(f"file config troncato all'offset {p} (servono {cnt} byte)")

    def rd(cnt: int) -> bytes:
        nonlocal p
        need(cnt)
        b = data[p:p + cnt]
        p += cnt
        return b

    def r_bool() -> bool:
        return rd(1)[0] != 0

    def r_int() -> int:
        return struct.unpack("<i", rd(4))[0]

    def r_float() -> float:
        return struct.unpack("<f", rd(4))[0]

    def r_byte() -> int:
        return rd(1)[0]

    def r_string() -> str:
        ln = r_int()
        if ln < 0 or ln > 4096:
            raise ConfigError(f"stringa di lunghezza non valida ({ln}) a offset {p - 4}")
        return rd(ln).decode("latin1")

    fields: dict[str, dict] = {}
    model = {"version": None, "fields": fields, "length": n}

    version = r_int()
    model["version"] = version
    if version != CONFIG_VERSION:
        raise ConfigError(
            f"versione config 0x{version:x} non supportata (attesa 0x{CONFIG_VERSION:x})"
        )

    for fid, kind in CONFIG_SEQUENCE:
        start = p
        if kind == "bool":
            val = r_bool()
        elif kind == "uint8":
            val = r_byte()
        elif kind == "int":
            val = r_int()
        elif kind == "float":
            val = r_float()
        elif kind == "string":
            val = r_string()
        elif kind == "bytelist":
            cnt = rd(1)[0]
            vals = list(rd(cnt))
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "values": vals}
            continue
        elif kind == "ushortlist":
            cnt = rd(1)[0]
            raw = rd(2 * cnt)
            vals = list(struct.unpack(f"<{cnt}H", raw)) if cnt else []
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "values": vals}
            continue
        elif kind == "groups":
            ng = rd(1)[0]
            groups = []
            for _ in range(ng):
                name = r_string()
                cnt = rd(1)[0]
                vals = list(rd(cnt))
                groups.append({"name": name, "values": vals})
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "groups": groups}
            continue
        elif kind == "ints11":
            vals = [r_int() for _ in range(11)]
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "values": vals}
            continue
        elif kind == "floats2":
            vals = [r_float(), r_float()]
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "values": vals}
            continue
        elif kind == "ints8":
            vals = [r_int() for _ in range(8)]
            fields[fid] = {"offset": start, "size": p - start, "kind": kind, "values": vals}
            continue
        else:
            raise ConfigError(f"tipo campo sconosciuto: {kind}")
        fields[fid] = {"offset": start, "size": p - start, "kind": kind, "value": val}

    if p != n:
        raise ConfigError(
            f"config non riconosciuto: letti {p} byte su {n} (versione 0x{version:x})"
        )
    return model


def _coerce_value(fid: str, raw_value, current_value):
    """Valida e converte un valore inviato dalla UI per il campo fid."""
    meta = FIELD_DEFS.get(fid)
    if meta is None:
        raise ApiError(400, f"Opzione '{fid}' non modificabile")
    kind = meta["kind"]
    if kind == "bool":
        if isinstance(raw_value, bool):
            return raw_value
        if raw_value in (0, 1):
            return bool(raw_value)
        if isinstance(raw_value, str) and raw_value.lower() in ("true", "false", "1", "0"):
            return raw_value.lower() in ("true", "1")
        raise ApiError(400, f"Valore booleano non valido per '{fid}'")
    if kind == "int":
        try:
            if isinstance(raw_value, bool):
                raise ValueError
            f = float(raw_value)
            iv = int(f)
            if iv != f:
                raise ValueError
        except (TypeError, ValueError):
            raise ApiError(400, f"Valore intero non valido per '{fid}'")
        choices = meta.get("choices")
        if choices is not None:
            allowed = {c["value"] for c in choices}
            if iv not in allowed:
                raise ApiError(400, f"'{fid}': valore {iv} non ammesso (ammessi: {sorted(allowed)})")
        elif not (meta.get("min", -10**9) <= iv <= meta.get("max", 10**9)):
            raise ApiError(400, f"'{fid}': valore {iv} fuori range")
        return iv
    if kind == "float":
        try:
            if isinstance(raw_value, bool):
                raise ValueError
            f = float(raw_value)
        except (TypeError, ValueError):
            raise ApiError(400, f"Valore numerico non valido per '{fid}'")
        if not math.isfinite(f):
            raise ApiError(400, f"'{fid}': valore non finito")
        lo, hi = meta.get("min", -1e9), meta.get("max", 1e9)
        if f < lo - 1e-6 or f > hi + 1e-6:
            raise ApiError(400, f"'{fid}': valore {f} fuori range ({lo}-{hi})")
        return max(lo, min(hi, f))
    if kind == "string":
        if not isinstance(raw_value, str):
            raise ApiError(400, f"'{fid}': stringa non valida")
        try:
            enc = raw_value.encode("latin1")
        except UnicodeEncodeError:
            raise ApiError(400, f"'{fid}': solo caratteri ASCII/latin1")
        if len(enc) != len(str(current_value).encode("latin1")):
            raise ApiError(
                400,
                f"'{fid}': la lunghezza deve restare {len(str(current_value))} caratteri "
                "(modifica in-place sicura)",
            )
        if b"\x00" in enc:
            raise ApiError(400, f"'{fid}': carattere NUL non ammesso")
        return raw_value
    raise ApiError(400, f"'{fid}': tipo non modificabile")


def patch_config(data: bytes, changes: dict) -> tuple[bytes, dict]:
    """Applica modifiche in-place a una copia del file config.

    Ritorna (nuovi_byte, valori_finali). Solleva ApiError/ConfigError se qualcosa
    non torna. La lunghezza del file non cambia mai.
    """
    model = parse_config(data)
    fields = model["fields"]
    out = bytearray(data)
    applied: dict = {}
    for fid, raw_value in changes.items():
        if fid in READONLY_IDS:
            raise ApiError(400, f"'{fid}' e' in sola lettura")
        meta = FIELD_DEFS.get(fid)
        if meta is None:
            raise ApiError(400, f"Opzione sconosciuta '{fid}'")
        fld = fields.get(fid)
        if fld is None:
            raise ApiError(400, f"Campo '{fid}' assente nel file")
        current = fld["value"]
        val = _coerce_value(fid, raw_value, current)
        off = fld["offset"]
        if meta["kind"] == "bool":
            out[off] = 1 if val else 0
        elif meta["kind"] == "int":
            struct.pack_into("<i", out, off, int(val))
        elif meta["kind"] == "float":
            struct.pack_into("<f", out, off, float(val))
        elif meta["kind"] == "string":
            enc = val.encode("latin1")
            out[off + 4:off + 4 + len(enc)] = enc
        applied[fid] = val
    # verifica di non aver rotto nulla
    new_model = parse_config(bytes(out))
    for fid, val in applied.items():
        now = new_model["fields"][fid]["value"]
        if meta_kind := FIELD_DEFS[fid]["kind"]:
            if meta_kind == "float":
                if abs(float(now) - float(val)) > max(1e-4, abs(float(val)) * 1e-4):
                    raise ApiError(500, f"Verifica fallita sul campo '{fid}'")
            elif now != val:
                raise ApiError(500, f"Verifica fallita sul campo '{fid}'")
    return bytes(out), applied


# Preset grafici ricavati da FUN_0041b7b0 (case 0, 1, 2)
GRAPHICS_PRESETS = {
    "low": {
        "label": "Bassa",
        "values": {
            "graphicsquality": 0, "drawdistance": 0.0,
            "backdropquality": 0, "shadowquality": 0, "rendergodrays": False,
            "godrayquality": 2, "renderssao": False,
            "antialiasing": True, "antialiasinglevel": 2, "anisotropiclevel": 0,
            "ssaa": False, "ssaaquality": 0, "volumetriclightquality": 0,
            "loddistance": 50.0, "grassdistance": 15.0,
        },
    },
    "medium": {
        "label": "Media",
        "values": {
            "graphicsquality": 1, "drawdistance": 0.5,
            "backdropquality": 2, "shadowquality": 1, "rendergodrays": True,
            "godrayquality": 2, "renderssao": True, "ssaoquality": 0,
            "antialiasing": True, "antialiasinglevel": 4, "anisotropiclevel": 4,
            "ssaa": False, "ssaaquality": 0, "volumetriclightquality": 0,
            "loddistance": 70.0, "grassdistance": 20.0,
        },
    },
    "high": {
        "label": "Alta",
        "values": {
            "graphicsquality": 2, "drawdistance": 1.0,
            "backdropquality": 2, "shadowquality": 2, "rendergodrays": True,
            "godrayquality": 2, "renderssao": True, "ssaoquality": 3,
            "antialiasing": True, "antialiasinglevel": 4, "anisotropiclevel": 8,
            "ssaa": True, "ssaaquality": 2, "volumetriclightquality": 1,
            "loddistance": 100.0, "grassdistance": 25.0,
        },
    },
}


# ---------------------------------------------------------------------------
# Flag di avvio (FUN_00401070) -> CommandLine.txt
# ---------------------------------------------------------------------------

FLAG_DEFS: list[dict] = [
    # Video / finestra
    {"id": "window", "flag": "window", "kind": "bool", "category": "Video e finestra",
     "label": "Finestra (window)", "help": "Avvia il gioco in finestra invece che a schermo intero.",
     "risk": "basso"},
    {"id": "w", "flag": "w{value}", "kind": "int", "category": "Video e finestra",
     "label": "Larghezza finestra (W<num>)", "arg": "num", "min": 320, "max": 7680, "placeholder": "es. 1280",
     "help": "Imposta la larghezza della finestra (solo con -window).",
     "risk": "basso"},
    {"id": "h", "flag": "h{value}", "kind": "int", "category": "Video e finestra",
     "label": "Altezza finestra (H<num>)", "arg": "num", "min": 200, "max": 4320, "placeholder": "es. 720",
     "help": "Imposta l'altezza della finestra (solo con -window).",
     "risk": "basso"},
    {"id": "m", "flag": "m{value}", "kind": "int", "category": "Video e finestra",
     "label": "Parametro M<num>", "arg": "num", "min": 0, "max": 16, "placeholder": "0-16",
     "help": "Flag M<num> letto dal parser (valore intero). Uso non documentato: probabile indice monitor.",
     "risk": "medio"},
    {"id": "novsync", "flag": "novsync", "kind": "bool", "category": "Video e finestra",
     "label": "Disattiva VSync (novsync)", "help": "Forza VSync off solo per questo avvio.",
     "risk": "basso"},
    {"id": "showfps", "flag": "showfps", "kind": "bool", "category": "Video e finestra",
     "label": "Mostra FPS (showfps)", "help": "Mostra il contatore FPS a schermo.",
     "risk": "basso"},
    {"id": "noblur", "flag": "noblur", "kind": "bool", "category": "Video e finestra",
     "label": "Niente motion blur (noblur)", "help": "Disattiva il motion blur.",
     "risk": "basso"},
    {"id": "largeshadowmaps", "flag": "largeshadowmaps", "kind": "bool", "category": "Video e finestra",
     "label": "Shadow map grandi (largeshadowmaps)", "help": "Aumenta la risoluzione delle shadow map (piu' VRAM).",
     "risk": "medio"},
    # Audio
    {"id": "nosound", "flag": "nosound", "kind": "bool", "category": "Audio",
     "label": "Nessun audio (nosound)", "help": "Disattiva completamente l'audio.",
     "risk": "basso"},
    {"id": "forcestereo", "flag": "forcestereo", "kind": "bool", "category": "Audio",
     "label": "Forza stereo (forcestereo)", "help": "Forza l'output stereo.",
     "risk": "basso"},
    {"id": "forcesurround", "flag": "forcesurround", "kind": "bool", "category": "Audio",
     "label": "Forza surround (forcesurround)", "help": "Forza l'output surround.",
     "risk": "basso"},
    # Input e camera
    {"id": "sensscale", "flag": "sensscale={value}", "kind": "float", "category": "Input e camera",
     "label": "Moltiplicatore sensibilita' (sensscale=)", "arg": "float", "min": 0.01, "max": 10.0,
     "placeholder": "es. 1.5",
     "help": "Scala la sensibilita' del mouse di avvio (sscanf %f).",
     "risk": "basso"},
    {"id": "nativekeys", "flag": "nativekeys", "kind": "bool", "category": "Input e camera",
     "label": "Tasti nativi (nativekeys)", "help": "Usa i codici tasto nativi.",
     "risk": "basso"},
    {"id": "rigidcamera", "flag": "rigidcamera", "kind": "bool", "category": "Input e camera",
     "label": "Camera rigida (rigidcamera)", "help": "Disattiva alcuni effetti di camera.",
     "risk": "medio"},
    {"id": "directaiming", "flag": "directaiming", "kind": "bool", "category": "Input e camera",
     "label": "Mira diretta (directaiming)", "help": "Allinea la mira direttamente alla camera.",
     "risk": "medio"},
    {"id": "freecamera", "flag": "freecamera", "kind": "bool", "category": "Sviluppo e debug",
     "label": "Camera libera (freecamera)", "help": "Abilita la camera libera di debug.",
     "risk": "alto"},
    # Sviluppo / debug
    {"id": "developermenu", "flag": "developermenu", "kind": "bool", "category": "Sviluppo e debug",
     "label": "Menu sviluppatore (developermenu)", "help": "Abilita il menu sviluppatore (opzioni nascoste/cheat).",
     "risk": "alto"},
    {"id": "verbose", "flag": "verbose", "kind": "bool", "category": "Sviluppo e debug",
     "label": "Log dettagliato (verbose)", "help": "Scrive log verbosi.",
     "risk": "medio"},
    {"id": "gpucount", "flag": "gpucount={value}", "kind": "int", "category": "Sviluppo e debug",
     "label": "Numero GPU (gpucount=)", "arg": "num", "min": 0, "max": 64, "placeholder": "es. 1",
     "help": "Forza il numero di GPU usate.",
     "risk": "medio"},
    # Lingua
    {"id": "locale", "flag": "locale={value}", "kind": "choice", "category": "Lingua",
     "label": "Lingua forzata (locale=)", "arg": "code",
     "choices": ["", "en", "it", "de", "fr", "es", "jp", "ko", "cht", "pl", "ru", "cz", "esm"],
     "help": "Forza la lingua all'avvio (cartelle in data/config/locale_config.xml).",
     "risk": "basso"},
    # Dati / account
    {"id": "cleanaccount", "flag": "cleanaccount", "kind": "bool", "category": "Dati e account",
     "label": "Pulisci account (cleanaccount)", "help": "Pulisce i dati account locali all'avvio.",
     "risk": "alto"},
    {"id": "cleancloud", "flag": "cleancloud", "kind": "bool", "category": "Dati e account",
     "label": "Pulisci cloud (cleancloud)", "help": "Pulisce i dati cloud all'avvio.",
     "risk": "alto"},
]


def parse_commandline_text(text: str) -> tuple[dict, list[str]]:
    """Interpreta il contenuto di CommandLine.txt / riga di comando."""
    tokens = [t for t in text.replace("\r", " ").replace("\n", " ").split(" ") if t]
    values: dict = {}
    unknown: list[str] = []
    for tok in tokens:
        body = tok[1:] if tok[:1] in ("-", "/") else None
        if body is None:
            unknown.append(tok)
            continue
        matched = False
        for fd in FLAG_DEFS:
            fid = fd["id"]
            if fd["kind"] == "bool":
                if body.lower() == fd["flag"].lower():
                    values[fid] = True
                    matched = True
                    break
            elif fid == "locale":
                if body.lower().startswith("locale="):
                    code = body.split("=", 1)[1]
                    values[fid] = code
                    matched = True
                    break
            elif fid == "gpucount":
                if body.lower().startswith("gpucount="):
                    try:
                        values[fid] = int(body.split("=", 1)[1])
                    except ValueError:
                        unknown.append(tok)
                    matched = True
                    break
            elif fid == "sensscale":
                if body.lower().startswith("sensscale="):
                    try:
                        values[fid] = float(body.split("=", 1)[1])
                    except ValueError:
                        unknown.append(tok)
                    matched = True
                    break
            elif fid in ("w", "h", "m"):
                prefix = fid
                if body[:1].lower() == prefix and body[1:].isdigit():
                    values[fid] = int(body[1:])
                    matched = True
                    break
        if not matched:
            if tok not in unknown:
                unknown.append(tok)
    return values, unknown


def build_commandline_text(values: dict, unknown_tokens: list[str] | None = None) -> str:
    """Costruisce il contenuto di CommandLine.txt dai valori dei flag."""
    parts: list[str] = []
    for fd in FLAG_DEFS:
        fid = fd["id"]
        v = values.get(fid)
        if v is None or v is False or v == "":
            continue
        if fd["kind"] == "bool":
            if v is True or v == 1:
                parts.append("-" + fd["flag"])
        elif fid == "locale":
            if isinstance(v, str) and v.strip():
                code = v.strip()
                if not re.fullmatch(r"[A-Za-z0-9_]+", code):
                    raise ApiError(400, "Codice lingua non valido")
                parts.append(f"-locale={code}")
        elif fid == "gpucount":
            parts.append(f"-gpucount={int(v)}")
        elif fid == "sensscale":
            fv = float(v)
            if not math.isfinite(fv) or fv <= 0:
                raise ApiError(400, "sensscale deve essere un numero positivo")
            parts.append(f"-sensscale={fv:g}")
        elif fid in ("w", "h", "m"):
            parts.append(f"-{fid}{int(v)}")
    for tok in unknown_tokens or []:
        t = str(tok).strip()
        if t and " " not in t and "\n" not in t and "\r" not in t:
            parts.append(t)
    text = " ".join(parts)
    if len(text.encode("latin1", errors="replace")) > COMMANDLINE_MAX_BYTES:
        raise ApiError(400, f"CommandLine.txt troppo lungo: massimo {COMMANDLINE_MAX_BYTES} byte")
    return text


def validate_flags_payload(payload: dict) -> tuple[dict, list[str]]:
    if not isinstance(payload, dict):
        raise ApiError(400, "Payload flag non valido")
    incoming = payload.get("flags", payload)
    if not isinstance(incoming, dict):
        raise ApiError(400, "Payload flag non valido")
    unknown = payload.get("unknown_tokens") or []
    if not isinstance(unknown, list):
        unknown = []
    by_id = {fd["id"]: fd for fd in FLAG_DEFS}
    for fid in incoming:
        if fid not in by_id:
            raise ApiError(400, f"Flag sconosciuto '{fid}'")
    values = {}
    for fid, raw in incoming.items():
        fd = by_id[fid]
        if raw is None or raw is False or raw == "":
            continue
        if fd["kind"] == "bool":
            if raw is True or raw == 1 or (isinstance(raw, str) and raw.lower() in ("true", "1")):
                values[fid] = True
            elif raw in (0, "0", "false") or raw is None:
                continue
            else:
                raise ApiError(400, f"Valore non valido per il flag '{fid}'")
        elif fd["kind"] == "int":
            try:
                iv = int(raw)
            except (TypeError, ValueError):
                raise ApiError(400, f"'{fd['label']}': numero intero non valido")
            if not (fd["min"] <= iv <= fd["max"]):
                raise ApiError(400, f"'{fd['label']}': valore fuori range ({fd['min']}-{fd['max']})")
            values[fid] = iv
        elif fd["kind"] == "float":
            try:
                fv = float(raw)
            except (TypeError, ValueError):
                raise ApiError(400, f"'{fd['label']}': numero non valido")
            if not math.isfinite(fv) or not (fd["min"] <= fv <= fd["max"]):
                raise ApiError(400, f"'{fd['label']}': valore fuori range ({fd['min']}-{fd['max']})")
            values[fid] = fv
        elif fd["kind"] == "choice":
            sv = str(raw)
            if sv not in fd["choices"]:
                raise ApiError(400, f"'{fd['label']}': scelta non valida")
            values[fid] = sv
    return values, unknown


# ---------------------------------------------------------------------------
# XML: resolution.xml e keybinds.xml
# ---------------------------------------------------------------------------

RESOLUTION_RE = {
    "width": re.compile(r'(<width\s+value=")([^"]*)(")'),
    "height": re.compile(r'(<height\s+value=")([^"]*)(")'),
    "fullscreen": re.compile(r'(<fullscreen\s+value=")([^"]*)(")'),
}


def patch_resolution_text(text: str, width: int, height: int, fullscreen: int) -> str:
    if not (isinstance(width, int) and isinstance(height, int) and isinstance(fullscreen, int)):
        raise ApiError(400, "Valori risoluzione non validi")
    if not (640 <= width <= 7680 and 480 <= height <= 4320):
        raise ApiError(400, "Risoluzione fuori range (640x480 - 7680x4320)")
    if fullscreen not in (0, 1):
        raise ApiError(400, "fullscreen deve essere 0 o 1")
    out = text
    for key, val in (("width", width), ("height", height), ("fullscreen", fullscreen)):
        pat = RESOLUTION_RE[key]
        if len(pat.findall(out)) != 1:
            raise ApiError(500, f"resolution.xml: tag <{key}> non trovato o duplicato")
        out = pat.sub(lambda m: f"{m.group(1)}{val}{m.group(3)}", out, count=1)
    return out


def parse_resolution_text(text: str) -> dict:
    res = {}
    for key, pat in RESOLUTION_RE.items():
        m = pat.search(text)
        if not m:
            raise ApiError(500, f"resolution.xml: tag <{key}> assente")
        try:
            res[key] = int(m.group(2))
        except ValueError:
            raise ApiError(500, f"resolution.xml: valore <{key}> non intero")
    res["raw"] = text
    return res


KEYBIND_RE = re.compile(r'<keybind\s+action="([^"]+)"\s+key="([^"]+)"\s*/>')
KEY_VALUE_RE = re.compile(r'^0x[0-9a-fA-F]{1,4}$')


def parse_keybinds_text(text: str) -> list[dict]:
    out = []
    for m in KEYBIND_RE.finditer(text):
        out.append({"action": m.group(1), "key": m.group(2), "start": m.start(), "end": m.end()})
    return out


def patch_keybinds_text(text: str, updated: list[dict]) -> str:
    """updated: [{'action': ..., 'key': '0x..' or int}]"""
    if not isinstance(updated, list):
        raise ApiError(400, "Payload keybinds non valido")
    entries = parse_keybinds_text(text)
    by_action = {}
    for e in entries:
        by_action.setdefault(e["action"], []).append(e)
    new_keys: dict[int, str] = {}
    for item in updated:
        if not isinstance(item, dict):
            raise ApiError(400, "Voce keybind non valida")
        action = item.get("action")
        key = item.get("key")
        if action not in by_action:
            raise ApiError(400, f"Azione keybind sconosciuta: '{action}'")
        if isinstance(key, int):
            key = hex(key)
        if not isinstance(key, str):
            raise ApiError(400, f"Tasto non valido per '{action}'")
        key = key.strip().lower()
        if key.startswith("0x"):
            if not KEY_VALUE_RE.match(key):
                raise ApiError(400, f"Tasto '{key}' non valido per '{action}' (formato 0x1-0xFFFF)")
            ival = int(key, 16)
        else:
            if not key.isdigit():
                raise ApiError(400, f"Tasto '{key}' non valido per '{action}' (usa hex 0x.. o decimale)")
            ival = int(key)
        if not (0 <= ival <= 0xFFFF):
            raise ApiError(400, f"Codice tasto fuori range per '{action}'")
        norm = hex(ival)
        for e in by_action[action]:
            new_keys[e["start"]] = norm
    if not new_keys:
        return text
    pieces = []
    last = 0
    for e in entries:
        if e["start"] in new_keys:
            pieces.append(text[last:e["start"]])
            pieces.append(f'<keybind action="{e["action"]}" key="{new_keys[e["start"]]}"/>')
            last = e["end"]
    pieces.append(text[last:])
    return "".join(pieces)


# ---------------------------------------------------------------------------
# Backup e scrittura file
# ---------------------------------------------------------------------------

_write_lock = threading.Lock()


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def game_running() -> bool:
    try:
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq alanwake.exe", "/NH"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        ).stdout
        return "alanwake.exe" in out.lower()
    except Exception:
        return False


def _backup_root(file_key: str) -> str:
    return os.path.join(BACKUP_DIR, file_key)


def list_backups(file_key: str, limit: int = 20) -> list[dict]:
    root = _backup_root(file_key)
    if not os.path.isdir(root):
        return []
    items = []
    for name in os.listdir(root):
        full = os.path.join(root, name)
        if not os.path.isfile(full):
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        items.append({
            "name": name, "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "_ts": st.st_mtime,
        })
    items.sort(key=lambda x: x["_ts"], reverse=True)
    for it in items:
        it.pop("_ts", None)
    return items[:limit]


def make_backup(path: str, file_key: str) -> str | None:
    if not os.path.isfile(path):
        return None
    root = _backup_root(file_key)
    os.makedirs(root, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    dest = os.path.join(root, f"{stamp}_{os.path.basename(path)}")
    shutil.copy2(path, dest)
    return dest


def write_in_place(path: str, data: bytes, file_key: str) -> str | None:
    """Backup + scrittura senza cancellare il file (ACL OneDrive con deny delete)."""
    with _write_lock:
        backup = make_backup(path, file_key) if os.path.exists(path) else None
        try:
            if os.path.exists(path):
                with open(path, "r+b") as fh:
                    fh.seek(0)
                    fh.write(data)
                    fh.truncate(len(data))
            else:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "wb") as fh:
                    fh.write(data)
        except PermissionError:
            raise ApiError(
                403,
                "Permessi insufficienti per scrivere nella cartella salvataggi. "
                "Avvia la dashboard come amministratore con launch.bat (UAC).",
            )
        except OSError as exc:
            raise ApiError(500, f"Errore di scrittura su {path}: {exc}")
    return backup


def ensure_game_closed() -> None:
    if game_running():
        raise ApiError(
            409,
            "Alan Wake e' in esecuzione: chiudi il gioco prima di modificare configurazione, "
            "risoluzione o tasti (altrimenti sovrascriverebbe le modifiche).",
        )


# ---------------------------------------------------------------------------
# Stato per la UI
# ---------------------------------------------------------------------------

def _decode_config_for_ui(data: bytes, model: dict) -> dict:
    fields = model["fields"]
    groups: dict[str, list] = {"video": [], "audio": [], "gameplay": []}
    for fid, meta in FIELD_DEFS.items():
        fld = fields.get(fid)
        if fld is None:
            continue
        item = {
            "id": fid, "label": meta["label"], "kind": meta["kind"],
            "tier": meta["tier"], "help": meta.get("help", ""),
            "value": fld["value"], "default": meta.get("default"),
        }
        for k in ("min", "max", "step", "choices", "arg"):
            if k in meta:
                item[k] = meta[k]
        if meta["kind"] == "string":
            item["maxlength"] = len(str(fld["value"]).encode("latin1"))
        groups.setdefault(meta["section"], []).append(item)

    # dati interni in sola lettura
    unknown = {
        "unknown_flag_134": fields["unknown_flag_134"]["value"],
        "unknown_flag_135": fields["unknown_flag_135"]["value"],
        "unknown_byte_208": fields["unknown_byte_208"]["value"],
    }
    lists = {
        "list_a1": fields["list_a1"]["values"],
        "list_a2": fields["list_a2"]["values"],
        "list_a3": fields["list_a3"]["values"],
        "list_a4": fields["list_a4"]["values"],
        "list_a5": fields["list_a5"]["values"],
    }
    groups_raw = fields["collectible_groups"]["groups"]
    collectibles = [
        {"name": g["name"], "count": len(g["values"]), "values": g["values"]}
        for g in groups_raw
    ]
    reserved = {
        "floats": fields["reserved_floats"]["values"],
        "ints": fields["reserved_ints"]["values"],
    }
    return {
        "version": model["version"],
        "length": len(data),
        "groups": [{"id": k, "fields": v} for k, v in groups.items()],
        "internal": {
            "unknown": unknown,
            "lists": lists,
            "collectibles": collectibles,
            "profile_ints": fields["profile_ints"]["values"],
            "reserved": reserved,
        },
        "presets": GRAPHICS_PRESETS,
    }


REFERENCE = {
    "cheats": [
        {"token": "cheat_unlock_nightmare", "desc": "Sblocca la difficolta' Incubo."},
        {"token": "cheat_unlock_levels", "desc": "Sblocca tutti gli episodi/livelli."},
        {"token": "cheat_receive_flashlight", "desc": "Ricevi la torcia."},
        {"token": "cheat_receive_weapons", "desc": "Ricevi le armi."},
    ],
    "debug_commands": [
        "DEBUG_SetTweakable", "DEBUG_ResetProfile", "DEBUG_UnlockAllCollectibles",
        "DEBUG_UnlockAllManuscripts", "DEBUG_UnlockAllRadios", "DEBUG_UnlockAllCinematics",
        "DEBUG_UnlockAllLevels", "DEBUG_UnlockLevel", "SetDarkLight", "UnlockRadio",
        "UnlockCollectible", "SetDifficulty", "GameCompleted", "UnlockAchievement", "HideCell",
        "TornadoStart", "TornadoStop", "SetMaximumFPS", "SetTimeMultiplier",
        "SetTemporaryTimeMultiplier", "TeleportPlayer", "TeleportPlayerToWaypointDuringNextVideo",
        "EnableStorm", "StartEpisode", "EnablePlayerControls", "EnableRenderShadows",
        "EnableCullByCoverage", "OpenRestStop", "Savegame", "PlayCinematicEffect",
        "SetGravityScale", "EnableRumble", "SetPitchMultiplier", "BlockAIShooting",
    ],
    "menu_commands": [
        "restart_game", "reset_options", "quit_game", "restart_checkpoint", "load_episode",
        "dlc1", "play_dlc", "downloadable_content", "statistics", "achievements",
    ],
    "progress_keys": [
        "episode_1..6", "dde1..6", "played_", "unlocked_", "listened_", "cine_",
        "songs_unlocked", "radios_unlocked", "cinematics_unlocked", "manuscripts_unlocked",
        "episodes_played", "nightmare_unlocked", "hard_unlocked", "nightmare_played",
        "hard_played", "easy_played", "checkpoint",
    ],
    "console_notes": [
        "Il binario contiene un developer console/developer menu (flag di avvio -developermenu).",
        "Nelle DLL compaiono le stringhe 'developer console' e 'consolecache.bin' (console cache).",
        "Il menu sviluppatore usa i comandi DEBUG_*/cheat_* elencati sopra: non sono applicati "
        "automaticamente da questa dashboard.",
    ],
}


def build_state() -> dict:
    state: dict = {
        "app": {
            "name": APP_NAME, "version": APP_VERSION, "admin": is_admin(),
            "game_running": game_running(),
        },
        "paths": {
            "save_dir": SAVE_DIR, "game_dir": GAME_DIR, "backups": BACKUP_DIR,
            "config": CONFIG_PATH, "resolution": RESOLUTION_PATH,
            "keybinds": KEYBINDS_PATH, "commandline": COMMANDLINE_PATH,
        },
        "errors": [],
        "backups": [],
        "crash_dumps": [],
        "reference": REFERENCE,
        "flags_defs": FLAG_DEFS,
    }

    # config
    config_state = {"exists": os.path.isfile(CONFIG_PATH)}
    if config_state["exists"]:
        try:
            with open(CONFIG_PATH, "rb") as fh:
                data = fh.read()
            model = parse_config(data)
            config_state.update(_decode_config_for_ui(data, model))
            st = os.stat(CONFIG_PATH)
            config_state["size"] = st.st_size
            config_state["mtime"] = datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")
            config_state["ok"] = True
        except (ConfigError, ApiError, OSError) as exc:
            config_state["ok"] = False
            config_state["error"] = str(exc)
            state["errors"].append(f"config: {exc}")
    else:
        config_state["ok"] = False
        config_state["error"] = "File config non trovato"
    state["config"] = config_state

    # resolution
    res_state: dict = {"exists": os.path.isfile(RESOLUTION_PATH)}
    if res_state["exists"]:
        try:
            with open(RESOLUTION_PATH, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            parsed = parse_resolution_text(text)
            res_state.update({"width": parsed["width"], "height": parsed["height"],
                              "fullscreen": parsed["fullscreen"], "raw": parsed["raw"], "ok": True})
        except (ApiError, OSError) as exc:
            res_state["ok"] = False
            res_state["error"] = str(exc)
            state["errors"].append(f"resolution.xml: {exc}")
    state["resolution"] = res_state

    # keybinds
    kb_state: dict = {"exists": os.path.isfile(KEYBINDS_PATH), "items": []}
    if kb_state["exists"]:
        try:
            with open(KEYBINDS_PATH, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            kb_state["items"] = [
                {"action": e["action"], "key": e["key"]} for e in parse_keybinds_text(text)
            ]
            kb_state["ok"] = True
        except OSError as exc:
            kb_state["ok"] = False
            kb_state["error"] = str(exc)
            state["errors"].append(f"keybinds.xml: {exc}")
    state["keybinds"] = kb_state

    # flags (CommandLine.txt)
    cl_exists = os.path.isfile(COMMANDLINE_PATH)
    flags_state = {"exists": cl_exists, "values": {}, "unknown_tokens": [], "raw_text": ""}
    if cl_exists:
        try:
            with open(COMMANDLINE_PATH, "r", encoding="latin1", errors="replace") as fh:
                raw = fh.read()
            values, unknown = parse_commandline_text(raw)
            flags_state.update({"raw_text": raw, "values": values, "unknown_tokens": unknown})
        except OSError as exc:
            state["errors"].append(f"CommandLine.txt: {exc}")
    state["flags"] = flags_state

    # elenco file cartella salvataggi
    try:
        files = []
        for name in sorted(os.listdir(SAVE_DIR)):
            full = os.path.join(SAVE_DIR, name)
            try:
                st = os.stat(full)
                files.append({
                    "name": name, "dir": os.path.isdir(full), "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                })
            except OSError:
                files.append({"name": name, "dir": None, "size": None, "mtime": None})
        state["save_dir_files"] = files
        state["crash_dumps"] = [
            f for f in files
            if not f["dir"] and f["name"].lower().endswith(".dmp")
        ]
    except OSError as exc:
        state["save_dir_files"] = []
        state["crash_dumps"] = []
        state["errors"].append(f"cartella salvataggi: {exc}")

    # backups
    backups = {}
    for key in ("config", "resolution", "keybinds", "flags"):
        backups[key] = list_backups(key, limit=12)
    state["backups"] = backups
    return state


# ---------------------------------------------------------------------------
# Azioni di scrittura
# ---------------------------------------------------------------------------

def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def _read_text_keep(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read()
    return raw.decode("utf-8")


def action_save_options(changes: dict) -> dict:
    if not isinstance(changes, dict) or not changes:
        raise ApiError(400, "Nessuna modifica da salvare")
    ensure_game_closed()
    data = _read_bytes(CONFIG_PATH)
    new_data, applied = patch_config(data, changes)
    backup = write_in_place(CONFIG_PATH, new_data, "config")
    return {"changed": applied, "backup": os.path.basename(backup) if backup else None}


def action_apply_preset(preset: str) -> dict:
    if preset not in GRAPHICS_PRESETS:
        raise ApiError(400, "Preset grafico sconosciuto")
    ensure_game_closed()
    data = _read_bytes(CONFIG_PATH)
    changes = dict(GRAPHICS_PRESETS[preset]["values"])
    new_data, applied = patch_config(data, changes)
    backup = write_in_place(CONFIG_PATH, new_data, "config")
    return {"preset": preset, "changed": applied, "backup": os.path.basename(backup) if backup else None}


def action_save_resolution(payload: dict) -> dict:
    ensure_game_closed()
    try:
        width = int(payload.get("width"))
        height = int(payload.get("height"))
        fullscreen = int(payload.get("fullscreen", 0))
    except (TypeError, ValueError):
        raise ApiError(400, "Parametri risoluzione non validi")
    text = _read_text_keep(RESOLUTION_PATH)
    new_text = patch_resolution_text(text, width, height, fullscreen)
    backup = write_in_place(RESOLUTION_PATH, new_text.encode("utf-8"), "resolution")
    return {"width": width, "height": height, "fullscreen": fullscreen,
            "backup": os.path.basename(backup) if backup else None}


def action_save_keybinds(payload: dict) -> dict:
    ensure_game_closed()
    updated = payload.get("keybinds")
    if not isinstance(updated, list) or not updated:
        raise ApiError(400, "Nessun keybind da aggiornare")
    text = _read_text_keep(KEYBINDS_PATH)
    new_text = patch_keybinds_text(text, updated)
    backup = write_in_place(KEYBINDS_PATH, new_text.encode("utf-8"), "keybinds")
    # verifica rilettura
    parse_keybinds_text(new_text)
    return {"updated": len(updated), "backup": os.path.basename(backup) if backup else None}


def action_save_flags(payload: dict) -> dict:
    values, unknown = validate_flags_payload(payload)
    text = build_commandline_text(values, unknown)
    if text:
        data = text.encode("latin1")
        backup = write_in_place(COMMANDLINE_PATH, data, "flags")
        return {"text": text, "written": True, "backup": os.path.basename(backup) if backup else None}
    # nessun flag: rimuove CommandLine.txt se esiste
    backup = None
    if os.path.isfile(COMMANDLINE_PATH):
        backup = make_backup(COMMANDLINE_PATH, "flags")
        try:
            os.remove(COMMANDLINE_PATH)
        except PermissionError:
            # ACL con deny delete: svuota il file invece di cancellarlo
            try:
                with open(COMMANDLINE_PATH, "r+b") as fh:
                    fh.truncate(0)
            except OSError as exc:
                raise ApiError(403, f"Impossibile svuotare CommandLine.txt: {exc}")
        except OSError as exc:
            raise ApiError(500, f"Impossibile rimuovere CommandLine.txt: {exc}")
    return {"text": "", "written": False, "backup": os.path.basename(backup) if backup else None}


def action_restore(payload: dict) -> dict:
    file_key = payload.get("file")
    backup_name = payload.get("backup")
    if file_key not in MANAGED_FILES:
        raise ApiError(400, "File non gestito")
    if not isinstance(backup_name, str) or "/" in backup_name or "\\" in backup_name or ".." in backup_name:
        raise ApiError(400, "Nome backup non valido")
    src = os.path.join(_backup_root(file_key), backup_name)
    if not os.path.isfile(src):
        raise ApiError(404, "Backup non trovato")
    _, target = MANAGED_FILES[file_key]
    if file_key != "flags":
        ensure_game_closed()
    with open(src, "rb") as fh:
        data = fh.read()
    write_in_place(target, data, file_key)
    return {"restored": backup_name, "file": os.path.basename(target)}


def action_open_folder(payload: dict) -> dict:
    which = payload.get("which", "saves")
    target = {
        "saves": SAVE_DIR, "game": GAME_DIR, "backups": BACKUP_DIR,
    }.get(which)
    if not target or not os.path.isdir(target):
        raise ApiError(404, "Cartella non trovata")
    try:
        os.startfile(target)  # type: ignore[attr-defined]
    except Exception as exc:
        raise ApiError(500, f"Impossibile aprire la cartella: {exc}")
    return {"opened": target}


# ---------------------------------------------------------------------------
# Server HTTP
# ---------------------------------------------------------------------------

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "AlanWakeControlPanel/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("AW_QUIET") != "1":
            sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---- helpers ----
    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, obj):
        body = json.dumps(obj, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str):
        self._json(status, {"ok": False, "error": message})

    def _check_local(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host not in ("127.0.0.1", "localhost"):
            self._error(403, "Host non consentito")
            return False
        return True

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise ApiError(400, "Content-Length non valido")
        if length <= 0 or length > 1024 * 1024:
            raise ApiError(400, "Corpo della richiesta mancante o troppo grande")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "JSON non valido")
        if not isinstance(data, dict):
            raise ApiError(400, "Oggetto JSON atteso")
        return data

    def _serve_static(self, rel: str):
        rel = rel.replace("\\", "/")
        if ".." in rel.split("/"):
            self._send(403, b"Forbidden", "text/plain")
            return
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(os.path.normpath(WEB_DIR) + os.sep):
            self._send(403, b"Forbidden", "text/plain")
            return
        if not os.path.isfile(full):
            self._send(404, b"Not Found", "text/plain")
            return
        ctype = MIME.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
        try:
            with open(full, "rb") as fh:
                body = fh.read()
        except OSError:
            self._send(500, b"Errore lettura", "text/plain")
            return
        self._send(200, body, ctype)

    # ---- GET ----
    def do_GET(self):
        if not self._check_local():
            return
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/state":
                self._json(200, {"ok": True, "state": build_state()})
                return
            if parsed.path == "/api/health":
                self._json(200, {"ok": True, "app": APP_NAME, "admin": is_admin()})
                return
            if parsed.path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if parsed.path.startswith("/"):
                self._serve_static(parsed.path.lstrip("/"))
                return
            self._send(404, b"Not Found", "text/plain")
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except Exception:
            traceback.print_exc()
            self._error(500, "Errore interno del server")

    # ---- POST ----
    def do_POST(self):
        if not self._check_local():
            return
        parsed = urlparse(self.path)
        # Difesa CSRF semplice: header custom richiesto per tutte le POST
        if self.headers.get("X-AW") != "1":
            self._error(403, "Header X-AW mancante")
            return
        routes = {
            "/api/options": self._post_options,
            "/api/preset": self._post_preset,
            "/api/resolution": self._post_resolution,
            "/api/keybinds": self._post_keybinds,
            "/api/flags": self._post_flags,
            "/api/restore": self._post_restore,
            "/api/open-folder": self._post_open_folder,
        }
        fn = routes.get(parsed.path)
        if fn is None:
            self._error(404, "Endpoint sconosciuto")
            return
        try:
            payload = self._read_json()
            result = fn(payload)
            self._json(200, {"ok": True, "result": result, "state": build_state()})
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except ConfigError as exc:
            self._error(400, str(exc))
        except Exception as exc:
            traceback.print_exc()
            self._error(500, f"Errore interno: {exc}")

    def _post_options(self, payload: dict):
        changes = payload.get("changes")
        return action_save_options(changes)

    def _post_preset(self, payload: dict):
        return action_apply_preset(str(payload.get("preset", "")))

    def _post_resolution(self, payload: dict):
        return action_save_resolution(payload)

    def _post_keybinds(self, payload: dict):
        return action_save_keybinds(payload)

    def _post_flags(self, payload: dict):
        return action_save_flags(payload)

    def _post_restore(self, payload: dict):
        return action_restore(payload)

    def _post_open_folder(self, payload: dict):
        return action_open_folder(payload)


def choose_port(start: int) -> int:
    for port in range(start, start + 30):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            srv.server_close()
            return port
        except OSError:
            continue
    raise RuntimeError("Nessuna porta libera trovata")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--port", type=int, default=int(os.environ.get("AW_PORT", "8770")))
    ap.add_argument("--save-dir", help="Cartella salvataggi (default: rilevata automaticamente)")
    ap.add_argument("--game-dir", help="Cartella del gioco (default: rilevata da Epic)")
    ap.add_argument("--backup-dir", help="Cartella dei backup")
    ap.add_argument("--open", action="store_true", help="Apre il browser all'avvio")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--version", action="store_true", help="Stampa la versione ed esce")
    args = ap.parse_args()
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return
    set_paths(save_dir=args.save_dir, game_dir=args.game_dir, backup_dir=args.backup_dir)

    port = choose_port(args.port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print("=" * 58)
    print(f" {APP_NAME} v{APP_VERSION}")
    print(f" Salvataggi : {SAVE_DIR}")
    print(f" Gioco      : {GAME_DIR}")
    print(f" Backup     : {BACKUP_DIR}")
    print(f" Admin      : {'SI' if is_admin() else 'NO (salvataggi in sola lettura / UAC)'}")
    print(f" URL        : {url}")
    print("=" * 58)
    print("Chiudi questa finestra per fermare il server.")
    if args.open and not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
