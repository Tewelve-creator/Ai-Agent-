"""图生图意图规则：口语「改为」等应命中 image_gen_tool。"""

from app.agents.intent import IntentRecognizer, IntentType


def test_image_edit_改为_matches_rule():
    text = "帮我把这张图改为孔子，并且附带看一个论语的话"
    hit = IntentRecognizer()._match_rule(text)
    assert hit is not None
    assert hit.intent == IntentType.IMAGE_GEN
    assert hit.source == "rule"
    assert (hit.params.get("prompt") or text) == text


def test_image_edit_改成风格_still_matches():
    text = "把这张照片改成水彩风格"
    hit = IntentRecognizer()._match_rule(text)
    assert hit is not None
    assert hit.intent == IntentType.IMAGE_GEN


def test_plain_chat_not_image_gen():
    text = "帮我写一份周报"
    hit = IntentRecognizer()._match_rule(text)
    assert hit is None or hit.intent != IntentType.IMAGE_GEN
