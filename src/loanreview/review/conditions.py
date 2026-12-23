"""Preserve server-verified condition meaning across agent submissions."""

from loanreview.schemas import ApprovalCondition, CaseFacts


def validate_condition_update(facts: CaseFacts, conditions: list[ApprovalCondition]) -> None:
    if len(conditions) > 30 or len({c.cond_id for c in conditions}) != len(conditions):
        raise ValueError("条件不得超过30条且编号不得重复")
    original = {c.cond_id: c for c in facts.approval_conditions}
    submitted = {c.cond_id: c for c in conditions}
    if original.keys() - submitted.keys():
        raise ValueError("必须保留全部已验证条件及编号")
    candidates = [str(f.value) for f in facts.approval.conditions_text if f.present] if facts.approval else []
    if any(not any(text == c.text for c in conditions) for text in candidates):
        raise ValueError("必须保留全部原文条件，不能遗漏或改写")
    for condition in conditions:
        known = original.get(condition.cond_id)
        if known is not None:
            if (
                condition.model_dump(exclude={"parse_confidence"}) != known.model_dump(exclude={"parse_confidence"})
                or condition.parse_confidence > known.parse_confidence
            ):
                raise ValueError("不得改写已验证条件的语义、证据或提高解析置信度")
        elif (
            condition.category != "pre_disbursement"
            or condition.bound_check_id is not None
            or condition.required_doc_types
            or condition.parse_confidence > 0.5
            or condition.text in {c.text for c in original.values()}
        ):
            raise ValueError("新增未验证条件必须保留人工核验，不能声明材料要求或规则绑定")
