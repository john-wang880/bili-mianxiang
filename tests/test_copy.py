import unittest
import json
from unittest.mock import Mock, patch
from pathlib import Path
from facecast.portrait_copy import balance, in_range, structure_issues

from facecast import pipeline, script_gen
from facecast.render import _identity_caption
from facecast.tts import _spoken_line


def draft(lines, **fields):
    return script_gen.normalize_script({"lines": lines, **fields}, "瑞·达利欧")


class EditorialCopyTest(unittest.TestCase):
    def test_previous_disclaimers_rejected_in_each_public_field(self):
        for line in ("但创办桥水，并不能验证鼻相的断语。", "这张脸可以和履历对读，却解释不了他的选择。"):
            self.assertTrue(script_gen.defensive_excerpt(draft([line])))
        for field in ("title", "cover_text", "desc", "tags"):
            value = ["仅供参考"] if field == "tags" else "仅供参考"
            self.assertTrue(script_gen.defensive_excerpt(draft(["1975年，他创办桥水。"], **{field: value})))

    def test_subtitles_keep_natural_spoken_clause(self):
        sentence = "木桶朝马力欧滚过来，玩家得等它靠近了再按按钮，让马力欧从木桶上跳过去。"
        self.assertEqual(draft([sentence])["scenes"][0]["lines"], [sentence])

    def test_old_source_fallback_requires_new_portrait_copy(self):
        script = draft(["团队开展了针对相关问题的研究。"])
        script.update(copy_rule=script_gen.COPY_RULE, fact_review={"status": "sources_only"}, research={"name": "某人"})
        with patch.object(script_gen, "get_client"), patch.object(script_gen, "_review_script", return_value=["换成具体动作"]) as review:
            self.assertFalse(script_gen.reusable_copy({"openai":{"text_model":"test"}}, script))
            review.assert_not_called()

    def test_question_is_spoken_in_one_take(self):
        question = "给新车提要求时，本田技研工业的创始人拿送荞麦面的外送员举例：换挡的时候，能不能不用手捏离合？"
        self.assertGreater(len(question), 44)
        self.assertEqual(draft([question])["scenes"][0]["lines"], [question])

    def test_opening_caption_formats_only_known_dates(self):
        examples = [
            ("约翰·卡马克，一九七零年至今。", "约翰·卡马克，1970-今。"),
            ("拉尔夫·贝尔，一九二二年至二零一四年。", "拉尔夫·贝尔，1922-2014。"),
            ("某先生（一九〇六年—一九九一年）。", "某先生（1906-1991）。"),
            ("某人（约公元前230年—公元前180年）。", "某人（约公元前230-公元前180）。"),
            ("某人（1940年—卒年不详）。", "某人（1940年—卒年不详）。"),
            ("一九七零年，他开始编程。", "一九七零年，他开始编程。"),
        ]
        for spoken, displayed in examples:
            with self.subTest(line=spoken):
                self.assertEqual(_identity_caption(spoken), displayed)

    def test_spoken_dates_preserve_the_caption_and_year_uncertainty(self):
        self.assertEqual(_spoken_line("本田宗一郎（1906年—1991年）。"), "本田宗一郎，一九零六年至一九九一年。")
        self.assertEqual(_spoken_line("李飞飞（1976年—至今）。"), "李飞飞，一九七六年至今。")
        approximate = "某人（约1040年—1100年）。"
        self.assertEqual(_spoken_line(approximate), approximate)

    def _portrait_fixture(self):
        url = "https://example.org/archive"
        research = {"name":"某人", "lifespan":"1900年—1970年", "sources":[url], "facts":[], "wiki":{}}
        cfg = {"content":{"scenes":1, "target_seconds":43}, "channel":{"series_name":"测试"}, "openai":{"text_model":"model"}}
        photo = {"type":"image_url", "image_url":{"url":"data:image/jpeg;base64,fixture"}}
        p1 = "《麻衣相法》把一字眉和卧蚕眉并排画出。"
        d1 = "眼前这道眉梢往上提，眼尾落在下面，两条线在外侧分得更开。"
        p2 = "《神相全编》把两眉之间、山根以上称作命宫。"
        d2 = "两道眉头中间留出一块亮处，顺着鼻梁往上看就能找到。"
        impression = "眉线比眼下的影子更清楚。"
        contrast = "眉峰能找到，眼尾在阴影里却淡了下去。"
        closing = "眉间这束光把两边眉头分开了。"
        data = {"identity_brief":{"lines":["他是编者。"],"source_url":url},
                "visual_argument":{"impression":impression,"contrast":contrast,"closing":closing},"portrait_details":[
            {"feature":"眉梢", "classic_source":"《麻衣相法》上册卷二·眉形图·扫描第60页", "book_basis":p1, "photo_detail":d1, "lines":["从面相上来看，"+impression,p1+d1,contrast]},
            {"feature":"鼻根", "classic_source":"《神相全编》卷一·《十二宫诀·一命宫》·扫描第67页", "book_basis":p2, "photo_detail":d2, "lines":[p2+d2,closing]}],
            "life_facts":[{"source_url":url,"lines":[x]} for x in ("他编成了第一部图册。","隔年又出版了第二册，收录此前没有刊印的旧图，供读者对照。")]}
        return cfg, research, photo, data

    def test_guidance_reaches_writer_reviewer_and_revision(self):
        cfg, research, photo, data = self._portrait_fixture()
        client = Mock()
        writer = client.chat.completions.create
        reviewer = client.with_options.return_value.chat.completions.create

        def reply(value):
            item = Mock()
            item.message.content = json.dumps(value, ensure_ascii=False)
            return Mock(choices=[item])

        first = json.loads(json.dumps(data))
        first["portrait_details"][0]["lines"].insert(1, "先把眼睛遮住。")
        writer.side_effect = [reply(first), reply(data)]
        issue = "删掉先把眼睛遮住，直接对照眉梢与眼尾。"
        reviewer.side_effect = [reply({"ok": False, "issues": [issue]}),
                                reply({"ok": True, "issues": [], "notes": ["可选润色"]})]
        old = {"timing_feedback": "上版实际时长 50 秒。", "fact_review": {"status": "passed"},
               "scenes": [{"section": "identity", "lines": ["程序添加的片头"]},
                          {"section": "portrait", "lines": ["原稿的眉眼段。"], "image_prompt": "不回传的字段"}]}
        with patch.object(script_gen, "research_person", return_value=research), \
             patch.object(script_gen, "find_researched_image", return_value=Path("photo.jpg")), \
             patch.object(script_gen, "_portrait_input", return_value=photo), \
             patch.object(script_gen, "recent_scripts", return_value=[]), \
             patch.object(script_gen, "get_client", return_value=client):
            result = script_gen.generate_script(cfg, 1, "某人", timing_feedback=pipeline._timing_notes(old))
        self.assertEqual((writer.call_count, reviewer.call_count), (2, 2))
        messages = writer.call_args.kwargs["messages"]
        self.assertIn(script_gen.WRITING_GUIDE, messages[0]["content"])
        self.assertIn("下一句就让人看见依据", messages[0]["content"])
        context = messages[1]["content"][0]["text"]
        for text in ("上版实际时长 50 秒", "原稿的眉眼段。", "保留主线"):
            self.assertIn(text, context)
        for text in ("程序添加的片头", "不回传的字段"):
            self.assertNotIn(text, context)
        review = reviewer.call_args.kwargs["messages"][0]["content"]
        self.assertIn(script_gen.REVIEW_GUIDE, review)
        self.assertNotIn(script_gen.WRITING_GUIDE, review)
        self.assertIn(issue, messages[-1]["content"])
        self.assertIn("重复就合并", messages[-1]["content"])
        self.assertEqual(result["fact_review"], {"status": "passed", "revised": True})
        self.assertNotIn("先把眼睛遮住", str(result["scenes"]))

    def test_no_previous_text_on_first_pass_or_unreviewed_draft(self):
        self.assertEqual(pipeline._timing_notes(None), "")
        cached = {"scenes": [{"section": "life", "lines": ["旧版本。"]}]}
        self.assertEqual(pipeline._timing_notes(cached), "")
        cached["timing_feedback"] = "只留时长意见"
        self.assertEqual(pipeline._timing_notes(cached), "只留时长意见")

    def test_production_config_skips_review_but_keeps_sources_gate(self):
        from facecast.config import load_config
        cfg, research, photo, data = self._portrait_fixture()
        cfg["content"]["separate_script_review"] = load_config()["content"]["separate_script_review"]
        self.assertFalse(cfg["content"]["separate_script_review"])
        client = Mock()
        choice = Mock()
        choice.message.content = json.dumps(data)
        client.chat.completions.create.return_value.choices = [choice]
        with patch.object(script_gen, "research_person", return_value=research) as lookup, \
             patch.object(script_gen, "find_researched_image", return_value=Path("photo.jpg")), \
             patch.object(script_gen, "_portrait_input", return_value=photo), \
             patch.object(script_gen, "recent_scripts", return_value=[]), \
             patch.object(script_gen, "get_client", return_value=client), \
             patch.object(script_gen, "_review_script") as review:
            result = script_gen.generate_script(cfg, 1, "某人")
            self.assertEqual(result["fact_review"]["status"], "skipped")
            review.assert_not_called()
            lookup.return_value = {**research, "sources": []}
            with self.assertRaisesRegex(ValueError, "可核查的生平资料"):
                script_gen.generate_script(cfg, 1, "某人")
            review.assert_not_called()
        client.chat.completions.create.assert_called_once()

    def test_interrupted_photo_review_retries_same_structured_draft(self):
        cfg, research, photo, data = self._portrait_fixture()
        client = Mock()
        choice = Mock()
        choice.message.content = json.dumps(data)
        client.chat.completions.create.return_value.choices = [choice]
        with patch.object(script_gen, "research_person", return_value=research), \
             patch.object(script_gen, "find_researched_image", return_value=Path("photo.jpg")), \
             patch.object(script_gen, "_portrait_input", return_value=photo), \
             patch.object(script_gen, "get_client", return_value=client), \
             patch.object(script_gen, "_review_script", side_effect=[TimeoutError(), []]) as review:
            result = script_gen.generate_script(cfg, 1, "某人")
        self.assertEqual(review.call_count, 2)
        self.assertIs(review.call_args_list[0].args[2], review.call_args_list[1].args[2])
        self.assertIs(review.call_args.args[-1], photo)
        client.chat.completions.create.assert_called_once()
        self.assertEqual([s["section"] for s in result["scenes"]], ["identity","intro","portrait","portrait","life","life"])
        self.assertTrue(in_range(balance(result, "")))
        self.assertFalse(in_range(balance(result, "", [4, 1, 1, 1, 1, 1, 1, 3, 1])))
        opening = script_gen._opening(research)
        self.assertEqual(result["scenes"][0]["lines"], [opening])
        self.assertEqual(_spoken_line(opening), "某人，一九零零年至一九七零年。")
        for key in ("contrast","closing"):
            broken = {**result, "visual_argument":{**result["visual_argument"],key:"未念出来的句子。"}}
            self.assertTrue(structure_issues(broken, research, opening))
        from copy import deepcopy
        for section, replacement in [(1,["大家好。"]),(1,["第一句。","第二句。","第三句。"]),(2,["从五官来看。"])]:
            changed = deepcopy(result)
            changed["scenes"][section]["lines"] = replacement
            self.assertTrue(structure_issues(changed, research, opening))
        old_order = {**result, "scenes": result["scenes"][1:3] + result["scenes"][:1] + result["scenes"][3:]}
        self.assertTrue(structure_issues(old_order, research, opening))
        result["scenes"][-1]["source_url"] = "https://example.org/wrong"
        self.assertTrue(structure_issues(result, research, script_gen._opening(research)))

    def test_fact_qualifiers_and_ordinary_negatives_are_allowed(self):
        script = draft(["生年不详，卒于公元前233年。", "传统相学称额部为上停。", "交易失败后，他没有离开纽约。"])
        self.assertFalse(script_gen.defensive_excerpt(script))

    def test_resume_old_offending_script_does_not_reuse_it(self):
        script = draft(["这张脸可以和履历对读，却解释不了他的选择。"])
        with patch.object(script_gen, "get_client") as client:
            self.assertFalse(script_gen.reusable_copy({}, script))
            client.assert_not_called()

    def test_empty_sources_produce_one_status_line_and_no_apology(self):
        research = {"name": "同名人物", "ambiguous": True, "facts": []}
        result = script_gen._from_sources("同名人物", research, None, None)
        self.assertEqual(result["scenes"][0]["lines"], ["同名人物，人物身份待核实。"])
        self.assertEqual(result["desc"], result["scenes"][0]["lines"][0])

    def test_fallback_uses_real_facts_only(self):
        research = {"name": "瑞·达利欧", "lifespan": "1949年—至今", "facts": [
            {"claim": "此解读仅供参考。"}, {"claim": "1975年，他创办桥水。"}]}
        result = script_gen._from_sources("瑞·达利欧", research, None, None)
        self.assertEqual(result["scenes"][0]["lines"], ["瑞·达利欧，一九四九年至今。", "1975年，他创办桥水。"])
        self.assertFalse(script_gen.defensive_excerpt(result))

    def test_review_rejects_semantic_paraphrases(self):
        script = draft(["镜头短短一瞬，哪里说得尽人的一生。"])
        research = {"name": "瑞·达利欧", "wiki": {}, "facts": [], "lifespan": "1949年—至今"}
        client = Mock()
        create = client.with_options.return_value.chat.completions.create
        item = Mock()
        item.message.content = '{"ok":false,"issues":["结尾替栏目自辩，改为具体事件。"]}'
        create.return_value.choices = [item]
        self.assertTrue(script_gen._review_script(client, "model", script, research))
        self.assertIn(script_gen.COPY_INSTRUCTIONS, create.call_args.kwargs["messages"][0]["content"])

    def test_optional_wording_note_does_not_block_a_coherent_script(self):
        script = draft(["藤泽估计能卖三万辆。森以为他说的是一年，藤泽说的是一个月。"])
        research = {"name": "本田宗一郎", "wiki": {}, "facts": [], "lifespan": "1906年—1991年"}
        client = Mock()
        choice = Mock()
        choice.message.content = '{"ok":true,"issues":[],"notes":["估计也可以改为估摸。"]}'
        client.with_options.return_value.chat.completions.create.return_value.choices = [choice]
        self.assertEqual(script_gen._review_script(client, "model", script, research), [])
