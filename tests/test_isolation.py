"""The guard rails themselves: every app folder is a temporary one, and the
share copy and the database server connection are switched off."""
import unittest
from pathlib import Path

from tests import support
from app import database as db
from app import config, db_import, feedback, tempstore


class Isolation(unittest.TestCase):
    def test_every_app_folder_is_temporary(self):
        for path in (db.DURABLE_DATA_DIR, db.LOCAL_DATA_DIR, tempstore.UPLOAD_DIR, feedback.ATTACHMENT_DIR, config.LOG_DIR):
            with self.subTest(path=str(path)):
                self.assertTrue(Path(path).resolve().is_relative_to(support.ROOT))
                self.assertTrue(support.ROOT.name.startswith("pr-tests-"))

    def test_share_copy_is_off(self):
        for name in ("sync_now", "_start_background_sync", "_hydrate_from_durable", "_migrate_renamed_dbs"):
            with self.subTest(name=name):
                self.assertEqual(getattr(db, name).__name__, "_switched_off")

    def test_database_server_connection_is_off(self):
        self.assertEqual(db_import.start_auto_refresh.__name__, "_switched_off")
        with self.assertRaises(AssertionError):
            db_import.connect("jdbc:oracle:thin:@//db.example.invalid:1521/TEST", "user", "password")

    def test_reset_refuses_real_folders(self):
        with self.assertRaises(RuntimeError):
            support._temporary(Path(__file__).resolve().parent.parent / "data")
