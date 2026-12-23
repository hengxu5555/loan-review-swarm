"""RT-R2: all credential-shaped examples here are invented, never loaded from configuration."""

import pytest

from loanreview.security.redaction import redact


@pytest.mark.parametrize(
    "body",
    [
        "synthetic_head.middle-section.final_tail",
        "short.part_two.final-tail",
        "a.b_c-d.synthetic_tail",
        "synthetic_head__---.part_a-b_c.part_d-e_f",
    ],
)
@pytest.mark.parametrize("prefix", ["sk-", "SK-"])
def test_dotted_token_is_fully_redacted_in_nested_text(body, prefix):
    token = prefix + body
    value = {"detail": [f'拒绝 "{token}"; 完成。', (f"({token}).",)], token: "safe"}

    assert redact(value) == {"detail": ['拒绝 "***"; 完成。', ("(***).",)], "***": "safe"}
    assert value["detail"][0] == f'拒绝 "{token}"; 完成。'


def test_dotted_token_respects_custom_replacement_and_safe_text():
    token = "sk-" + "synthetic_header.middle_piece.final-piece"
    assert redact(f"rejected {token}. retry", replacement="[hidden]") == "rejected [hidden]. retry"
    safe = {"detail": "version 0.1.22, C-USE-001, ordinary_words-with-hyphens", "count": 12}
    assert redact(safe) == safe
