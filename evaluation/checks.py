"""Plain-code checks on a weekly-report summary.

No model is used here. Each check compares the summary text with the facts
that code counted, so the checks stay trustworthy even if the model is not.
"""
import re

# A whole number not stuck to letters, so the "3" inside a short code such as
# "D3vdLAk" is not mistaken for a number. Thousands commas are allowed.
NUMBER = re.compile(r"(?<![A-Za-z0-9])\d+(?:,\d{3})*(?![A-Za-z0-9])")
SENTENCE_END = re.compile(r"[.!?](?:\s+|$)")
TREND_WORDS = re.compile(
    r"(\b(?:increas|decreas|grow|declin|trend|compar|recommend|should|consider|"
    r"suggest|surg|spik)\w*|last week|previous week|up from|down from|%)",
    re.IGNORECASE,
)
MAX_SENTENCES = 3


def numbers_in(text):
    return [int(n.replace(",", "")) for n in NUMBER.findall(text)]


def allowed_numbers(facts, days):
    ok = {facts["total"], facts["links"], days}
    ok.update(count for _, count in facts["top_codes"])
    ok.update(count for _, count in facts["top_referrers"])
    return ok


def check_summary(summary, facts, days):
    """Return a list of (check name, passed, detail)."""
    nums = numbers_in(summary)
    top_code, top_count = facts["top_codes"][0]
    invented = sorted(set(nums) - allowed_numbers(facts, days))
    sentences = [s for s in SENTENCE_END.split(summary.strip()) if s.strip()]
    trend = TREND_WORDS.findall(summary)
    return [
        ("total_stated", facts["total"] in nums, f"total is {facts['total']}"),
        ("top_link_named", top_code in summary, f"top link is {top_code}"),
        ("top_link_count_stated", top_count in nums, f"top count is {top_count}"),
        ("no_invented_numbers", not invented, f"not in the facts: {invented}" if invented else "all numbers come from the facts"),
        ("length_ok", len(sentences) <= MAX_SENTENCES, f"{len(sentences)} sentences, limit {MAX_SENTENCES}"),
        ("no_invented_trends", not trend, f"found: {trend}" if trend else "no trend or advice wording"),
    ]


def failed(results):
    return [name for name, passed, _ in results if not passed]
