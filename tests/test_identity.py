import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from facecast import research
from facecast.real_image import find_researched_image


def entity(qid, name, title, birth, description):
    return {"qid": qid, "name": name, "names": [name, title], "title": title, "birth": birth,
            "status": "living", "extract": description, "url": "https://en.wikipedia.org/wiki/" + qid,
            "entity_url": "https://www.wikidata.org/wiki/" + qid}


RAY = entity("Q7297378", "瑞·达利欧", "Ray Dalio", "1949", "桥水创始人")
OTHER = entity("fixture_other", "达里奥·阿莫代伊", "Dario Amodei", "1983", "Anthropic 联合创始人")


class IdentityTest(unittest.TestCase):
    def run_case(self, person, entries, candidate, note="", pin=False, extras=None):
        config = {"content": {"person_aliases": {person: {"title": "Ray Dalio", "qid": RAY["qid"]}} if pin else {}}}
        web = {"identity": "resolved", "name": candidate["name"], "wiki_title": candidate["title"],
               "wiki_language": "en", "note_hint": "Anthropic", "birth": candidate["birth"],
               "birth_url": "https://example.org/bio", "facts": [
                   {"claim": "任职于另一家机构", "subject": OTHER["name"], "url": "https://example.org/other"}]}
        web.update(extras or {})
        with patch.object(research, "_wiki", side_effect=lambda title, lang: entries.get(title, {})), \
             patch.object(research, "_search", return_value=web):
            return research.research_person(config, person, note)

    def test_pinned_alias_discards_other_founder_and_year(self):
        r = self.run_case("达里奥", {x["title"]: x for x in (RAY, OTHER)}, OTHER, pin=True)
        self.assertEqual((r["name"], r["lifespan"], r["facts"]), (RAY["name"], "1949年—至今", []))
        self.assertNotIn("https://example.org/bio", r["sources"])

    def test_same_entity_rejects_wrong_fact_subject(self):
        r = self.run_case("Ray Dalio", {"Ray Dalio": RAY}, RAY)
        self.assertEqual(r["mode"], "web_search")
        self.assertFalse(r["facts"])

    def test_wrong_display_name_cannot_override_verified_entry(self):
        r = self.run_case("Ray Dalio", {"Ray Dalio": RAY}, RAY, extras={"name": OTHER["name"]})
        self.assertEqual((r["mode"], r["name"]), ("wikipedia", RAY["name"]))

    def test_unexplained_conflict_does_not_select_a_person_or_an_image(self):
        r = self.run_case("王强", {"王强": RAY, OTHER["title"]: OTHER}, OTHER)
        self.assertTrue(r["ambiguous"])
        self.assertFalse(r["sources"])
        self.assertIsNone(find_researched_image({"kepu": {}}, "王强", r))

    def test_bare_disambiguation_does_not_accept_the_first_search_hit(self):
        r = self.run_case("达里奥", {"达里奥": {"disambiguation": True}, OTHER["title"]: OTHER}, OTHER)
        self.assertTrue(r["ambiguous"])

    def test_user_context_can_disambiguate(self):
        entries = {"达里奥": {"disambiguation": True}, OTHER["title"]: OTHER}
        r = self.run_case("达里奥", entries, OTHER, note="指 Anthropic 的 Dario Amodei")
        self.assertEqual(r["identity_check"]["qid"], OTHER["qid"])

    def test_shared_occupation_alone_cannot_substitute_an_unrelated_name(self):
        r = self.run_case("张三", {OTHER["title"]: OTHER}, OTHER, note="Anthropic 创始人")
        self.assertTrue(r["ambiguous"])

    def test_unsigned_shorthand_photo_does_not_override_verified_name(self):
        with TemporaryDirectory() as tmp:
            cfg = {"kepu": {"person_image_dir": tmp, "real_image_auto": False}}
            data = {"wiki": RAY, "name": RAY["name"]}
            (Path(tmp) / "达里奥.jpg").write_bytes(b"ambiguous file")
            self.assertIsNone(find_researched_image(cfg, "达里奥", data))
            photo = Path(tmp) / "Ray Dalio.jpg"
            photo.write_bytes(b"explicit file")
            self.assertEqual(find_researched_image(cfg, "达里奥", data), photo)


if __name__ == "__main__":
    unittest.main()
