"""Isolated launch contract tests. No game server, real credentials or network."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ENTRYPOINT = Path(os.environ.get("TEST_ENTRYPOINT", ROOT / "entrypoint.sh"))
EGG = json.loads(Path(os.environ.get("TEST_EGG", ROOT / "egg-openrct2-arm64-server.json")).read_text())
LEGACY = (
    "--config-path /home/container/serverdata/serverfiles/user-data "
    "--save-path /home/container/serverdata/serverfiles/saves"
)
MANAGED = (
    "GAME_CONFIG GAME_SAVE_NAME GAME_PORT GAME_PASSWORD SERVER_NAME MAX_PLAYERS "
    "PUBLIC PAUSE_NO_CLIENTS LOG_ACTIONS AUTOSAVE_ENABLED AUTOSAVE_INTERVAL "
    "ADMIN_NAME ADMIN_HASH SERVER_FILES_DIR SERVER_PORT"
).split()


def effective_ini(text):
    """Relevant native IniReader behavior: case-insensitive last section/key,
    # outside quotes starts a comment; escaped quote/backslash interpreted."""
    out = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if line.startswith("[") and "]" in line:
            current = {}
            out[line[1:line.index("]")].lower()] = current
            continue
        if current is None or "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        current[key.strip().lower()] = value.strip()
    return out


class EntrypointTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rct2-launch-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = self.root / ("serverfiles" if ENTRYPOINT.name == "entrypoint.baseline.sh" else "server files")
        self.save_dir = self.files / "saves"
        self.data_dir = self.files / "user-data"
        self.config = self.data_dir / "config.ini"
        self.park = self.save_dir / "my park.park"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.record = self.root / "arguments.json"
        self.park_content = b"nonempty mock fixture; the unit tests do not load it"
        fake = self.bin / "openrct2-cli"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "with open(os.environ['TEST_RECORD'],'w') as f:\n"
            "    json.dump({'argv':sys.argv[1:],'cwd':os.getcwd()},f)\n"
            "if any(a.startswith(('--config-path','--save-path')) for a in sys.argv):\n"
            "    sys.exit(1)\n"
        )
        fake.chmod(0o755)

    def prepare(self):
        self.save_dir.mkdir(parents=True)
        self.data_dir.mkdir()
        self.park.write_bytes(self.park_content)

    def run_entry(self, **variables):
        env = {k: v for k, v in os.environ.items() if k not in MANAGED and not k.startswith("ORCT_")}
        env.update(
            PATH=str(self.bin) + os.pathsep + env.get("PATH", ""),
            TEST_RECORD=str(self.record),
            SERVER_FILES_DIR=str(self.files),
            GAME_SAVE_NAME=self.park.name,
        )
        env.update(variables)
        # Baseline comparison uses the exact source apart from replacing its
        # hard-coded directory with this isolated fixture tree.
        entry = ENTRYPOINT
        if ENTRYPOINT.name == "entrypoint.baseline.sh":
            entry = self.root / "baseline.sh"
            entry.write_text(ENTRYPOINT.read_text().replace(
                "/home/container/serverdata/serverfiles", str(self.files)
            ))
        return subprocess.run(["bash", str(entry)], env=env, capture_output=True, text=True)

    def launch(self, **env):
        result = self.run_entry(**env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.record.exists())
        self.assertEqual(self.park.read_bytes(), self.park_content)
        return json.loads(self.record.read_text())["argv"], result

    def test_legacy_egg_launches_native_cli(self):
        self.prepare()
        argv, _ = self.launch(GAME_CONFIG=LEGACY + " --address=127.0.0.1 --verbose")
        self.assertEqual(argv, ["host", str(self.park), "--headless",
                               "--user-data-path", str(self.data_dir),
                               "--address=127.0.0.1", "--verbose"])
        self.assertEqual(json.loads(self.record.read_text())["cwd"], str(self.save_dir))

    def test_native_directory_and_equal_legacy_options(self):
        self.prepare()
        argv, _ = self.launch(GAME_CONFIG="--config-path=/home/container/serverdata/serverfiles/user-data "
                                         "--save-path=/home/container/serverdata/serverfiles/saves "
                                         "--user-data-path=/home/container/serverdata/serverfiles/user-data")
        self.assertEqual(argv.count("--user-data-path"), 1)
        self.assertEqual(argv[-1], str(self.data_dir))

    def test_legacy_conflicting_path_fails_before_writing(self):
        result = self.run_entry(GAME_CONFIG="--config-path /elsewhere", PUBLIC="0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("conflicts", result.stderr)
        self.assertFalse(self.record.exists())
        self.assertFalse(self.files.exists())

    def test_missing_or_empty_park_does_not_create_or_modify_config(self):
        result = self.run_entry(PUBLIC="0")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists())
        self.assertFalse(self.park.exists())
        self.assertFalse(self.config.exists())
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.park.touch()
        result = self.run_entry(PUBLIC="0")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.park.stat().st_size, 0)
        self.assertFalse(self.config.exists())
        self.assertFalse(self.record.exists())

    def test_native_ini_values_and_escaping(self):
        self.prepare()
        name = 'A # & / \\ "park"'
        password = 'safe# \\ "quote" & /'
        argv, _ = self.launch(
            GAME_PORT="00123", GAME_PASSWORD=password, SERVER_NAME=name,
            MAX_PLAYERS="25", PUBLIC="0", PAUSE_NO_CLIENTS="1",
            LOG_ACTIONS="true", AUTOSAVE_ENABLED="1", AUTOSAVE_INTERVAL="15",
        )
        ini = effective_ini(self.config.read_text())
        self.assertEqual(ini["network"], {
            "default_port": "123",
            "default_password": json.dumps(password, ensure_ascii=False),
            "server_name": json.dumps(name, ensure_ascii=False),
            "maxplayers": "25",
            "advertise": "false",
            "pause_server_if_no_clients": "true",
            "log_server_actions": "true",
        })
        self.assertEqual(ini["general"]["autosave"], "2")
        self.assertNotIn(password, argv)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)

    def test_repeated_sections_and_case_preserve_unrelated_lines(self):
        self.prepare()
        self.config.write_text(
            "# leading comment\nport=11753\n[Network]\nserver_name = original\n"
            "[general]\nautosave = 4\nlandscape = true\n"
            "[NETWORK] # last section\nDEFAULT_PORT = 9999\n"
            "default_port = 8888\nserver_name = \"kept\"\n"
            "advertise = true # old\n# preserved comment\n"
            "[sound]\nmaster_volume = 22\n"
        )
        self.config.chmod(0o640)
        self.launch(GAME_PORT="12345", PUBLIC="false")
        content = self.config.read_text()
        self.assertIn("# leading comment\nport=11753\n", content)
        self.assertIn("server_name = original", content)
        self.assertIn("server_name = \"kept\"", content)
        self.assertIn("# preserved comment", content)
        self.assertIn("landscape = true", content)
        self.assertIn("master_volume = 22", content)
        self.assertNotIn("9999", content)
        self.assertNotIn("8888", content)
        ini = effective_ini(content)
        self.assertEqual(ini["network"]["default_port"], "12345")
        self.assertEqual(ini["network"]["advertise"], "false")
        self.assertEqual(ini["general"]["autosave"], "4")
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.launch(GAME_PORT="12345", PUBLIC="false")
        self.assertEqual(self.config.read_text(), content)

    def test_unset_variables_preserve_existing_bytes(self):
        self.prepare()
        original = b"[network]\r\nadvertise = false\r\nserver_name = \"Existing\"\r\n"
        self.config.write_bytes(original)
        users = self.data_dir / "users.json"
        users.write_text('[{"name":"existing"}]')
        self.launch()
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(users.read_text(), '[{"name":"existing"}]')

    def test_true_public_and_legacy_autosave(self):
        self.prepare()
        _, result = self.launch(PUBLIC="1", AUTOSAVE_ENABLED="1", AUTOSAVE_INTERVAL="10")
        ini = effective_ini(self.config.read_text())
        self.assertEqual(ini["network"]["advertise"], "true")
        self.assertEqual(ini["general"]["autosave"], "1")
        self.assertIn("using 5 minutes", result.stderr)

    def test_disabled_autosave_and_all_native_intervals(self):
        self.prepare()
        self.launch(AUTOSAVE_ENABLED="0", AUTOSAVE_INTERVAL="10")
        self.assertEqual(effective_ini(self.config.read_text())["general"]["autosave"], "5")
        for minutes, enum in (("1", "0"), ("5", "1"), ("15", "2"), ("30", "3"), ("60", "4")):
            with self.subTest(minutes=minutes):
                self.launch(AUTOSAVE_INTERVAL=minutes)
                self.assertEqual(effective_ini(self.config.read_text())["general"]["autosave"], enum)

    def test_invalid_values_are_rejected_before_ini_change(self):
        self.prepare()
        original = b"[network]\nadvertise = false\n"
        self.config.write_bytes(original)
        for v in ({"PUBLIC": "maybe"}, {"GAME_PORT": "65536"}, {"MAX_PLAYERS": "x"},
                  {"SERVER_NAME": "Injected\n[network]"},
                  {"AUTOSAVE_INTERVAL": "7"}):
            with self.subTest(v=v):
                res = self.run_entry(**v)
                self.assertNotEqual(res.returncode, 0)
                self.assertFalse(self.record.exists())
                self.assertEqual(self.config.read_bytes(), original)

    def test_save_traversal_is_refused(self):
        result = self.run_entry(GAME_SAVE_NAME="../elsewhere.park")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists())
        self.assertFalse(self.files.exists())

    def test_bom_and_crlf_config_retains_unrelated_settings(self):
        self.prepare()
        self.config.write_bytes(b"\xef\xbb\xbf[NETWORK]\r\nadvertise = true\r\nother = retained\r\n")
        self.launch(PUBLIC="0")
        data = self.config.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf[NETWORK]"))
        self.assertIn(b"other = retained\r\n", data)
        self.assertEqual(effective_ini(data.decode())["network"]["advertise"], "false")

    def test_cr_only_and_mixed_config_updates_actual_network_section(self):
        self.prepare()
        for sep in (b"\r", b"\r\n", b"\n"):
            with self.subTest(sep=sep):
                self.config.write_bytes(sep.join([
                    b"[NETWORK]", b"advertise = true", b"server_name = retained",
                    b"# preserved comment", b"[general]", b"autosave = 1", b"",
                ]))
                self.launch(PUBLIC="0")
                data = self.config.read_bytes()
                ini = effective_ini(data.decode())
                self.assertEqual(ini["network"]["advertise"], "false")
                self.assertEqual(ini["network"]["server_name"], "retained")
                self.assertEqual(ini["general"], {"autosave": "1"})
                self.assertIn(b"# preserved comment", data)
        self.config.write_bytes(b"[network]\radvertise = true\r\n[general]\nautosave = 1")
        self.launch(PUBLIC="0")
        ini = effective_ini(self.config.read_text())
        self.assertEqual(ini["network"]["advertise"], "false")
        self.assertEqual(ini["general"], {"autosave": "1"})

    def test_legacy_default_password_preserves_existing_native_password(self):
        self.prepare()
        self.config.write_bytes(b'[network]\ndefault_password = "previous-secret"\n')
        _, result = self.launch(GAME_PASSWORD="Docker", PUBLIC="0")
        self.assertEqual(effective_ini(self.config.read_text())["network"]["default_password"],
                         '"previous-secret"')
        self.assertNotIn("previous-secret", result.stderr)
        self.assertIn("legacy", result.stderr.lower())

    def test_legacy_default_password_does_not_create_shared_credential(self):
        self.prepare()
        self.launch(GAME_PASSWORD="Docker", PUBLIC="1")
        self.assertNotIn("default_password", effective_ini(self.config.read_text())["network"])

    def test_quoted_apostrophes_keep_hash_inside_native_value(self):
        self.prepare()
        self.launch(SERVER_NAME="a'b'c#d", GAME_PASSWORD="a'b'c#d")
        ini = effective_ini(self.config.read_text())["network"]
        self.assertEqual(ini["server_name"], chr(34) + "a\\'b\\'c#d" + chr(34))
        self.assertEqual(ini["default_password"], chr(34) + "a\\'b\\'c#d" + chr(34))

    def test_admin_update_invalid_input_preserves_file_and_stops_launch(self):
        self.prepare()
        users = self.data_dir / "users.json"
        for content in (
            b"", b"{malformed", b'{"admin":{}}',
            b'{"admin":{"name":"old","hash":null}}',
            b'{"admin":{"name":"old","hash":"hash"},"other":{"name":"extra","hash":"extra"}}',
            b'{"other":{"name":"old","hash":"hash"}}',
            b'null', b'"not an array"', b'42', b'[]\n[]',
        ):
            with self.subTest(content=content):
                users.write_bytes(content)
                result = self.run_entry(ADMIN_NAME="fixture-admin", ADMIN_HASH="synthetic-hash")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.record.exists())
                self.assertEqual(users.read_bytes(), content)

    def test_admin_update_valid_array_preserves_other_fields(self):
        self.prepare()
        users = self.data_dir / "users.json"
        users.write_text('[{"name":"fixture-admin","hash":"old","extra":true},{"name":"other","hash":"other"}]')
        self.launch(ADMIN_NAME="fixture-admin", ADMIN_HASH="new-synthetic-hash")
        self.assertEqual(json.loads(users.read_text()), [
            {"name": "fixture-admin", "hash": "new-synthetic-hash", "extra": True},
            {"name": "other", "hash": "other"}
        ])

    def test_admin_update_preserves_supported_panel_generated_object(self):
        self.prepare()
        users = self.data_dir / "users.json"
        users.write_text('{"admin":{"name":"fixture-admin","hash":"old","extra":true}}')
        self.launch(ADMIN_NAME="fixture-admin", ADMIN_HASH="new-synthetic-hash")
        self.assertEqual(json.loads(users.read_text()), [
            {"name": "fixture-admin", "hash": "new-synthetic-hash", "extra": True}
        ])

    def test_admin_update_appends_to_array_without_discarding_native_users(self):
        self.prepare()
        users = self.data_dir / "users.json"
        users.write_text('[{"name":"other","hash":"existing","groupId":2}]')
        self.launch(ADMIN_NAME="fixture-admin", ADMIN_HASH="new-synthetic-hash")
        self.assertEqual(json.loads(users.read_text()), [
            {"name": "other", "hash": "existing", "groupId": 2},
            {"name": "fixture-admin", "hash": "new-synthetic-hash"}
        ])

    def test_no_requested_admin_update_preserves_unknown_file(self):
        self.prepare()
        users = self.data_dir / "users.json"
        content = b'{"admin":{}}'
        users.write_bytes(content)
        self.launch()
        self.assertEqual(users.read_bytes(), content)

    def test_symlink_config_is_not_replaced(self):
        self.prepare()
        target = self.root / "other.ini"
        target.write_text("[network]\nadvertise = false\n")
        self.config.symlink_to(target)
        result = self.run_entry(PUBLIC="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.config.is_symlink())
        self.assertEqual(target.read_text(), "[network]\nadvertise = false\n")
        self.assertFalse(self.record.exists())

    @unittest.skipUnless(os.environ.get("OPENRCT2_CLI"), "set OPENRCT2_CLI to an optional native executable")
    def test_native_cli_help_accepts_translated_legacy_flags(self):
        self.prepare()
        fake = self.bin / "openrct2-cli"
        fake.unlink()
        fake.symlink_to(Path(os.environ["OPENRCT2_CLI"]).resolve())
        result = self.run_entry(GAME_CONFIG=LEGACY + " --help", PUBLIC="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--user-data-path", result.stdout)
        self.assertEqual(self.park.read_bytes(), self.park_content)
        self.assertEqual(effective_ini(self.config.read_text())["network"]["advertise"], "false")

    def test_wings_primary_allocation_when_game_port_unset_or_blank(self):
        self.prepare()
        for values in ({"SERVER_PORT": "11754"}, {"SERVER_PORT": "11754", "GAME_PORT": ""}):
            self.launch(**values)
            self.assertEqual(effective_ini(self.config.read_text())["network"]["default_port"], "11754")

    def test_explicit_game_port_warns_if_other_allocation(self):
        self.prepare()
        _, result = self.launch(SERVER_PORT="11754", GAME_PORT="11753")
        self.assertEqual(effective_ini(self.config.read_text())["network"]["default_port"], "11753")
        self.assertIn("ensure port 11753 is allocated", result.stderr)

    def test_invalid_wings_port_rejected(self):
        self.prepare()
        self.assertNotEqual(self.run_entry(SERVER_PORT="65536").returncode, 0)
        self.assertFalse(self.record.exists())
        self.assertFalse(self.config.exists())

    def test_egg_readiness_uses_engine_listener_and_blank_port(self):
        self.assertEqual(json.loads(EGG["config"]["startup"])["done"], "Listening for clients on ")
        game_port = next(x for x in EGG["variables"] if x["env_variable"] == "GAME_PORT")
        self.assertEqual(game_port["default_value"], "")
        self.assertIn("nullable", game_port["rules"])

    def test_egg_defaults_match_wrapper_and_do_not_write_obsolete_ini(self):
        variables = {v["env_variable"]: v["default_value"] for v in EGG["variables"]}
        self.assertEqual(variables["GAME_CONFIG"], "")
        self.assertEqual(variables["PUBLIC"], "1")
        self.assertEqual(variables["GAME_PASSWORD"], "")
        self.assertEqual(variables["AUTOSAVE_INTERVAL"], "5")
        self.assertNotIn("config.ini", json.loads(EGG["config"]["files"]))
        self.assertEqual(EGG["startup"], "/entrypoint.sh")


if __name__ == "__main__":
    unittest.main()
