"""Classify only from document text and filename, never answer manifests."""

from loanreview.schemas.common import DocType

TITLES = {
    DocType.CREDIT_APPROVAL: "授信批复",
    DocType.LOAN_CONTRACT: "借款合同",
    DocType.GUARANTEE_CONTRACT: "保证合同",
    DocType.MORTGAGE_CONTRACT: "抵押合同",
    DocType.DRAWDOWN_APPLICATION: "提款申请书",
    DocType.ENTRUSTED_PAYMENT_APPLICATION: "受托支付申请书",
    DocType.TRADE_CONTRACT: "交易合同",
    DocType.INVOICE: "发票",
    DocType.PAYEE_ACCOUNT: "收款人账户信息",
    DocType.PAYEE_LICENSE: "收款方营业执照",
    DocType.BOARD_RESOLUTION: "股东会决议",
}


def classify(file_name: str, text: str) -> tuple[DocType, float]:
    # Document title has priority over references to other documents in body text.
    header = text.splitlines()[:4]
    for line in header:
        matches = [kind for kind, title in TITLES.items() if title in line]
        if len(matches) == 1:
            return matches[0], 0.99
    matches = [kind for kind, title in TITLES.items() if title in file_name or kind.value in file_name]
    if len(matches) == 1:
        return matches[0], 0.9
    return DocType.OTHER, 0.0
