"""config.py (Phase 3): every setting in one place. The values are the ones
the app had before, and each module that uses one reads it from config.py,
under the name it has always had."""
import os
import unittest
from pathlib import Path

from tests import support  # noqa: F401  (the test isolation comes first)
from app import app as app_module
from app import auth, calculations_qes, config, db_import, feedback, rules_catalogue, tempstore
from app import database as db


class Settings(unittest.TestCase):
    def test_the_values_are_unchanged(self):
        self.assertEqual(
            {"HOST": "0.0.0.0", "PORT": 8000,
             "SYNC_INTERVAL_SECONDS": 60, "AUTO_REFRESH_TICK_SECONDS": 30, "DB_TIMEOUT_SECONDS": 15,
             "LOG_DAYS_SHOWN": 30, "LOGS_SHOWN": 2000, "IMPORT_HISTORY_SHOWN": 500,
             "FEEDBACK_TEXT_MAX": 2000, "FEEDBACK_MAX_FILES": 5, "FEEDBACK_MAX_FILE_BYTES": 8 * 1024 * 1024,
             "FEEDBACK_MAX_PER_HOUR": 5, "GROWTH_FLAG_PCT": 30, "AVG_COMPENSATION_MIN": 1000,
             "ALL_USERS_SEE_ALL_RECORDS": False},
            {name: getattr(config, name) for name in (
                "HOST", "PORT", "SYNC_INTERVAL_SECONDS", "AUTO_REFRESH_TICK_SECONDS", "DB_TIMEOUT_SECONDS",
                "LOG_DAYS_SHOWN", "LOGS_SHOWN", "IMPORT_HISTORY_SHOWN", "FEEDBACK_TEXT_MAX", "FEEDBACK_MAX_FILES",
                "FEEDBACK_MAX_FILE_BYTES", "FEEDBACK_MAX_PER_HOUR", "GROWTH_FLAG_PCT", "AVG_COMPENSATION_MIN",
                "ALL_USERS_SEE_ALL_RECORDS")})

    def test_the_folders_follow_the_environment(self):
        self.assertEqual(config.DURABLE_DATA_DIR, Path(os.environ["PR_DATA_DIR"]))
        self.assertEqual(config.LOCAL_DATA_DIR, Path(os.environ["PR_LOCAL_DATA_DIR"]))
        self.assertEqual(config.UPLOAD_DIR, Path(os.environ["PR_UPLOAD_DIR"]))

    def test_each_module_reads_config(self):
        same = {
            "database.DURABLE_DATA_DIR": (db.DURABLE_DATA_DIR, config.DURABLE_DATA_DIR),
            "database.LOCAL_DATA_DIR": (db.LOCAL_DATA_DIR, config.LOCAL_DATA_DIR),
            "tempstore.UPLOAD_DIR": (tempstore.UPLOAD_DIR, config.UPLOAD_DIR),
        }
        for name, (used, setting) in same.items():
            with self.subTest(name):
                self.assertIs(used, setting)
        equal = {
            "database.SYNC_INTERVAL_SECONDS": (db.SYNC_INTERVAL_SECONDS, config.SYNC_INTERVAL_SECONDS),
            "db_import.AUTO_REFRESH_TICK_SECONDS": (db_import.AUTO_REFRESH_TICK_SECONDS, config.AUTO_REFRESH_TICK_SECONDS),
            "db_import.DB_TIMEOUT_SECONDS": (db_import.DB_TIMEOUT_SECONDS, config.DB_TIMEOUT_SECONDS),
            "app.LOG_DAYS_SHOWN": (app_module.LOG_DAYS_SHOWN, config.LOG_DAYS_SHOWN),
            "app.LOGS_SHOWN": (app_module.LOGS_SHOWN, config.LOGS_SHOWN),
            "app.IMPORT_HISTORY_SHOWN": (app_module.IMPORT_HISTORY_SHOWN, config.IMPORT_HISTORY_SHOWN),
            "app.GROWTH_FLAG_PCT": (app_module.GROWTH_FLAG_PCT, config.GROWTH_FLAG_PCT),
            "feedback.TEXT_MAX": (feedback.TEXT_MAX, config.FEEDBACK_TEXT_MAX),
            "feedback.MAX_FILES": (feedback.MAX_FILES, config.FEEDBACK_MAX_FILES),
            "feedback.MAX_FILE_BYTES": (feedback.MAX_FILE_BYTES, config.FEEDBACK_MAX_FILE_BYTES),
            "feedback.MAX_PER_HOUR": (feedback.MAX_PER_HOUR, config.FEEDBACK_MAX_PER_HOUR),
            "calculations_qes.AVG_COMPENSATION_MIN": (calculations_qes.AVG_COMPENSATION_MIN, config.AVG_COMPENSATION_MIN),
            "rules_catalogue.GROWTH_FLAG_PCT": (rules_catalogue.GROWTH_FLAG_PCT, config.GROWTH_FLAG_PCT),
            "auth.ALL_USERS_SEE_ALL_RECORDS": (auth.ALL_USERS_SEE_ALL_RECORDS, config.ALL_USERS_SEE_ALL_RECORDS),
        }
        for name, (used, setting) in equal.items():
            with self.subTest(name):
                self.assertEqual(used, setting)

    def test_importing_config_creates_nothing(self):
        source = Path(config.__file__).read_text(encoding="utf-8")
        for call in ("mkdir", "open(", "write_", "connect("):
            with self.subTest(call):
                self.assertNotIn(call, source)


if __name__ == "__main__":
    unittest.main()
