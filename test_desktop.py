import unittest
from unittest.mock import patch
from pathlib import Path
import os
import gpt
import tools


class DesktopTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_app_package(self):
        with (
            patch("gpt.shutil.which", return_value=None),
            patch("gpt.subprocess.run") as run,
            patch.object(Path, "is_file", return_value=True),
        ):
            run.return_value.stdout = b"C:/Apps/Codex\r\n"
            self.assertEqual(
                Path(gpt.find_codex.__wrapped__()).as_posix(),
                "C:/Apps/Codex/app/resources/codex.exe",
            )

    def test_missing_quotes(self):
        with patch("tools.urllib.request.urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = b""
            with self.assertRaises(ValueError):
                tools.get_market_overview()
