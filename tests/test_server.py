import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

DASHBOARD_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD_DIR))
import server  # noqa: E402


def build_sample_config() -> bytes:
    """Costruisce un config sintetico valido secondo CONFIG_SEQUENCE."""
    out = bytearray(struct.pack("<i", server.CONFIG_VERSION))
    for fid, kind in server.CONFIG_SEQUENCE:
        if kind == "bool":
            out += b"\x01" if fid == "subtitles" else b"\x00"
        elif kind == "uint8":
            out += b"\x00"
        elif kind == "int":
            out += struct.pack("<i", 0)
        elif kind == "float":
            default = {"brightness": 0.5, "loddistance": 50.0, "grassdistance": 20.0}.get(fid, 0.0)
            out += struct.pack("<f", default)
        elif kind == "string":
            raw = b"default"
            out += struct.pack("<i", len(raw)) + raw
        elif kind == "bytelist":
            out += b"\x00"
        elif kind == "ushortlist":
            out += b"\x00"
        elif kind == "groups":
            name = b"SIGNS"
            out += b"\x01" + struct.pack("<i", len(name)) + name + b"\x02\x01\x02"
        elif kind == "ints11":
            out += b"\x00" * (4 * 11)
        elif kind == "floats2":
            out += b"\x00" * (4 * 2)
        elif kind == "ints8":
            out += b"\x00" * (4 * 8)
        else:
            raise AssertionError(f"tipo non gestito nel builder: {kind}")
    return bytes(out)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.save = self.root / "saves"
        self.game = self.root / "game"
        self.backups = self.root / "backups"
        self.save.mkdir()
        self.game.mkdir()
        (self.save / "config").write_bytes(build_sample_config())
        (self.save / "resolution.xml").write_text(
            "<?xml version='1.0' encoding='utf-8'?>\n"
            "<screen_resolution>\n"
            "  <width value=\"1920\" />\n"
            "  <height value=\"1080\" />\n"
            "  <fullscreen value=\"1\" />\n"
            "</screen_resolution>\n",
            encoding="utf-8",
        )
        (self.save / "keybinds.xml").write_text(
            '<root>\n  <keybind action="JUMP" key="0x39"/>\n'
            '  <keybind action="SHOOT" key="0x100"/>\n</root>\n',
            encoding="utf-8",
        )
        server.set_paths(str(self.save), str(self.game), str(self.backups))
        self._orig_game_running = server.game_running
        server.game_running = lambda: False

    def tearDown(self):
        server.game_running = self._orig_game_running
        self.temp.cleanup()

    def test_config_round_trip_is_byte_exact(self):
        original = (self.save / "config").read_bytes()
        original_model = server.parse_config(original)
        changes = {
            "brightness": 0.25,
            "music": 0.75,
            "vsync": 1,
            "hud": False,
            "loddistance": 80.0,
        }
        new, applied = server.patch_config(original, changes)
        self.assertEqual(len(new), len(original))
        self.assertEqual(applied["brightness"], 0.25)
        model = server.parse_config(new)
        self.assertAlmostEqual(model["fields"]["brightness"]["value"], 0.25, places=5)
        self.assertEqual(model["fields"]["vsync"]["value"], 1)
        self.assertFalse(model["fields"]["hud"]["value"])
        self.assertEqual(model["fields"]["collectible_groups"]["groups"][0]["name"], "SIGNS")
        old_values = {
            fid: original_model["fields"][fid]["value"] for fid in changes
        }
        restored, _ = server.patch_config(new, old_values)
        self.assertEqual(restored, original)

    def test_config_rejects_readonly_and_invalid_values(self):
        original = (self.save / "config").read_bytes()
        with self.assertRaises(server.ApiError):
            server.patch_config(original, {"unknown_flag_134": True})
        with self.assertRaises(server.ApiError):
            server.patch_config(original, {"vsync": 9})
        with self.assertRaises(server.ApiError):
            server.patch_config(original, {"colorprofile": "short"})
        with self.assertRaises(server.ApiError):
            server.patch_config(original, {"antialiasinglevel": 3})
        with self.assertRaises(server.ConfigError):
            server.parse_config(struct.pack("<i", 0x91) + original[4:])
        with self.assertRaises(server.ConfigError):
            server.parse_config(original[:-1])

    def test_graphics_presets(self):
        original = (self.save / "config").read_bytes()
        for name in ("low", "medium", "high"):
            new, _ = server.patch_config(original, server.GRAPHICS_PRESETS[name]["values"])
            self.assertEqual(len(new), len(original))
            model = server.parse_config(new)
            self.assertEqual(model["fields"]["graphicsquality"]["value"],
                             server.GRAPHICS_PRESETS[name]["values"]["graphicsquality"])

    def test_resolution_and_keybinds_patch(self):
        res = (self.save / "resolution.xml").read_text(encoding="utf-8")
        patched = server.patch_resolution_text(res, 2560, 1440, 0)
        parsed = server.parse_resolution_text(patched)
        self.assertEqual((parsed["width"], parsed["height"], parsed["fullscreen"]), (2560, 1440, 0))
        with self.assertRaises(server.ApiError):
            server.patch_resolution_text(res, 100, 100, 1)

        kb = (self.save / "keybinds.xml").read_text(encoding="utf-8")
        patched_kb = server.patch_keybinds_text(kb, [{"action": "JUMP", "key": "0x3f"}])
        items = {e["action"]: e["key"] for e in server.parse_keybinds_text(patched_kb)}
        self.assertEqual(items["JUMP"], "0x3f")
        self.assertEqual(items["SHOOT"], "0x100")
        with self.assertRaises(server.ApiError):
            server.patch_keybinds_text(kb, [{"action": "JUMP", "key": "nothex"}])
        with self.assertRaises(server.ApiError):
            server.patch_keybinds_text(kb, [{"action": "UNKNOWN", "key": "0x1"}])

    def test_flags_round_trip_and_validation(self):
        values = {
            "window": True, "w": 1280, "h": 720, "showfps": True,
            "sensscale": 1.5, "locale": "it", "developermenu": True,
        }
        text = server.build_commandline_text(values, ["-custom"])
        self.assertIn("-window", text)
        self.assertIn("-w1280", text)
        self.assertIn("-sensscale=1.5", text)
        self.assertIn("-locale=it", text)
        parsed, unknown = server.parse_commandline_text(text)
        self.assertEqual(parsed["w"], 1280)
        self.assertEqual(parsed["sensscale"], 1.5)
        self.assertEqual(parsed["locale"], "it")
        self.assertIn("-custom", unknown)
        with self.assertRaises(server.ApiError):
            server.validate_flags_payload({"flags": {"w": 10}, "unknown_tokens": []})
        with self.assertRaises(server.ApiError):
            server.validate_flags_payload({"flags": {"locale": "xx"}, "unknown_tokens": []})
        with self.assertRaises(server.ApiError):
            server.build_commandline_text({"w": 1280}, ["x" * 300])

    def test_actions_backup_and_restore(self):
        original = (self.save / "config").read_bytes()
        result = server.action_save_options({"brightness": 0.2, "music": 0.3})
        self.assertIsNotNone(result["backup"])
        changed = (self.save / "config").read_bytes()
        self.assertNotEqual(changed, original)

        result = server.action_save_resolution({"width": 1600, "height": 900, "fullscreen": 0})
        self.assertIn("backup", result)
        result = server.action_save_keybinds({"keybinds": [{"action": "JUMP", "key": "0x2a"}]})
        self.assertEqual(result["updated"], 1)

        result = server.action_save_flags({
            "flags": {"window": True, "w": 1280, "h": 720},
            "unknown_tokens": [],
        })
        self.assertTrue(result["written"])
        self.assertEqual((self.game / "CommandLine.txt").read_text(encoding="latin1"), "-window -w1280 -h720")

        result = server.action_save_flags({"flags": {}, "unknown_tokens": []})
        self.assertFalse(result["written"])
        self.assertFalse((self.game / "CommandLine.txt").exists())

        backups = server.list_backups("config")
        self.assertEqual(len(backups), 1)
        server.action_restore({"file": "config", "backup": backups[0]["name"]})
        self.assertEqual((self.save / "config").read_bytes(), original)
        with self.assertRaises(server.ApiError):
            server.action_restore({"file": "config", "backup": "../config"})


if __name__ == "__main__":
    unittest.main()
