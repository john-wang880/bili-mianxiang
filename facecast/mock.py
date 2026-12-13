"""--mock 模式用的示例文案：不调用 GPT，用来离线测试整条流水线。"""

_LINES = [
    "曾国藩，一八一一年至一八七二年。",
    "他是晚清官员。",
    "从面相上来看，这幅画像的眉眼比两颊更醒目。",
    "《麻衣相法》把一字眉和卧蚕眉并排画出，让人沿着眉毛的上边看它怎样转弯。",
    "画像里两道眉毛靠鼻梁的地方都很深，到外侧，黑线就细下来了。",
    "沿着两道眉头往中间看，还能看到一小块亮处。",
    "《神相全编》的《十二宫诀》把两眉之间、山根上方叫做命宫。",
    "在这张画像里，鼻梁的亮线正好指着那块地方。",
    "再从鼻梁往两旁看。《神相水镜集》用中岳指鼻，用东岳和西岳分指两颧。",
    "鼻子两侧，颧部的明暗把脸颊和胡须的边缘分开了。",
    "曾国藩是湖南湘乡人。",
    "晚清时，他在湖南组建了湘军。",
]
_DESC = "从眉毛和鼻梁看曾国藩画像中的明暗。"

MOCK_SCRIPT = {
    "topic": "曾国藩", "title": "眉头与鼻梁之间", "cover_text": "曾国藩",
    "scenes": [{"image_prompt": "", "lines": _LINES}], "desc": _DESC,
    "tags": ["曾国藩", "面相", "肖像", "晚清"],
}

# cinematic 风格测试用（多画面）
MOCK_SCRIPT_CINEMATIC = {
    **MOCK_SCRIPT,
    "cover_text": "曾国藩|的眼神",
    "scenes": [
        {"image_prompt": "Qing dynasty study room with brush, ink and an old book", "lines": _LINES[0:4]},
        {"image_prompt": "ancient Chinese physiognomy diagram on aged paper, no text", "lines": _LINES[4:7]},
        {"image_prompt": "Qing dynasty military camp at dawn, Hunan landscape", "lines": _LINES[7:9]},
        {"image_prompt": "candle-lit desk with a diary at night, ink-wash style", "lines": _LINES[9:]},
    ],
}
