"""TL-R3.3: conflicting lowercase amounts cannot override uppercase source amounts."""

from decimal import Decimal

from loanreview.docs.lines import Line
from loanreview.fields.grounding import check
from loanreview.fields.spec import FieldSpec
from loanreview.schemas import BBox


def test_uppercase_amount_has_priority_and_conflict_requires_note():
    spec = FieldSpec(key="amount", label="金额", type="amount", required=True, hints=[])
    line = Line(
        ref="D01:L1.2",
        doc_id="document",
        page=1,
        number=2,
        text="大写：伍佰万元整；小写：500,000.00元",
        bbox=BBox(x0=0, y0=0, x1=200, y1=20),
    )
    assert not check(spec, "500000", [line], "按小写填写").accepted
    assert check(spec, "5000000", [line]).code == "E_CONFLICT"
    result = check(spec, "5000000", [line], "大小写不一致，按大写金额提交并提请核对原件")
    assert result.accepted and result.value == Decimal("5000000.00")


def test_distinct_uppercase_amounts_require_narrower_citation():
    spec = FieldSpec(key="amount", label="金额", type="amount", required=True, hints=[])
    line = Line(
        ref="D01:L1.2",
        doc_id="document",
        page=1,
        number=2,
        text="原大写伍佰万元整，修订大写陆佰万元整",
        bbox=BBox(x0=0, y0=0, x1=200, y1=20),
    )
    assert check(spec, "5000000", [line], "仍不能不加区分地使用两种金额").code == "E_CONFLICT"
