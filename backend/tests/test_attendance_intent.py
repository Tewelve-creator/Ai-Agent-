"""出勤洞察：意图规则与 force_tool 参数。"""

from app.agents.intent import IntentRecognizer, IntentType, intent_from_force_tool


def test_attendance_rule_matches_punch_query():
    hit = IntentRecognizer()._match_rule("查一下今天的打卡")
    assert hit is not None
    assert hit.intent == IntentType.ATTENDANCE
    assert "打卡" in (hit.params.get("question") or "")


def test_attendance_insight_keyword():
    hit = IntentRecognizer()._match_rule("请给出勤洞察")
    assert hit is not None
    assert hit.intent == IntentType.ATTENDANCE


def test_attendance_policy_stays_on_rag():
    hit = IntentRecognizer()._match_rule("查一下考勤制度")
    assert hit is not None
    assert hit.intent == IntentType.RAG


def test_force_tool_attendance_sets_question():
    result = intent_from_force_tool("attendance_tool", "团队今日出勤")
    assert result is not None
    assert result.intent == IntentType.ATTENDANCE
    assert result.params.get("question") == "团队今日出勤"
    assert "action" not in result.params
