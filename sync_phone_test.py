import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import venv

LAUNCHER = pathlib.Path(__file__).resolve().parent.joinpath("sync-phone.bat")
STUB_EXIT_CODE = 37

# Stands in for the real prepare_for_phone.py, which must never run in this test.
STUB_SCRIPT = f"""import json
import os
import sys

print(json.dumps([sys.argv[1:], os.getcwd(), sys.prefix]))
sys.exit({STUB_EXIT_CODE})
"""


@unittest.skipUnless(os.name == "nt", "The launcher is a Windows batch file")
class TestSyncPhone(unittest.TestCase):
    def setUp(self) -> None:
        holding_dir = tempfile.TemporaryDirectory()
        self.addCleanup(holding_dir.cleanup)
        root = pathlib.Path(holding_dir.name).resolve()

        self.repo = root.joinpath("repo with (space)")
        self.repo.mkdir()
        shutil.copyfile(LAUNCHER, self.repo.joinpath("sync-phone.bat"))
        self.repo.joinpath("prepare_for_phone.py").write_text(
            STUB_SCRIPT, encoding="utf-8"
        )

        self.other_dir = root.joinpath("other dir")
        self.other_dir.mkdir()
        self.caller = root.joinpath("caller.bat")

    def run_launcher(
        self, command: str, cwd: pathlib.Path
    ) -> subprocess.CompletedProcess[str]:
        # Call the launcher from another batch file, so the caller's directory can
        # be checked after the launcher returns.
        self.caller.write_text(
            f"@echo off\ncall {command}\nset result=%errorlevel%\n"
            "cd\nexit /b %result%\n",
            encoding="utf-8",
        )
        # Some environments set NoDefaultCurrentDirectoryInExePath, which stops cmd
        # from finding "sync-phone" in the current directory. The copied dict has
        # uppercase keys on Windows.
        env = os.environ.copy()
        env.pop("NODEFAULTCURRENTDIRECTORYINEXEPATH", None)
        # pyglet adds the folder of the running script to PATH, which is this repo
        # when running run_tests.py. Leave PATH empty so that "sync-phone" can only
        # be the copy in the temporary folder, and never starts a real sync.
        env["PATH"] = ""
        return subprocess.run(
            ["cmd", "/d", "/c", str(self.caller)],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
        )

    def check_run(self, command: str, cwd: pathlib.Path, args: list[str]) -> None:
        venv_dir = self.repo.joinpath(".venv")
        venv.create(venv_dir)

        result = self.run_launcher(command, cwd)

        self.assertEqual(result.stderr, "")
        stub_output, caller_dir = result.stdout.splitlines()
        self.assertEqual(json.loads(stub_output), [args, str(self.repo), str(venv_dir)])
        self.assertEqual(caller_dir, str(cwd))
        self.assertEqual(result.returncode, STUB_EXIT_CODE)

    def test_run_from_repo(self) -> None:
        self.check_run(
            "sync-phone --dry-run --verbose", self.repo, ["--dry-run", "--verbose"]
        )

    def test_no_arguments(self) -> None:
        self.check_run("sync-phone", self.repo, [])

    def test_run_from_other_directory(self) -> None:
        launcher = self.repo.joinpath("sync-phone.bat")
        self.check_run(
            f'"{launcher}" --name "two words" "a&b"',
            self.other_dir,
            ["--name", "two words", "a&b"],
        )

    def test_missing_venv(self) -> None:
        launcher = self.repo.joinpath("sync-phone.bat")

        result = self.run_launcher(f'"{launcher}" --dry-run', self.other_dir)

        self.assertIn("uv sync --locked", result.stderr)
        self.assertEqual(result.stdout.splitlines(), [str(self.other_dir)])
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
