import copy
import unittest
from unittest.mock import Mock

from facecast import script_gen
from facecast.classic_evidence import REFERENCES, cited_pages, evidence_issues, first_person


def example(source, basis, detail):
    return {"section":"portrait", "feature":"细节", "classic_source":source, "book_basis":basis,
            "photo_detail":detail, "lines":[basis, detail]}


class ClassicEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.mouth = example("《神相水镜集》上册卷一·《论唇》·扫描第55–56页",
                             "《神相水镜集》把上唇叫金覆，下唇叫金载。",
                             "上唇的边缘落在浅色胡须下面。")
        self.brow = example("《神相全编》卷一·《十二宫诀·一命宫》·扫描第67页",
                            "《神相全编》把两眉之间、山根之上叫作命宫。",
                            "眉头之间露出一小块明亮的皮肤。")

    def test_attribution_and_image_must_both_be_spoken(self):
        self.assertEqual(evidence_issues([self.mouth, self.brow]), [])
        for change in ({"classic_source":"随意猜的扫描页"}, {"lines":[self.mouth["photo_detail"]]},
                       {"lines":[self.mouth["book_basis"]]}, {"book_basis":"《神相水镜集》写过这个部位。"}):
            self.assertTrue(evidence_issues([{**self.mouth, **change}, self.brow]))
        free = {"lines":["脸上亮处集中在鼻尖。"]}
        self.assertTrue(evidence_issues([self.mouth, free]))
        self.assertTrue(evidence_issues([self.mouth, self.brow, {"lines":free["lines"] * 30}]))
        self.assertTrue(evidence_issues([self.mouth, self.brow, {"lines":["相书将这里称为命宫。"]}]))
        self.assertEqual(evidence_issues([self.mouth, self.brow, free]), [])

    def test_first_person_anywhere_in_formatted_copy_or_quotes(self):
        for text in ("我","我们","在我看来","咱们来看","“我记得当时”","他说：“I built it.”","笔者认为","文字中间的自我评价"):
            self.assertTrue(first_person({"scenes":[{"lines":[text]}]}))
        self.assertFalse(first_person("他出席了活动，照片中是他本人，展出的是 Apple I。"))
        self.assertFalse(first_person("该照片的原始文件出自摄影师拍摄。"))

    def test_vision_review_receives_actual_referenced_pages(self):
        sc = [self.mouth, self.brow, {"section":"life","lines":["次年推出新设计。"],"source_url":"https://example.org"}]
        script={"scenes":sc,"title":"局部观察","desc":"眉心的亮处","tags":[]}
        research={"name":"某人","wiki":{},"lifespan":"1950年—至今","facts":[],"sources":["https://example.org"]}
        client=Mock()
        result=Mock()
        result.message.content='{"ok":true,"issues":[]}'
        call=client.with_options.return_value.chat.completions.create
        call.return_value.choices=[result]
        portrait={"type":"image_url","image_url":{"url":"data:image/jpeg;base64,original-photo"}}
        self.assertEqual(script_gen._review_script(client,"mock",script,research,portrait),[])
        content=call.call_args.kwargs["messages"][1]["content"]
        self.assertIs(content[1],portrait)
        scans=list(cited_pages(sc))
        self.assertEqual([p.stem for _,p in scans], ["shui1-55","shui1-56","quan-67"])
        self.assertEqual(len([x for x in content if x['type']=='image_url']),1+len(scans))
        for _,p in scans: self.assertTrue(p.is_file())
        for source in REFERENCES: self.assertTrue(list(cited_pages([{"classic_source":source}])))

