"""Evaluation harness for the weekly report summary.

  python3 evaluation/evaluate.py selftest        checks must pass good text and catch bad text (no AWS)
  python3 evaluation/evaluate.py scenarios [N]   ask the model N times for each made-up data set, run the checks
  python3 evaluation/evaluate.py live            run the deployed report function as a dry run (no email) and check it

Exit code is 0 only if everything passed.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from checks import check_summary, failed  # noqa: E402

REAL = {
    "total": 55, "links": 1,
    "top_codes": [["D3vdLAk", 55]],
    "top_referrers": [["direct", 50], ["news.example.org", 5]],
}

# Known-good and known-bad summaries. For each, the exact set of checks that must fail.
SELFTEST = [
    ("good", "Over the last 7 days the shortener recorded 55 clicks, all on link D3vdLAk (55 clicks). "
             "50 came directly and 5 from news.example.org.", set()),
    ("wrong total", "The shortener recorded 560 clicks, led by D3vdLAk.",
     {"total_stated", "top_link_count_stated", "no_invented_numbers"}),
    ("wrong top link", "The shortener recorded 55 clicks, led by link Zz9Yy8X with 55 clicks.",
     {"top_link_named"}),
    ("invented number and trend", "D3vdLAk got 55 clicks, up 20% from last week.",
     {"no_invented_numbers", "no_invented_trends"}),
    ("too long", "There were 55 clicks. D3vdLAk had 55 clicks. 50 were direct. 5 came from news.example.org.",
     {"length_ok"}),
    ("advice", "D3vdLAk had 55 clicks in 7 days, so you should consider sharing it more.",
     {"no_invented_trends"}),
]

# Made-up data sets for the model run. No ties for first place, so the top link is clear.
SCENARIOS = {
    "one link, two referrers": REAL,
    "three links, clear leader": {
        "total": 140, "links": 3,
        "top_codes": [["aB3xY9z", 90], ["Qw7ErT2", 30], ["Lm5nOp8", 20]],
        "top_referrers": [["direct", 100], ["search.example.com", 40]],
    },
    "a single click": {
        "total": 1, "links": 1,
        "top_codes": [["Kp4Zt6N", 1]],
        "top_referrers": [["direct", 1]],
    },
    "large numbers": {
        "total": 12450, "links": 4,
        "top_codes": [["Hy8Rv2M", 9800], ["Jd5Wc1S", 1500], ["Ng3Bf7T", 900], ["Xe6Uq4A", 250]],
        "top_referrers": [["direct", 9000], ["social.example.net", 3000], ["news.example.org", 450]],
    },
    "all direct": {
        "total": 40, "links": 2,
        "top_codes": [["Vc9Ln2D", 25], ["Rt1Mb8E", 15]],
        "top_referrers": [["direct", 40]],
    },
}


def show(results):
    for name, passed, detail in results:
        print(f"    {'PASS' if passed else 'FAIL'}  {name}: {detail}")


def selftest():
    ok = True
    for label, text, must_fail in SELFTEST:
        got = set(failed(check_summary(text, REAL, 7)))
        good = got == must_fail
        ok &= good
        print(f"{'OK  ' if good else 'WRONG'} {label}: failed checks = {sorted(got)}; expected {sorted(must_fail)}")
    print("selftest:", "PASS" if ok else "FAIL")
    return ok


def scenarios(runs):
    os.environ.setdefault("AWS_DEFAULT_REGION", "ca-central-1")
    os.environ.setdefault("CLICKS_BUCKET", "unused")
    os.environ.setdefault("REPORT_TOPIC_ARN", "unused")
    os.environ.setdefault("MODEL_ID", "ca.amazon.nova-lite-v1:0")
    sys.path.insert(0, os.path.join(HERE, "..", "lambda", "weekly-report"))
    import lambda_function as report  # the same prompt and model call the real report uses

    records, total_runs, passed_runs = [], 0, 0
    tokens_in = tokens_out = 0
    for name, facts in SCENARIOS.items():
        stats = {**facts, "top_codes": [tuple(x) for x in facts["top_codes"]],
                 "top_referrers": [tuple(x) for x in facts["top_referrers"]]}
        print(f"\n{name} ({runs} runs)")
        for i in range(runs):
            text, usage = report.ask_model(stats, 7)
            total_runs += 1
            if not text:
                print(f"  run {i+1}: no summary returned")
                records.append({"scenario": name, "summary": None, "failed": ["no_summary"]})
                continue
            res = check_summary(text, facts, 7)
            bad = failed(res)
            passed_runs += not bad
            tokens_in += usage.get("inputTokens", 0)
            tokens_out += usage.get("outputTokens", 0)
            print(f"  run {i+1}: {'PASS' if not bad else 'FAIL ' + str(bad)}  | {text}")
            records.append({"scenario": name, "summary": text, "failed": bad})
    print(f"\n{passed_runs} of {total_runs} summaries passed every check")
    print(f"tokens used: {tokens_in} input, {tokens_out} output")
    with open("results-scenarios.json", "w") as f:
        json.dump({"runs": total_runs, "passed": passed_runs, "tokens_in": tokens_in,
                   "tokens_out": tokens_out, "records": records}, f, indent=2)
    return passed_runs == total_runs


def live():
    import boto3
    client = boto3.client("lambda", region_name="ca-central-1")
    resp = client.invoke(FunctionName="shortener-weekly-report",
                         Payload=json.dumps({"days": 7, "dry_run": True}).encode())
    out = json.loads(resp["Payload"].read())
    if "errorMessage" in out:
        print("function error:", out["errorMessage"])
        return False
    print("facts:", json.dumps(out["facts"]))
    if not out.get("summary"):
        print("no AI summary returned (the email would carry plain totals)")
        return False
    print("summary:", out["summary"])
    res = check_summary(out["summary"], out["facts"], out["days"])
    show(res)
    return not failed(res)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if mode == "selftest":
        ok = selftest()
    elif mode == "scenarios":
        ok = scenarios(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
    elif mode == "live":
        ok = live()
    else:
        sys.exit(__doc__)
    sys.exit(0 if ok else 1)
