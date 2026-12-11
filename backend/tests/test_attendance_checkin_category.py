"""上班类别统计（标准进/晚进/早进说明）与意图同义词。"""

from app.agents.intent import IntentRecognizer, IntentType
from app.services.attendance_facade import AttendanceFacade


def test_intent_matches_biaozhun_wan_zao():
    hit = IntentRecognizer()._match_rule("团队部门中有多少标准进、多少晚进、多少早进")
    assert hit is not None
    assert hit.intent == IntentType.ATTENDANCE


def test_intent_does_not_match_bare_zaodao_meeting():
    """弱同义「早到」单独出现且无考勤语境时，不应误入出勤工具。"""
    hit = IntentRecognizer()._match_rule("明天早到会议室开会")
    assert hit is None or hit.intent != IntentType.ATTENDANCE


def test_wants_checkin_category_stats():
    assert AttendanceFacade._wants_checkin_category_stats(
        "团队部门中有多少标准进、多少晚进、多少早进"
    )
    assert AttendanceFacade._wants_checkin_category_stats("部门准时和晚进各几人")
    assert not AttendanceFacade._wants_checkin_category_stats("团队今日出勤")
    assert not AttendanceFacade._wants_checkin_category_stats("")
    # 弱词+计数但无团队/考勤语境 → 不触发
    assert not AttendanceFacade._wants_checkin_category_stats("今天有多少人准时完成任务")
    # 弱词+计数+语境 → 触发
    assert AttendanceFacade._wants_checkin_category_stats("团队今日有多少人准时打卡")


def test_format_checkin_category_payload_counts():
    facade = AttendanceFacade.__new__(AttendanceFacade)
    facade.role = "dept_manager"
    raw = {
        "scope": "TEAM",
        "data": {
            "work_day": "2026-09-09",
            "department": {"name": "销售部"},
            "items": [
                {
                    "owner_id": "a1",
                    "display_id": "abc12345deadbeef",
                    "phone_tail": "****3782",
                    "check_in": "2026-09-09T09:01:00+08:00",
                    "check_in_status": "on_time",
                    "is_late": False,
                },
                {
                    "owner_id": "a2",
                    "phone_tail": "2090",
                    "check_in": "2026-09-09T11:24:00+08:00",
                    "check_in_status": "late",
                    "is_late": True,
                },
                {
                    "owner_id": "a3",
                    "phone_tail": "5867",
                    "check_in": None,
                    "check_in_status": None,
                    "is_late": False,
                },
                {
                    "owner_id": "a4",
                    "phone_tail": "1111",
                    "check_in": "2026-09-09T10:00:00+08:00",
                    "check_in_status": "makeup",
                    "check_in_source": "makeup",
                    "is_late": False,
                },
                None,  # 脏数据不应炸
                "bad",
            ],
        },
    }
    out = facade._format_checkin_category_payload(raw)
    assert out["action"] == "checkin_category"
    assert out["skip_auto_docx"] is True
    assert out["data"]["standard_in_count"] == 1
    assert out["data"]["late_in_count"] == 1
    assert out["data"]["makeup_in_count"] == 1
    assert out["data"]["early_in_supported"] is False
    # Agent 输出不得携带花名册 items / 原始 owner_id
    assert "items" not in out["data"]
    assert "owner_id" not in out["data"]
    assert "标准进 1 人" in out["summary"]
    assert "晚进（迟到） 1 人" in out["summary"]
    assert "补卡上班 1 人" in out["summary"]
    assert "未单独记早进" in out["summary"]


def test_wants_self_scope_excludes_my_team():
    assert AttendanceFacade._wants_self_scope("我今日出勤")
    assert AttendanceFacade._wants_self_scope("查我本月考勤")
    assert not AttendanceFacade._wants_self_scope("我的团队今日出勤")
    assert not AttendanceFacade._wants_self_scope("查看我的部门迟到情况")
    assert AttendanceFacade._wants_self_scope("我的出勤")


def test_format_team_today_payload_strips_items_pii():
    facade = AttendanceFacade.__new__(AttendanceFacade)
    facade.role = "dept_manager"
    raw = {
        "action": "team_today",
        "scope": "TEAM",
        "data": {
            "work_day": "2026-09-09",
            "department": {"name": "销售部"},
            "items": [
                {
                    "owner_id": "secret-owner",
                    "phone_tail": "3782",
                    "check_in": "2026-09-09T09:01:00+08:00",
                    "status": "pending",
                    "is_late": False,
                },
                {
                    "owner_id": "late-owner",
                    "phone_tail": "2090",
                    "check_in": "2026-09-09T11:00:00+08:00",
                    "status": "pending",
                    "is_late": True,
                    "check_in_status": "late",
                },
                {
                    "owner_id": "absent-owner",
                    "phone_tail": "5867",
                    "check_in": None,
                    "status": "absent",
                    "is_late": False,
                },
            ],
        },
    }
    out = facade._format_team_today_payload(raw)
    assert out["skip_auto_docx"] is True
    assert "items" not in out["data"]
    assert "owner_id" not in str(out["data"])
    assert out["data"]["punched_count"] == 2
    assert out["data"]["late_count"] == 1
    assert out["data"]["not_punched_count"] == 1
    assert "****3782" in out["summary"]


def test_person_label_prefers_tail_not_owner_id():
    facade = AttendanceFacade.__new__(AttendanceFacade)
    facade.role = "employee"  # 不可见 raw owner_id
    assert facade._person_label({"owner_id": "secret-owner-id-phone", "phone_tail": ""}) == "未知成员"
    assert facade._person_label({"display_id": "deadbeefcafebabe", "phone_tail": ""}).startswith("成员")
    assert facade._person_label({"phone_tail": "3782"}) == "****3782"


def test_safe_query_error_summary_no_internal_leak():
    class Boom(Exception):
        pass

    msg = AttendanceFacade._safe_query_error_summary(Boom("SELECT * FROM attendance_daily WHERE secret=1"))
    assert "SELECT" not in msg
    assert "attendance_daily" not in msg


def test_format_checkin_category_preserves_team_today_error():
    facade = AttendanceFacade.__new__(AttendanceFacade)
    err = {
        "action": "team_today",
        "scope": "TEAM",
        "data": {"status": "error", "code": "invalid_date"},
        "summary": "日期参数无效，须为 YYYY-MM-DD",
        "insights": [],
        "links": [],
    }
    out = facade._format_checkin_category_payload(err)
    assert out["data"]["status"] == "error"
    assert "日期参数无效" in out["summary"]
    assert out.get("skip_auto_docx") is True
    assert "标准进" not in (out.get("summary") or "")


def test_format_checkin_category_invalid_payload():
    facade = AttendanceFacade.__new__(AttendanceFacade)
    out = facade._format_checkin_category_payload(None)  # type: ignore[arg-type]
    assert out["action"] == "checkin_category"
    assert out["data"]["status"] == "error"
