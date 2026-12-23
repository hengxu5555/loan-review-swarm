"""Only trusted SDK lifecycle metadata is copied into the persistent UI stream."""

from typing import Any

TITLES = {
    "team_created": "蜂群团队已创建",
    "team_completed": "蜂群团队完成",
    "member_spawned": "审核成员加入",
    "member_status_changed": "审核成员状态更新",
    "task_created": "审核任务已创建",
    "task_started": "审核任务开始",
    "task_completed": "审核任务完成",
    "task_submitted_for_review": "审核任务送交复核",
    "task_review_vote": "交叉复核反馈",
    "task_verified": "审核任务复核通过",
    "task_revision_requested": "审核任务需要返工",
    "anomaly_detected": "蜂群运行异常",
}
STATUS = {"task_created": "pending", "task_started": "running", "task_completed": "completed",
          "task_submitted_for_review": "reviewing", "task_verified": "completed",
          "task_revision_requested": "revision"}
FIELDS = {"task_id", "status", "member_name", "reviewer", "decision", "review_round", "pass_count",
          "fail_count", "reviewer_count", "role", "old_status", "new_status"}


def to_ui_event(event_type: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """No raw model/thinking/tool/error text: those may contain credentials or untrusted markup."""
    if event_type not in TITLES:
        return None
    detail = {key: value for key, value in payload.items()
              if key in FIELDS and isinstance(value, (str, int, bool))}
    detail = {key: value[:160] if isinstance(value, str) else value for key, value in detail.items()}
    detail["sdk_event"] = event_type
    if event_type in STATUS:
        detail["status"] = STATUS[event_type]
    return {"title": TITLES[event_type], "kind": "task" if event_type.startswith("task_") else "swarm",
            "member": str(payload.get("member_name", "chief_reviewer"))[:80], "detail": detail}
