import datetime as dt
from pathlib import Path
import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from cloud import run
from facecast import config, uploader


class PrivateWorkerTests(unittest.TestCase):
    def test_schedule_in_beijing(self):
        midnight = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
        for hour in range(24):
            now = midnight + dt.timedelta(hours=hour)
            if hour in (1, 10, 11):
                run.check_time(now)
            else:
                with self.assertRaises(ValueError):
                    run.check_time(now)

    def test_private_root(self):
        for unsafe in ["", "output", str(run.CODE), str(run.CODE / "secrets")]:
            with patch.dict(os.environ, {"FACECAST_STATE_DIR": unsafe}):
                with self.assertRaises(ValueError):
                    run.state_path()

    def test_do_not_reseed_or_run_without_receipts(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(RuntimeError):
                run.check_state(root)
            run.initialize(root)
            total, count = run.check_state(root)
            self.assertGreaterEqual(total, count)
            self.assertGreaterEqual(count, 30)
            with self.assertRaises(FileExistsError):
                run.initialize(root)
            pending = root / "data/daily/2099-07-23.json"
            pending.write_text(json.dumps({"phase": "submitting"}), encoding="utf-8")
            with self.assertRaises(RuntimeError):
                run.check_state(root)
            pending.write_text("{}", encoding="utf-8")
            (root / "data/history.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                run.check_state(root)

    def test_reuse_updated_private_state(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"BILI_COOKIES_JSON": '{"fixture":1}'}):
            root = Path(folder)
            (root / "secrets").mkdir()
            run.install_login(root)
            self.assertNotIn("BILI_COOKIES_JSON", os.environ)
            file = root / "secrets/cookies.json"
            file.write_text('{"fixture":2}', encoding="utf-8")
            os.environ["BILI_COOKIES_JSON"] = '{"fixture":1}'
            run.install_login(root)
            self.assertEqual(json.loads(file.read_text(encoding="utf-8")), {"fixture": 2})

    def test_no_auto_upload_linux_defaults(self):
        with patch.object(config, "os", Mock(name="linux")) as platform, patch.object(config, "load_dotenv"):
            platform.name = "posix"
            cfg = config.load_config(run.CODE / "config.yaml")
        self.assertFalse(cfg["upload"]["enabled"])
        self.assertEqual(cfg["tts"]["narration_tempo"], 1.10)
        self.assertEqual(cfg["upload"]["publish_time"], "19:00")
        self.assertTrue(cfg["video"]["font"].endswith("NotoSansCJK-Bold.ttc"))
        self.assertEqual(cfg["upload"]["biliup_path"], "tools/biliup/biliup")

    def test_no_raw_upload_output(self):
        with TemporaryDirectory() as folder, patch.object(uploader, "check_ready", return_value=("noop", "fixture")), \
             patch.object(uploader, "renew_login"), patch.object(uploader.subprocess, "run") as sub:
            sub.return_value = Mock(returncode=0, stdout=b"raw-body", stderr=b"")
            path = Path(folder)
            with self.assertRaises(RuntimeError):
                uploader.upload({"upload": {"tid": 228}}, path / "video.mp4", path / "c.jpg", "", "", [])
            self.assertNotIn("raw-body", (path / "upload.log").read_text(encoding="utf-8"))

