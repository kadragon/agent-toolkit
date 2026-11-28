#!/usr/bin/env python3
"""Exercise the Sonnet pilot through its command line with a fake Antigravity CLI."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("agy-test-gaps.py").resolve()
MODEL = "claude-sonnet-5-5-medium"
CANDIDATE = {
    "code": "config.py:2-3",
    "coverage": "test_config.py:4 only supplies an omitted key",
    "setup": "Call retries({'retries': None})",
    "expected": "Return 1",
}
STUB = """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["AGY_STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
if args[args.index("-p") + 1] == "/usage":
    print(os.environ["AGY_STUB_QUOTA"])
else:
    print(os.environ["AGY_STUB_REVIEW"])
    sys.exit(int(os.environ["AGY_STUB_REVIEW_EXIT"]))
"""


def quota(gemini=1, weekly=1, five_hour=1):
    def bucket(name, window, fraction):
        return {"id": name, "window": window, "remaining_fraction": fraction}

    return {
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {"groups": [
                {"buckets": [bucket("gemini-weekly", "weekly", gemini), bucket("gemini-5h", "5h", gemini)]},
                {"buckets": [bucket("3p-weekly", "weekly", weekly), bucket("3p-5h", "5h", five_hour)]},
            ]},
        },
    }


@unittest.skipIf(os.name == "nt", "The agy stub uses a POSIX shebang")
class SonnetAdvisoryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="agy fixture ")))
        self.git("init", "-q", "-b", "main")
        config = self.root / "config.py"
        config.write_text('def retries(options):\n    return options.get("retries", 1)\n', encoding="utf-8")
        test = self.root / "test_config.py"
        test.write_text("from config import retries\n\ndef test_default():\n    assert retries({}) == 1\n",
                        encoding="utf-8")
        self.git("add", "config.py", "test_config.py")
        self.commit("-qm", "Baseline")
        self.base = self.git("rev-parse", "HEAD")
        config.write_text('def retries(options):\n    value = options.get("retries")\n'
                          '    return 1 if value is None else value\n', encoding="utf-8")
        self.commit("-qam", "Apply the default for explicit null")
        self.head = self.git("rev-parse", "HEAD")
        self.new_cycle()
        stub = self.root / "agy"
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o755)
        self.log = self.root / "agy.log"
        self.env = {
            **os.environ,
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "AGY_TEST_GAPS": "1",
            "AGY_STUB_LOG": str(self.log),
            "AGY_STUB_QUOTA": json.dumps(quota()),
            "AGY_STUB_REVIEW": self.response([CANDIDATE]),
            "AGY_STUB_REVIEW_EXIT": "0",
        }

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, encoding="utf-8").strip()

    def commit(self, *args):
        self.git("-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                 "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--no-verify", *args)

    def new_cycle(self):
        folder = Path(tempfile.mkdtemp(dir=self.root / ".git"))
        self.contract = folder / "contract.md"
        self.contract.write_text("Fixture contract.", encoding="utf-8")

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    @staticmethod
    def response(candidates):
        return json.dumps({"status": "SUCCESS", "response": json.dumps(candidates)})

    def invoke(self, action, *args, input=None, **env):
        result = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), action, "--contract", str(self.contract), *args],
            cwd=self.root, env={**self.env, **env}, input=input, capture_output=True,
            encoding="utf-8", check=True, timeout=15,
        )
        return json.loads(result.stdout)

    def launch(self, **env):
        return self.invoke("launch", "--base", self.base, "--head", self.head, "--agy-allowed", **env)

    def test_opt_in_and_sharing_are_checked_before_the_probe(self):
        self.assertEqual(self.launch(AGY_TEST_GAPS="0")["status"], "disabled")
        self.assertEqual(self.invoke("launch", "--base", self.base, "--head", self.head)["status"],
                         "policy-excluded")
        self.assertEqual(self.calls(), [])

    def test_gemini_capacity_does_not_gate_sonnet(self):
        for gemini in (1, 0):
            with self.subTest(gemini=gemini):
                self.new_cycle()
                self.assertEqual(self.launch(AGY_STUB_QUOTA=json.dumps(quota(gemini=gemini)))["status"], "ok")
                usage, review = self.calls()[-2:]
                self.assertEqual(usage[1], "/usage")
                self.assertEqual(review[review.index("--model") + 1], MODEL)
                self.assertNotIn("--model", usage)
                self.assertNotIn("--dangerously-skip-permissions", review)
                self.assertFalse(json.loads(review[review.index("--settings") + 1])["useG1Credits"])

    def test_missing_or_exhausted_sonnet_capacity_skips(self):
        for payload, status in (
            (json.dumps(quota(weekly=0)), "quota-exhausted"),
            (json.dumps(quota(five_hour=0)), "quota-exhausted"),
            (json.dumps(quota(weekly=None)), "quota-unavailable"),
            (json.dumps(quota(five_hour=True)), "quota-unavailable"),
            ("unrecognized response", "quota-unavailable"),
        ):
            with self.subTest(status=status, payload=payload):
                self.new_cycle()
                calls = len(self.calls())
                self.assertEqual(self.launch(AGY_STUB_QUOTA=payload)["status"], status)
                self.assertEqual(self.launch()["status"], "already-attempted")
                self.assertEqual(len(self.calls()), calls + 1)
                self.assertEqual(self.invoke("collect"), {"status": status})

    def test_lost_quota_empty_and_malformed_review_are_advisory(self):
        for response, exit_code, status in (
            (self.response([CANDIDATE]), "1", "review-failed"),
            (json.dumps({"status": "SUCCESS", "response": json.dumps([CANDIDATE]),
                         "denied_actions": [{"action": "command"}]}), "0", "review-failed"),
            (self.response([]), "0", "ok"),
            (self.response([{"setup": "no evidence"}]), "0", "review-failed"),
            (self.response([CANDIDATE] * 4), "0", "review-failed"),
        ):
            with self.subTest(exit_code=exit_code, status=status, response=response):
                self.new_cycle()
                result = self.launch(AGY_STUB_REVIEW=response, AGY_STUB_REVIEW_EXIT=exit_code)
                self.assertEqual(result["status"], status)
                collected = self.invoke("collect")
                self.assertEqual(collected["status"], status)
                self.assertEqual(collected.get("candidates", []), [])
                self.assertTrue(json.loads(Path(result["path"]).read_text(encoding="utf-8"))["eligible"])

    def test_result_pins_both_revisions_and_deduplicates(self):
        self.assertEqual(self.launch(AGY_STUB_REVIEW=self.response([CANDIDATE, CANDIDATE]))["status"], "ok")
        prompt = self.calls()[-1][1]
        self.assertIn(f"reviewed base is {self.base}", prompt)
        self.assertIn(f"reviewed head is {self.head}", prompt)
        self.assertIn(f"show --no-ext-diff --no-textconv {self.head}:<path>", prompt)
        self.assertIn("including unchanged tests", prompt)
        result = self.invoke("collect")
        self.assertEqual((result["base"], result["head"], result["model"]), (self.base, self.head, MODEL))
        self.assertEqual(result["candidates"], [CANDIDATE])
        self.commit("--allow-empty", "-qm", "Move the reviewed head")
        self.assertEqual(self.invoke("collect"), {"status": "stale", "head": self.head})
        self.head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.launch()["status"], "already-attempted")
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.invoke("record", input='[]')["status"], "stale")
        report = self.invoke("report")
        self.assertEqual(report["reviews"][0]["status"], "stale")
        self.assertEqual(report["new_actionable_gaps"], 0)

    def test_review_accepts_plain_and_case_insensitive_json_fences(self):
        for language in ("", "json", "JSON"):
            self.new_cycle()
            response = f"```{language}\r\n{json.dumps([CANDIDATE])}\r\n```"
            envelope = json.dumps({"status": "SUCCESS", "response": response})
            self.assertEqual(self.launch(AGY_STUB_REVIEW=envelope)["status"], "ok")
            self.assertEqual(self.invoke("collect")["candidates"], [CANDIDATE])

    def test_overdue_pending_run_stays_in_the_sample_as_interrupted(self):
        path = Path(self.launch()["path"])
        record = json.loads(path.read_text(encoding="utf-8"))
        record.pop("candidates")
        record["status"] = "pending"
        record["deadline"] = 0
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.invoke("collect"), {"status": "interrupted"})
        report = self.invoke("report")
        self.assertEqual(report["eligible_reviews"], 1)
        self.assertEqual(report["reviews"][0]["status"], "interrupted")

    def test_pilot_reports_only_the_first_five_eligible_cycles(self):
        self.launch(AGY_STUB_QUOTA=json.dumps(quota(weekly=0)))
        adopted = {"outcome": "adopted", "test": "test_config.py:test_explicit_null",
                   "fails_without_fix": "baseline, targeted assertion exits 1",
                   "passes_with_fix": "head, targeted assertion exits 0"}
        duplicate = {"outcome": "duplicate", "reason": "Matches panel finding config-null"}
        actionable = {"outcome": "actionable", "reason": "Verified uncovered null input"}
        for index, outcome in enumerate((adopted, duplicate, None, actionable, duplicate, adopted)):
            self.new_cycle()
            self.launch(AGY_STUB_REVIEW_EXIT="1" if outcome is None else "0")
            if outcome is not None:
                if index == 0:
                    self.assertEqual(self.invoke("record", input=json.dumps([{"outcome": "adopted"}]))["status"],
                                     "unavailable")
                for _ in range(2):
                    self.assertEqual(self.invoke("record", input=json.dumps([outcome]))["status"], "recorded")
        result = self.invoke("report")
        self.assertEqual(result["eligible_reviews"], 5)
        self.assertEqual(result["new_actionable_gaps"], 2)
        self.assertEqual(result["adopted_regression_tests"], 1)
        self.assertEqual([review["status"] for review in result["reviews"]],
                         ["ok", "ok", "review-failed", "ok", "ok"])


if __name__ == "__main__":
    unittest.main()
