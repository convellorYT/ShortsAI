import tempfile
import unittest
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_updater import cleanup_update_backups, finalize_successful_update, install_staged_update


class WindowsUpdaterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="shortsai_updater_test_")
        self.root = Path(self.temp.name)
        self.target = self.root / "ShortsAI-Windows-x64"
        self.stage = self.root / "stage"
        self.target.mkdir()
        (self.target / "ShortsAI.exe").write_text("old app", encoding="utf-8")
        (self.target / "resultados").mkdir()
        (self.target / "resultados" / "keep.txt").write_text("user data", encoding="utf-8")
        (self.stage / "_internal").mkdir(parents=True)
        (self.stage / "ShortsAI.exe").write_text("new app", encoding="utf-8")
        (self.stage / "_internal" / "app.dat").write_text("new files", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_retries_temporary_access_denial_and_preserves_backup(self):
        original_replace = __import__("os").replace
        calls = []

        def fail_once_then_replace(source, destination):
            calls.append((source, destination))
            if len(calls) == 1:
                raise PermissionError(5, "Acceso denegado")
            return original_replace(source, destination)

        with mock.patch("windows_updater.os.replace", side_effect=fail_once_then_replace), \
             mock.patch("windows_updater.time.sleep"):
            backup = install_staged_update(self.target, self.stage, ["resultados"])

        self.assertEqual(len(calls), 2)
        self.assertEqual((self.target / "ShortsAI.exe").read_text(encoding="utf-8"), "new app")
        self.assertEqual((self.target / "resultados" / "keep.txt").read_text(encoding="utf-8"), "user data")
        self.assertEqual((backup / "ShortsAI.exe").read_text(encoding="utf-8"), "old app")

    def test_startup_cleanup_removes_backup_directories(self):
        old_one = self.root / (self.target.name + ".backup-one")
        old_two = self.root / (self.target.name + ".backup-two")
        old_one.mkdir()
        old_two.mkdir()
        (old_one / "large-file.dat").write_text("old", encoding="utf-8")

        removed = cleanup_update_backups(self.target)

        self.assertEqual({path.resolve() for path in removed}, {old_one.resolve(), old_two.resolve()})
        self.assertEqual(list(self.root.glob(self.target.name + ".backup-*")), [])

    def test_successful_startup_removes_old_and_current_backups(self):
        backup = install_staged_update(self.target, self.stage, ["resultados"])
        older = self.root / (self.target.name + ".backup-older")
        older.mkdir()
        (older / "old.txt").write_text("old", encoding="utf-8")
        process = mock.Mock()
        process.poll.return_value = None

        self.assertTrue(finalize_successful_update(self.target, backup, process, startup_delay=0))
        self.assertEqual(list(self.root.glob(self.target.name + ".backup-*")), [])

    def test_failed_startup_restores_previous_installation(self):
        backup = install_staged_update(self.target, self.stage, ["resultados"])
        process = mock.Mock()
        process.poll.return_value = 1

        self.assertFalse(finalize_successful_update(self.target, backup, process, startup_delay=0))
        self.assertEqual((self.target / "ShortsAI.exe").read_text(encoding="utf-8"), "old app")
        self.assertEqual((self.target / "resultados" / "keep.txt").read_text(encoding="utf-8"), "user data")
        self.assertFalse(backup.exists())

    def test_permanent_access_denial_leaves_original_install_untouched(self):
        with mock.patch("windows_updater.os.replace", side_effect=PermissionError(5, "Acceso denegado")), \
             mock.patch("windows_updater.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "instalación original se ha dejado intacta"):
                install_staged_update(self.target, self.stage, ["resultados"])

        self.assertEqual((self.target / "ShortsAI.exe").read_text(encoding="utf-8"), "old app")
        self.assertEqual((self.target / "resultados" / "keep.txt").read_text(encoding="utf-8"), "user data")
        self.assertEqual(list(self.root.glob("ShortsAI-Windows-x64.backup-*")), [])

    def test_failed_copy_rolls_original_install_back(self):
        original_copytree = __import__("shutil").copytree

        def fail_staged_copy(source, destination, *args, **kwargs):
            if Path(source).resolve() == self.stage.resolve():
                raise OSError("simulated copy failure")
            return original_copytree(source, destination, *args, **kwargs)

        with mock.patch("windows_updater.shutil.copytree", side_effect=fail_staged_copy):
            with self.assertRaisesRegex(OSError, "simulated copy failure"):
                install_staged_update(self.target, self.stage, ["resultados"])

        self.assertEqual((self.target / "ShortsAI.exe").read_text(encoding="utf-8"), "old app")
        self.assertEqual((self.target / "resultados" / "keep.txt").read_text(encoding="utf-8"), "user data")


if __name__ == "__main__":
    unittest.main()
