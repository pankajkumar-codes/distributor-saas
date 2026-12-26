"""The words people agree to are the same on the screen and in what the server stores (#833)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = (ROOT / "app/src/app/modules/identity/service/consent.py").read_text(encoding="utf-8")
SCREEN = (ROOT / "web/src/consent.ts").read_text(encoding="utf-8")
LEGAL = (ROOT / "web/src/screens/legal/legalContent.ts").read_text(encoding="utf-8")
BOXES = (ROOT / "web/src/screens/signup/ConsentBoxes.tsx").read_text(encoding="utf-8")


def _one(pattern: str, source: str) -> str:
    found = re.findall(pattern, source, re.M)
    assert len(found) == 1, f"{pattern}: {found}"
    return found[0]


def test_the_tips_words_match():
    for name in ("TIPS_SIGNUP", "TIPS_SETTINGS"):
        assert _one(rf'^{name} = "(.+)"$', SERVER) == _one(rf'^export const {name} = "(.+)";$', SCREEN)


def test_the_question_on_home_matches():
    shown = " ".join(_one(rf'^export const {name} = "(.+)";$', SCREEN) for name in ("TIPS_ASK", "TIPS_ASK_NOTE"))
    assert shown == _one(r'^TIPS_ASK = "(.+)"$', SERVER)


def test_the_terms_words_match():
    shown = _one(r"<span>\s*(I agree to .+)\s*</span>", BOXES)
    assert re.sub(r"<[^>]+>", "", shown).strip() == _one(r'^TERMS_WORDING = "(.+)"$', SERVER)


def test_the_newest_terms_version_is_the_one_on_the_pages():
    versions = re.findall(r'"([^"]+)"', _one(r"^TERMS_VERSIONS = \((.+)\)$", SERVER))
    assert versions == sorted(set(versions))
    assert versions[-1] == _one(r'^  version: "(.+)",$', LEGAL)
    day, month, year = _one(r'^  updated: "(.+)",$', LEGAL).split()
    months = "January February March April May June July August September October November December".split()
    assert versions[-1] == f"{year}-{months.index(month) + 1:02d}-{int(day):02d}"


def test_the_demo_accepts_the_same_version():
    seed = (ROOT / "demo/seed.py").read_text(encoding="utf-8")
    assert _one(r'^TERMS_VERSION = "([^"]+)"', seed) in _one(r"^TERMS_VERSIONS = \((.+)\)$", SERVER)
