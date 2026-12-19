import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.desktop_rpc import DesktopError, windows_server


class ServerDetection(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.delay = self.enterContext(patch("core.desktop_rpc.time.sleep"))
        self.root = home / ".codex/packages/app-server-daemon"
        self.primary = self.root / "current/bin/codex.exe"
        self.selected = "0.179.0-x86_64-pc-windows-msvc"
        self.marker = self.root / "auto-update-version"
        self.alt = self.root / "releases" / self.selected / "bin/codex.exe"

    def test_update_completes_during_retry(self):
        self.primary.parent.mkdir(parents=True)
        self.delay.side_effect = lambda _: self.primary.touch()
        self.assertEqual(windows_server(), self.primary)
        self.delay.assert_called_once()

    def test_selection_and_digest(self):
        self.alt.parent.mkdir(parents=True)
        self.alt.write_bytes(b"unknown")
        self.marker.write_text(self.selected)
        with self.assertRaisesRegex(DesktopError, "não validado"):
            windows_server()
        with patch("core.conversation_lock._validated_build", return_value="0.179.0") as check:
            self.assertEqual(windows_server(), self.alt)
            check.assert_called_once_with(self.alt)
            check.return_value = "0.178.0"
            with self.assertRaises(DesktopError):
                windows_server()
            self.marker.write_text("../" + self.selected)
            with self.assertRaisesRegex(DesktopError, "não reconhecida"):
                windows_server()

    def test_absent_and_partial(self):
        with self.assertRaisesRegex(DesktopError, "não encontrada"):
            windows_server()
        self.root.mkdir(parents=True)
        with self.assertRaisesRegex(DesktopError, "temporariamente"):
            windows_server()
