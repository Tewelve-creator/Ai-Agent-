"""考勤编排：用户原话优先于 LLM question。"""

from app.agents.assistant_agent import resolve_attendance_question


def test_resolve_attendance_question_prefers_user_message():
    assert (
        resolve_attendance_question("我的团队今日出勤", "今日出勤")
        == "我的团队今日出勤"
    )
    assert resolve_attendance_question("  标准进多少人  ", "today") == "标准进多少人"


def test_resolve_attendance_question_falls_back_to_llm():
    assert resolve_attendance_question("", "团队迟到几人") == "团队迟到几人"
    assert resolve_attendance_question("   ", None) == ""
