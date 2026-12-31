"""No-push release guard regression tests using the actual shell entry point."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAIN = "refs/heads/main"
PUBLISHERS = ("dockerhub", "ghcr", "both")


class ReleaseGuardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rct2-release-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copyfile(ROOT / "release_guard.sh", self.root / "release_guard.sh")
        shutil.copyfile(ROOT / "Dockerfile", self.root / "Dockerfile")
        self.version_file = self.root / "cli-version"
        self.pin = "0.5.8"
        # These cases stay independent of a future change of the real Dockerfile pin.
        self.write_pin(self.pin)

    def write_pin(self, version):
        (self.root / "Dockerfile").write_text(f"FROM ubuntu:24.04\nARG OPENRCT2_REF=v{version}\n")

    def guard(self, *args):
        return subprocess.run(
            ["bash", str(self.root / "release_guard.sh"), *args],
            cwd=self.temp.name,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_passes(self, *args):
        result = self.guard(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def assert_refuses(self, *args):
        result = self.guard(*args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Release guard:", result.stderr)

    def test_exact_tag_and_main_for_all_publishers(self):
        for destination in PUBLISHERS:
            with self.subTest(destination=destination):
                self.assert_passes("request", destination, self.pin, MAIN)
                self.assert_refuses("request", destination, self.pin, "refs/heads/feature")
                self.assert_refuses("request", destination, self.pin, "refs/tags/v0.5.8")

    def test_wrong_versions_cannot_overwrite_release_tags(self):
        for destination in PUBLISHERS:
            for tag in ("0.5.9", "0.4.20", "Latest", "latest", "0.5.8-r1", "v0.5.8", "", "0.5.80"):
                with self.subTest(destination=destination, tag=tag):
                    self.assert_refuses("request", destination, tag, MAIN)

    def test_no_push_validation_and_invalid_destination(self):
        self.assert_passes("request", "none", "", "refs/pull/1/merge")
        self.assert_refuses("request", "typo", self.pin, MAIN)

    def test_real_cli_header_passes(self):
        self.version_file.write_text(
            "OpenRCT2, v0.5.8 (7a2f140 on HEAD)\nLinux (aarch64)\nNetwork version: 0.5.8-0\n"
        )
        self.assert_passes("runtime", str(self.version_file))

    def test_closer_version_strings_and_network_version_are_not_proof(self):
        for output in (
            "OpenRCT2, v0.5.80 (7a2f140 on HEAD)\n",
            "OpenRCT2, v0.5.8-beta (7a2f140 on HEAD)\n",
            "OpenRCT2, v0.5.9 (other on HEAD)\nNetwork version: 0.5.8-0\n",
            "Network version: 0.5.8-0\n",
            "OpenRCT2, v0.5.8 (one)\nOpenRCT2, v0.5.9 (two)\n",
            "",
        ):
            with self.subTest(output=output):
                self.version_file.write_text(output)
                self.assert_refuses("runtime", str(self.version_file))

    def test_future_pin_is_the_single_source_for_both_checks(self):
        self.write_pin("0.5.9")
        self.assert_passes("request", "both", "0.5.9", MAIN)
        self.assert_refuses("request", "both", "0.5.8", MAIN)
        self.version_file.write_text("OpenRCT2, v0.5.9 (a1b2c3d on HEAD)\n")
        self.assert_passes("runtime", str(self.version_file))
        self.version_file.write_text("OpenRCT2, v0.5.8 (7a2f140 on HEAD)\n")
        self.assert_refuses("runtime", str(self.version_file))

    def test_native_smoke_refuses_wrong_version_before_fixture_download(self):
        shutil.copyfile(ROOT / "test_image.sh", self.root / "test_image.sh")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, script in (
            ("uname", "#!/bin/sh\necho aarch64\n"),
            (
                "docker",
                "#!/bin/sh\n"
                'case "$1 $2" in\n'
                '  "image inspect") echo arm64 ;;\n'
                '  "run --rm") printf "OpenRCT2, v0.5.9 (other on HEAD)\\nNetwork version: 0.5.8-0\\n" ;;\n'
                '  "rm -f"|"volume rm") : ;;\n'
                '  *) exit 99 ;;\n'
                "esac\n",
            ),
            ("curl", '#!/bin/sh\nprintf "unexpected fixture download" > "$CURL_MARKER"\nexit 99\n'),
        ):
            executable = bin_dir / name
            executable.write_text(script)
            executable.chmod(0o755)
        marker = self.root / "curl-called"
        result = subprocess.run(
            ["bash", str(self.root / "test_image.sh"), "fake-candidate"],
            cwd=self.root,
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CURL_MARKER": str(marker)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("CLI version does not match", result.stderr)
        self.assertFalse(marker.exists())

    def test_missing_duplicate_or_unstable_pin_fails_closed(self):
        for dockerfile in (
            "FROM ubuntu:24.04\n",
            "ARG OPENRCT2_REF=v0.5.8\nARG OPENRCT2_REF=v0.5.9\n",
            "ARG OPENRCT2_REF=develop\n",
            "ARG OPENRCT2_REF=v0.5.8-beta\n",
        ):
            with self.subTest(dockerfile=dockerfile):
                (self.root / "Dockerfile").write_text(dockerfile)
                self.assert_refuses("request", "both", self.pin, MAIN)
                self.assert_refuses("request", "none", "", "refs/pull/1/merge")


if __name__ == "__main__":
    unittest.main()
