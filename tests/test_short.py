import datetime as dt
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch, Mock

from facecast import daily, editorial, photo_picker, render
from facecast.captions import timed_parts, split_caption
from facecast.classic_evidence import REFERENCES
from facecast.config import load_config
from facecast.topics import History


def portrait(text, basis=""):
    return {"scenes":[{"section":"portrait","lines":[text],"book_basis":basis}]}


class ShortTest(unittest.TestCase):
    def test_same_recording_three_captions(self):
        text = "从面相上来看，这张脸乍看端端正正，像要拍证件照；多看一眼，那两只眼睛已经往旁边看了。"
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.wav'
            with wave.open(str(path),'wb') as f:
                f.setparams((1,2,24000,0,'NONE',''))
                for val,length in ((1000,1.24),(0,.12),(1000,2.92),(0,.34),(1000,3.04),(0,.7)):
                    f.writeframes(val.to_bytes(2,'little')*int(24000*length))
            parts = timed_parts(text,path,8.36)
            self.assertEqual([p[2] for p in parts], ["从面相上来看，","这张脸乍看端端正正，像要拍证件照；","多看一眼，那两只眼睛已经往旁边看了。"])
            self.assertAlmostEqual(parts[2][0],4.45,places=1)
            self.assertEqual(parts[-1][1],8.36)
            self.assertTrue(all(a[1]==b[0] for a,b in zip(parts,parts[1:])))

    def test_dates_and_books_are_intact(self):
        cfg=load_config()
        self.assertEqual(cfg["content"]["target_seconds"],165)
        for text in ("《神相全编》把两眉之间称为命宫。照片里的眉毛比较浅。", "一九七二年，贝尔和同事把这台电视游戏机带到了大家眼前。"):
            parts=split_caption(text,7)
            self.assertEqual("".join(parts),text)
            self.assertTrue(all(0<len(p.rstrip("，。"))<=18 for p in parts))
            self.assertTrue("《神相全编》" in parts[0] or "一九七二年" in parts[0])
            for p in parts:
                f,rows=render._caption_rows(p,cfg)
                self.assertLessEqual(len(rows),2)
                self.assertTrue(all(f.getlength(row)<=cfg["video"]["width"]*.91 for row in rows))
        for spoken,year in (("某人，一九七零年至今。","1970-今"),("某人，一九二二年至二零一四年。","1922-2014")):
            script={"scenes":[{"section":"identity","lines":[spoken]}]}
            cues=render._cue_plan(script,[(None,5.)],True)
            self.assertEqual(len(cues),1)
            self.assertIn(year,cues[0].text)
            self.assertEqual(script["scenes"][0]["lines"][0],spoken)

    def test_scans_follow_spoken_reference_only(self):
        ref=next(k for k in REFERENCES if '三停者' in k)
        basis="上停看额头，中停看鼻子。"
        scene={"section":"portrait","classic_source":ref,"book_basis":basis,"lines":["照片里有个细节。",basis,"再看照片。"]}
        tracks=[(None,2.)]*3
        self.assertEqual([c.scan for c in render._cue_plan({"scenes":[scene]},tracks,True)],["","shui1-40",""])
        self.assertFalse(any(c.scan for c in render._cue_plan({"scenes":[scene]},tracks,False)))

    def test_recent_history_and_repeated_passages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            h=History(root/'history.json')
            for i in range(13):
                d=root/str(i)
                d.mkdir()
                (d/'script.json').write_text(json.dumps(dict(portrait("这张照片有一个看一眼就容易忽视的细节就在嘴角。"),topic=str(i))),encoding='utf8')
                h.upsert(str(i),topic=str(i),status="generated" if i==12 else "uploaded",path=str(d))
            old=editorial.recent_scripts("11",h)
            self.assertEqual([s['topic'] for s in old],list(map(str,range(10,0,-1))))
            self.assertTrue(editorial.repeat_issues(portrait("这张照片有一个看一眼就容易忽视的细节就在嘴角。"),old))
            self.assertTrue(editorial.repeat_issues(portrait("眼镜和镜片，镜架和镜腿，镜框和镜桥。"),[]))
            basis="《神相全编》把命宫的位置放在两眉之间、山根之上。"
            same=portrait("从面相上来看，"+basis+"眉头的位置很清楚。",basis)
            self.assertFalse(editorial.repeat_issues(same,[same]))

    def test_auto_photo_prefers_clear_photo_and_manual_wins(self):
        photos=[{"id":str(i),"wikidata_id":q} for i,q in enumerate(["wrong","Q2","Q2"])]
        candidates=[Mock(info={"wikidata_id":"Q2"}),Mock(info={"wikidata_id":"Q2"})]
        with tempfile.TemporaryDirectory() as tmp, patch.object(photo_picker,"gallery",return_value={"photos":photos}), \
                patch.object(photo_picker,"download_choice",side_effect=candidates) as download, \
                patch.object(photo_picker,"_photo_score",side_effect=[.1,2.1]):
            folder=Path(tmp)
            self.assertTrue(photo_picker.choose_photo({},"选题","Q2",folder))
            candidates[0].save.assert_not_called()
            candidates[1].save.assert_called_once_with(folder,"选题")
            (folder/"selected-photo.json").touch()
            self.assertFalse(photo_picker.choose_photo({},"选题","Q2",folder))
            self.assertEqual(download.call_count,2)

    def test_reuse_visual_analysis_only_for_same_photo(self):
        cfg={"openai":{"text_model":"mock"}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(editorial,"analyze_image",return_value={"details":["眉尾起伏"]}) as vision:
            for sha in ("first","first","second"):
                result=editorial.observe(cfg,Path('test.png'),Path(tmp),{"sha256":sha},"人物")
            self.assertIn("《论眉》",editorial.writing_notes(result,[]))
            self.assertEqual(vision.call_count,2)

    def test_source_keys_only_expand_known_values(self):
        books, urls = editorial.source_keys({"sources":["https://example.org/one","https://example.org/two"]})
        data={"identity_brief":{"source_url":"S1"},
              "life_facts":[{"source_url":"S2"},{"source_url":"S8"}],
              "portrait_details":[{"classic_source":"B1"},{"classic_source":"B999"}]}
        editorial.expand_sources(data,books,urls)
        self.assertIn(data["portrait_details"][0]["classic_source"],REFERENCES)
        self.assertEqual(data["portrait_details"][1]["classic_source"],"B999")
        self.assertEqual(data["identity_brief"]["source_url"],"https://example.org/one")
        self.assertEqual(data["life_facts"][0]["source_url"],"https://example.org/two")
        self.assertEqual(data["life_facts"][1]["source_url"],"S8")

    def test_recent_attention_and_queue(self):
        day=dt.date(2026,12,1)
        high={"title":"high","pageviews":{"a":99,"b":None}}
        low={"title":"low","pageviews":{"a":32}}
        self.assertLess(daily._rank(high,day),daily._rank(low,day))
        with patch.object(daily,'load_queue',return_value=[{'name':'指定人物','note':''}]),patch.object(daily,'_get') as get:
            self.assertEqual(daily.discover({},day,Mock(published=lambda:[],used_topics=lambda:set()))["person"],"指定人物")
            get.assert_not_called()

