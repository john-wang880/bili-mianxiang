import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from facecast import daily
from facecast.topics import History


class DailyWorkflowTest(unittest.TestCase):
    def test_prepare_then_submit_once_even_if_invoked_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "episode"
            def history():
                return History(root / "history.json")
            def produce(cfg, store, day, name, note, job_dir):
                job_dir.mkdir()
                for artifact in ("meta.json", "video.mp4", "cover.jpg"):
                    (job_dir / artifact).write_bytes(b"{}")
            def submit(cfg, store, job_dir):
                store.upsert(job_dir.name, topic="fixture", status="uploaded", publish_date="2026-12-01")
                return {"bvid": "test", "title": "test"}
            cfg = {"upload": {"enabled": True}, "channel": {"start_day": 1}}
            morning = dt.datetime(2026, 12, 1, 9, tzinfo=daily.BEIJING)
            evening = morning.replace(hour=19)
            history().upsert("bonus", topic="another person", day=8, status="uploaded",
                             publish_date="2026-12-01", extra_release=True)
            self.assertEqual(history().published_on(morning.date())["job_id"], "bonus")
            with patch.object(daily, "History", side_effect=history), \
                 patch.object(daily, "discover", return_value={"person":"fixture","note":"","source":"queue"}) as selection, \
                 patch.object(daily, "new_job_dir", return_value=folder), \
                 patch.object(daily, "produce", side_effect=produce) as generation, \
                 patch.object(daily, "publish", side_effect=submit) as send, \
                 patch.object(daily, "check_ready"), patch.object(daily.dt, "datetime") as clock:
                clock.now.return_value = morning
                daily.run(cfg, morning, root)
                self.assertEqual(daily.read_record(root/"2026-12-01.json")["phase"], "ready")
                send.assert_not_called()
                daily.run(cfg, morning.replace(hour=18), root)
                clock.now.return_value = evening
                daily.run(cfg, evening, root)
                daily.run(cfg, evening, root)
                selection.assert_called_once()
                generation.assert_called_once()
                send.assert_called_once()
                self.assertEqual(daily.read_record(root/"2026-12-01.json")["bvid"], "test")

    def test_unknown_submission_is_not_duplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = dt.datetime(2026, 12, 1, 19, tzinfo=daily.BEIJING)
            daily.write_record(root/"2026-12-01.json", {"folder":"fixture"}, "submitting")
            with patch.object(daily, "History", return_value=History(root/"history.json")), patch.object(daily, "publish") as publish:
                with self.assertRaises(RuntimeError):
                    daily.run({"upload":{"enabled":True}}, now, root)
                publish.assert_not_called()

    def test_independent_history_instances_merge_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "history.json"
            first, second = History(file), History(file)
            first.upsert("workbench", status="generated")
            second.upsert("daily", status="generated")
            first.upsert("workbench", status="uploaded")
            self.assertEqual(History(file).get("workbench")["status"], "uploaded")
            self.assertEqual(History(file).get("daily")["status"], "generated")
