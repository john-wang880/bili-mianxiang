import io
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from facecast import photo_picker as picker, script_gen, server
from facecast.config import load_config
from facecast.real_image import freeze_portrait, load_frozen_portrait


def picture():
    data = io.BytesIO()
    Image.new("RGB", (90, 120), "#815d3b").save(data, "PNG")
    return data.getvalue()


class PhotoPickerTest(unittest.TestCase):
    def test_selection_saved_before_queueing_and_confined_to_episode(self):
        manager = server.JobManager.__new__(server.JobManager)
        manager.jobs, manager.q = {}, queue.Queue()
        src = picker.checked_photo(picture(), {"origin": "local"})
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "new_job_dir",
                side_effect=lambda person, jid: Path(tmp) / jid):
            job = manager.submit("瑞·达利欧", "", False, None, src)
            automatic = manager.submit("瑞·达利欧", "", False, None)
            folder = Path(job["dir"])
            research = {"wiki": {"qid": "Q7297378"}}
            manual = picker.episode_photo(folder, "瑞·达利欧", research)
            self.assertEqual(manual.read_bytes(), src.data)
            self.assertIsNone(picker.episode_photo(Path(automatic["dir"]), "瑞·达利欧", research))
            _, frozen = freeze_portrait(manual, folder)
            self.assertEqual(load_frozen_portrait(frozen, folder, None).read_bytes(), src.data)
            self.assertEqual(frozen["credit"], "")

    def test_commons_credit_and_person_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            info = {"wikidata_id": "Q7297378", "origin": "commons", "file": "Photo B", "license": "CC BY 2.0",
                    "artist": "Photographer"}
            picker.checked_photo(picture(), info).save(folder, "达里奥")
            self.assertIsNone(picker.episode_photo(folder, "达里奥", {"wiki": {"qid": "different"}}))
            self.assertIsNone(picker.episode_photo(folder, "另一个人", {"wiki": {"qid": "Q7297378"}}))
            path = picker.episode_photo(folder, "达里奥", {"wiki": {"qid": "Q7297378"}})
            _, source = freeze_portrait(path, folder)
            self.assertIn("Photographer", source["credit"])

    def test_actual_writer_uses_selected_picture_and_automatic_still_works(self):
        cfg = load_config()
        research = {"name": "瑞·达利欧", "wiki": {"qid": "Q7297378"}, "sources": [],
                    "lifespan": "1949年—至今", "facts": []}
        with tempfile.TemporaryDirectory() as tmp, patch.object(script_gen, "research_person", return_value=research), \
             patch.object(script_gen, "find_researched_image", return_value=None) as default:
            folder = Path(tmp)
            with self.assertRaisesRegex(ValueError, "真实原图"):
                script_gen.generate_script(cfg, 1, "达里奥", job_dir=folder)
            default.assert_called_once()
            picker.checked_photo(picture(), {"origin": "local"}).save(folder, "达里奥")
            # 即使传记资料不足，也先按人物身份选定并冻结本期照片。
            with self.assertRaisesRegex(ValueError, "可核查"):
                script_gen.generate_script(cfg, 1, "达里奥", job_dir=folder)
            default.assert_called_once()
            self.assertEqual(next(folder.glob("portrait_source_*")).read_bytes(), picture())

    def test_invalid_file_and_foreign_candidate_rejected(self):
        with self.assertRaises(ValueError):
            picker.checked_photo(b"invalid", {})
        with patch.object(picker, "gallery", return_value={"photos": []}), self.assertRaises(ValueError):
            picker.download_choice({}, "瑞·达利欧", "another-person")
