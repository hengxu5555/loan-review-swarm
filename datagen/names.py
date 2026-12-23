"""Invented identities with deliberately invalid financial identifiers."""

from pathlib import Path
from random import Random

ALPHABET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
BANK = "示例银行"
BLACKLIST = tuple(
    line
    for line in Path(__file__).with_name("blacklist.txt").read_text().splitlines()
    if line and not line.startswith("#")
)


def company(rnd: Random, *, industry: str = "制造", exclude: tuple[str, ...] = ()) -> str:
    for _ in range(100):
        value = "模拟" + rnd.choice(("星汀", "云屿", "晴岬", "澄湾")) + rnd.choice(("禾序", "岚辰", "月笙", "映川"))
        value += f"{rnd.randrange(100000):05d}{industry}有限公司"
        if value not in exclude and not any(word in value for word in BLACKLIST):
            return value
    raise ValueError("could not generate an unambiguous fictional company")


def checksum(body: str) -> str:
    if len(body) != 17:
        raise ValueError("USCC body must contain 17 characters")
    return ALPHABET[(31 - sum(ALPHABET.index(ch) * weight for ch, weight in zip(body, WEIGHTS, strict=True)) % 31) % 31]


def invalid_uscc(rnd: Random) -> str:
    body = "91000000" + "".join(rnd.choice("0123456789") for _ in range(9))
    return body + ALPHABET[(ALPHABET.index(checksum(body)) + 1) % 31]


def account(rnd: Random) -> str:
    return "000000" + "".join(rnd.choice("0123456789") for _ in range(13))


def invoice(rnd: Random) -> str:
    return "00000" + "".join(rnd.choice("0123456789") for _ in range(15))


def person(rnd: Random) -> str:
    # A visibly fictional prefix prevents confusion with a real signatory.
    return "模拟" + rnd.choice("赵钱孙李") + rnd.choice("澄映禾") + rnd.choice("序汀岬")
