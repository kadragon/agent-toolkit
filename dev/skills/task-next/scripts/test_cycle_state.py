#!/usr/bin/env python3
"""Exercise recovery using real staged, committed, and isolated Git state."""
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("cycle_state.py")


def contract(label="example"):
    """A minimal contract save accepts: every criterion names the check that proves it."""
    return (f"**Tag:** [FIX]\n**Scope:** code.txt\n**Acceptance criteria:**\n"
            f"- [ ] {label} holds → `pytest -k {label}`\n**Out of scope:** none\n")


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q", "-b", "main")
        (self.repo / "code.txt").write_text("base\n")
        self.git("add", ".")
        self.commit()
        self.git("checkout", "-qb", "fix/example")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def commit(self):
        self.git("-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                 "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "--no-verify", "-qm", "fixture")

    def state(self, *args, text=None, cwd=None, ok=True):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo,
                                input=text, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def authority(self, limit="none", source="user-invoked: $dev:task-next", actions=None):
        actions = actions if actions is not None else "commit, feature-push, pr-write, base-merge, base-push, integrate"
        return (f"**Approval source:** {source}\n**Allowed Git actions:** {actions}\n"
                f"**Git limits:** {limit}\n")

    def test_authorization_boundaries(self):
        allowed = {
            "none": {"commit", "feature-push", "pr-write", "base-merge", "base-push", "integrate"},
            "no-push": {"commit", "integrate"},
            "pr-only": {"commit", "feature-push", "pr-write", "integrate"},
            "implementation-only": set(), "unknown": set(),
        }
        for limit, actions in allowed.items():
            self.state("save", "--replace", text=contract() + self.authority(limit))
            for action in allowed["none"]:
                with self.subTest(limit=limit, action=action):
                    self.state("authorize", "--action", action, ok=action in actions)

    def test_queue_limits_field_leaves_git_authority_unchanged(self):
        for queue in ("none", "no-queue-write"):
            for limit, ok in (("none", True), ("pr-only", False)):
                with self.subTest(queue=queue, limit=limit):
                    self.state("save", "--replace",
                               text=contract() + self.authority(limit) + f"**Queue limits:** {queue}\n")
                    self.state("authorize", "--action", "commit")
                    self.state("authorize", "--action", "base-merge", ok=ok)

    def test_missing_router_or_flag_source_denies(self):
        for auth in ("", self.authority(source="--from task-next --auto"),
                     self.authority(source="router: task-next"),
                     self.authority(source="unknown"), self.authority(actions="commit")):
            self.state("save", "--replace", text=contract() + auth)
            self.state("authorize", "--action", "base-merge", ok=False)
        self.state("save", "--replace", text=contract() + self.authority())
        self.state("authorize", "--action", "base-merge")

    def test_duplicate_and_fenced_authority_denies(self):
        for auth in (self.authority() + self.authority("pr-only"),
                     "```markdown\n" + self.authority() + "```\n",
                     "<!--\n" + self.authority() + "-->\n"):
            self.state("save", "--replace", text=contract() + auth)
            self.state("authorize", "--action", "commit", ok=False)

    def test_unknown_allowed_action_denies(self):
        # A name outside the known actions means the list was not written to this contract's terms.
        self.state("save", text=contract() + self.authority(actions="commit, rewrite-history"))
        self.state("authorize", "--action", "commit", ok=False)
        self.state("save", "--replace", text=contract() + self.authority(actions="commit"))
        self.state("authorize", "--action", "commit")

    def test_feature_effects_never_authorize_base(self):
        self.state("save", text=contract() + self.authority())
        source = Path(self.state("inspect")["contract_path"])
        self.git("checkout", "main")
        dest = Path(self.state("inspect")["contract_path"])
        dest.parent.mkdir(parents=True)
        dest.write_text(source.read_text())
        for action in ("feature-push", "integrate"):
            self.state("authorize", "--action", action, ok=False)

    def test_named_branch_does_not_lift_the_base_head_guard(self):
        # `--branch` only picks which archive to read; it must not let a feature effect run on base.
        self.state("save", text=contract() + self.authority())
        self.git("checkout", "-q", "main")
        for action in ("feature-push", "integrate"):
            self.state("authorize", "--action", action, "--branch", "fix/example", ok=False)
        self.git("checkout", "-q", "fix/example")
        self.state("authorize", "--action", "integrate", "--branch", "fix/example")

    def lite_block(self, *, base=None, floor_head=None, reviewed_head=None):
        skill = Path(__file__).parents[2] / "task-review-cycle/SKILL.md"
        lite = skill.read_text().split("**Lite path**", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
        lite = lite.replace('FEATURE_BRANCH="<from Setup>"', 'FEATURE_BRANCH="fix/example"')
        lite = lite.replace('BASE_BRANCH="<from Setup>"', 'BASE_BRANCH="main"')
        base = base or self.git("rev-parse", "main")
        reviewed_head = reviewed_head or self.git("rev-parse", "HEAD")
        lite = lite.replace("<base SHA from the lite floor result>", base)
        lite = lite.replace("<head SHA from the lite floor result>", floor_head or reviewed_head)
        lite = lite.replace("<verified candidate SHA covering the review and final checks>", reviewed_head)
        return lite.replace("<absolute task-next skill directory>", str(Path(__file__).parents[1].resolve()))

    def lite_origin(self):
        origin = self.repo / ".git" / "fixture-origin"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")

    def test_lite_checkout_failure_stops_before_merge_and_push(self):
        # A failed base checkout must not fall through to a no-op merge on the feature branch and
        # a push of the untouched base, which reads as a completed lite merge.
        self.lite_origin()
        self.state("save", text=contract() + self.authority())
        (self.repo / "code.txt").write_text("feature\n")
        self.git("add", ".")
        self.commit()
        (self.repo / "code.txt").write_text("dirty\n")   # blocks `git checkout main`
        result = subprocess.run(["bash", "-x", "-c", self.lite_block()], cwd=self.repo,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("+ git checkout main", result.stderr)
        self.assertNotIn("+ git merge ", result.stderr)
        self.assertNotIn("+ git push", result.stderr)

    def test_lite_merge_conflict_aborts_and_returns_to_feature(self):
        # A conflicted lite merge must not leave the base checkout half-merged for recovery to trip on.
        self.lite_origin()
        self.state("save", text=contract() + self.authority())
        (self.repo / "code.txt").write_text("feature\n")
        self.git("add", ".")
        self.commit()
        self.git("checkout", "-q", "main")
        (self.repo / "code.txt").write_text("base moved\n")
        self.git("add", ".")
        self.commit()
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "fix/example")
        before = self.git("rev-parse", "main")
        result = subprocess.run(["bash", "-c", self.lite_block()], cwd=self.repo, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git("branch", "--show-current"), "fix/example")
        self.assertEqual(self.git("rev-parse", "main"), before)
        self.assertFalse((self.repo / ".git" / "MERGE_HEAD").exists())

    def test_lite_rejects_advanced_base(self):
        self.lite_origin()
        self.state("save", text=contract() + self.authority())
        (self.repo / "notes.md").write_text("notes\n")
        self.git("add", "notes.md")
        self.commit()
        floor_base = self.git("rev-parse", "main")
        reviewed = self.git("rev-parse", "HEAD")

        self.git("checkout", "-qb", "other-base", "main")
        (self.repo / "base-update.md").write_text("base advanced\n")
        self.git("add", "base-update.md")
        self.commit()
        self.git("push", "-q", "origin", "other-base:main")
        self.git("checkout", "-q", "fix/example")
        stale_base = self.lite_block(base=floor_base, reviewed_head=reviewed)
        result = subprocess.run(["bash", "-x", "-c", stale_base], cwd=self.repo, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("+ git checkout main", result.stderr)
        self.assertEqual(self.git("rev-parse", "main"), floor_base)

    def test_lite_rejects_unreviewed_feature_head(self):
        self.lite_origin()
        self.state("save", text=contract() + self.authority())
        (self.repo / "notes.md").write_text("notes\n")
        self.git("add", "notes.md")
        self.commit()
        floor_base = self.git("rev-parse", "main")
        reviewed = self.git("rev-parse", "HEAD")
        (self.repo / "notes.md").write_text("feature advanced\n")
        self.git("add", "notes.md")
        self.commit()
        stale_head = self.lite_block(base=floor_base, reviewed_head=reviewed)
        result = subprocess.run(["bash", "-x", "-c", stale_head], cwd=self.repo, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("+ git checkout main", result.stderr)
        self.assertEqual(self.git("rev-parse", "main"), floor_base)

    def test_lite_merges_and_pushes_the_reviewed_commit(self):
        self.lite_origin()
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "/dev/null")
        self.state("save", text=contract() + self.authority())
        (self.repo / "notes.md").write_text("notes\n")
        self.git("add", "notes.md")
        self.commit()
        floor = self.risk_floor("--lite")
        self.assert_floor(floor, "lite-eligible")
        result = subprocess.run(
            ["bash", "-c", self.lite_block(base=floor["base"], reviewed_head=floor["head"])],
            cwd=self.repo, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("rev-parse", "main^2"), floor["head"])
        self.assertEqual(self.git("rev-parse", "main"), self.git("rev-parse", "refs/remotes/origin/main"))

    def test_lite_base_ref_survives_unrelated_fetch(self):
        self.lite_origin()
        script = self.repo / "dev" / "setup.sh"
        script.parent.mkdir()
        script.write_text("echo ready\n")
        self.git("add", "dev")
        self.commit()
        self.git("push", "-q", "origin", "fix/example")
        self.git("fetch", "-q", "origin", "fix/example")
        self.assertEqual(self.git("rev-parse", "FETCH_HEAD"), self.git("rev-parse", "HEAD"))
        result = self.risk_floor("--lite", base="refs/remotes/origin/main")
        self.assert_floor(result, "hub", "shipped-script")
        self.assertEqual(result["base"], self.git("rev-parse", "main"))
    def test_lite_gates_precede_route_and_effects(self):
        skill = Path(__file__).parents[2] / "task-review-cycle/SKILL.md"
        text = skill.read_text()
        route = text.index("Hub path — push")
        self.assertLess(text.index("authorize --action base-merge"), route)
        self.assertLess(text.index("--action base-push`; both must pass"), route)
        lite = text[text.index("**Lite path**"):]
        self.assertLess(lite.index("--action base-merge"), lite.index("git merge --no-ff"))
        self.assertLess(lite.index("--action base-push"), lite.index('git push origin'))
        for filename in ("batch.md", "tree.md", "edge-cases.md"):
            self.assertIn("git-authorization.md", (Path(__file__).parents[1] / "references" / filename).read_text())

    def risk_floor(self, *flags, cwd=None, receipt=None, base="main", ok=True):
        """Run the documented entry point against a committed Git fixture."""
        skill_dir = Path(__file__).parents[2] / "task-review-cycle"
        floor = (skill_dir / "references/risk-routing.md").read_text()
        floor = floor.split("**Floor**", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
        floor = floor.replace('"<absolute parent directory of the loaded SKILL.md>"', shlex.quote(str(skill_dir)))
        floor = floor.replace('"<base branch from Setup or refreshed base ref>"', shlex.quote(base))
        floor = floor.replace(
            '"<assigned absolute run.json path, or empty for a non-dispatched run>"',
            shlex.quote(str(receipt)) if receipt is not None else "''",
        )
        floor = floor.replace("ROUTE_FLAGS=()", f"ROUTE_FLAGS=({shlex.join(flags)})")
        result = subprocess.run(["bash", "-c", floor],
                                cwd=cwd or self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        if not ok:
            self.assertEqual(result.stdout, "")
        return json.loads(result.stdout) if ok else result.stderr

    def assert_floor(self, result, route, *reasons):
        self.assertEqual(result["route"], route)
        self.assertEqual({reason["code"] for reason in result["reasons"]}, set(reasons))
        self.assertEqual(result["ci_required"], bool(reasons))
        self.assertEqual(result["claude_effort"], "high" if "security-path" in reasons else None)

    def test_linked_worktree_floors_to_hub(self):
        # A worktree cycle (cycle.md → *Worktree cycle*) cannot run the lite merge's
        # `git checkout <base>`: the main worktree holds the base.
        (self.repo / "notes.md").write_text("lite-eligible change\n")
        self.git("add", ".")
        self.commit()
        self.assert_floor(self.risk_floor(), "lite-eligible")
        wt = self.repo / ".worktrees" / "linked"
        self.git("worktree", "add", "-qb", "harness/linked", str(wt))
        self.assert_floor(self.risk_floor("--lite", cwd=wt), "hub", "linked-worktree")

    def test_dispatched_review_policy_floors_to_hub(self):
        receipt = self.repo / "run.json"
        self.assert_floor(self.risk_floor(), "lite-eligible")
        self.assert_floor(self.risk_floor(receipt=receipt), "hub", "three-source-review")
        for policy, required in (
            ({"review_policy": "three-source"}, True),
            ({"review_policy": "head-bound", "require_review_sources": True}, False),
            ({"require_review_sources": True}, True),
            ({"require_review_sources": False}, False),
            ({"review_policy": "unknown"}, True),
            ({}, False),
        ):
            with self.subTest(policy=policy):
                receipt.write_text(json.dumps(policy), encoding="utf-8")
                result = self.risk_floor("--lite", receipt=receipt)
                if required:
                    self.assert_floor(result, "hub", "three-source-review")
                else:
                    self.assert_floor(result, "lite-eligible")

    def test_risk_floor_fails_on_invalid_inputs(self):
        receipt = self.repo / "run.json"
        for payload in ("{", "null", "[]"):
            with self.subTest(payload=payload):
                receipt.write_text(payload, encoding="utf-8")
                self.assertIn("risk_floor:", self.risk_floor(receipt=receipt, ok=False))
        self.assertIn("risk_floor:", self.risk_floor(base="missing-base", ok=False))

    def test_explicit_routes_and_required_checks(self):
        self.assert_floor(self.risk_floor("--lite"), "lite-eligible")
        for flag, reason in (
            ("--pr", "pr-requested"),
            ("--panel", "panel-requested"),
            ("--panel-running", "panel-running"),
            ("--hub-required", "hub-required"),
            ("--ci-required", "ci-required"),
        ):
            with self.subTest(flag=flag):
                self.assert_floor(self.risk_floor("--lite", flag), "hub", reason)
                self.assert_floor(self.risk_floor(flag, "--no-hub"), "local", reason)

    def test_risk_floor_reports_candidate_paths(self):
        self.git("config", "diff.renames", "true")
        self.git("mv", "code.txt", "moved.txt")
        self.git("update-index", "--chmod=+x", "moved.txt")
        (self.repo / "AUTH.MD").write_text("policy\n")
        binary = self.repo / "data.bin"
        binary.write_bytes(b"\x00\x01\xff")
        # Tabs and newlines force display quoting in non-NUL Git output.
        script = self.repo / "dev" / "task\tname\n.py"
        script.parent.mkdir()
        script.write_text("pass\n")
        self.git("add", "AUTH.MD", "data.bin", "dev")
        self.commit()
        result = self.risk_floor("--lite")
        self.assert_floor(result, "hub", "security-path", "binary", "mode-change", "rename", "shipped-script")
        self.assertEqual(result["head"], self.git("rev-parse", "HEAD"))
        self.assertEqual({entry["code"]: entry["path"] for entry in result["reasons"]}, {
            "security-path": "AUTH.MD", "binary": "data.bin", "mode-change": "moved.txt",
            "rename": "moved.txt", "shipped-script": "dev/task\tname\n.py",
        })
        rename = next(item for item in result["reasons"] if item["code"] == "rename")
        self.assertEqual(rename["previous_path"], "code.txt")

    def test_risk_floor_handles_binary_rename_and_more_numstat_records(self):
        self.git("config", "diff.renames", "true")
        (self.repo / "b.bin").write_bytes(b"\x00" * 128)
        self.git("add", "b.bin")
        self.commit()
        base = self.git("rev-parse", "HEAD")
        self.git("mv", "code.txt", "a.txt")
        self.git("mv", "b.bin", "c.bin")
        self.commit()
        result = self.risk_floor(base=base)
        self.assert_floor(result, "hub", "rename", "binary")
        self.assertIn({"code": "binary", "path": "c.bin"}, result["reasons"])

    def test_lite_step4_script_fix_reroutes_to_hub(self):
        # Lite was routed on the pre-review diff; a review fix adding a shipped script must not
        # merge on that stale route.
        skill_dir = Path(__file__).parents[2] / "task-review-cycle"
        (self.repo / "notes.md").write_text("lite-eligible change\n")
        self.git("add", ".")
        self.commit()
        base = self.git("rev-parse", "main")
        initial = self.risk_floor("--lite")
        self.assert_floor(initial, "lite-eligible")
        script = self.repo / "dev/skills/demo/scripts/fix.sh"
        script.parent.mkdir(parents=True)
        script.write_text("echo fixed\n")
        self.assertEqual(self.risk_floor("--lite"), initial)
        self.git("add", ".")
        self.commit()
        repaired = self.risk_floor("--lite", base=base)
        self.assert_floor(repaired, "hub", "shipped-script")
        self.assertNotEqual(initial["head"], repaired["head"])
        skill = (skill_dir / "SKILL.md").read_text()
        floor = "`references/risk-routing.md` → *Floor*"
        step1 = skill.split("## Step 1:", 1)[1].split("## Step 2:", 1)[0]
        self.assertLess(step1.index(floor), step1.index("Hub path — push"))
        lite = skill.split("**Lite path**", 1)[1]
        self.assertLess(lite.index(floor), lite.index("git merge --no-ff"))

    def test_lite_denial_exits_before_checkout_or_merge(self):
        self.state("save", text=contract() + self.authority("pr-only"))
        (self.repo / "code.txt").write_text("feature\n")
        self.git("add", ".")
        self.commit()
        before = self.git("rev-parse", "main")
        result = subprocess.run(["bash", "-c", self.lite_block()], cwd=self.repo, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git("branch", "--show-current"), "fix/example")
        self.assertEqual(self.git("rev-parse", "main"), before)

    def test_local_route_preflight_needs_no_remote_auth(self):
        skill_dir = Path(__file__).parents[2] / "task-review-cycle"
        text = (skill_dir / "SKILL.md").read_text()
        setup = text.split("## Prerequisites and Setup", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
        setup = setup.replace("<absolute parent directory of the loaded SKILL.md>", str(skill_dir.resolve()))
        setup = setup.replace("<from authorization route: --no-hub or empty>", "--no-hub")
        result = subprocess.run(["bash", "-c", setup + '\nprintf "%s" "$PREFLIGHT"'],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        probe = json.loads(result.stdout)
        self.assertTrue(probe["no_hub"])
        self.assertFalse(probe["has_errors"])
        self.assertLess(text.index("Before Setup"), text.index("## Prerequisites and Setup"))
        for doc in (text, (skill_dir / "references/risk-routing.md").read_text(),
                    (skill_dir / "references/review-sources.md").read_text()):
            self.assertNotIn('preflight.sh")', doc)
        wrapper = (skill_dir.parent / "task-review/SKILL.md").read_text()
        self.assertLess(wrapper.index("create a feature branch first"),
                        wrapper.index("archive a diff-review contract"))

    def test_authority_survives_worktree_and_resume(self):
        text = contract() + self.authority("pr-only")
        wt = self.repo / "isolated"
        self.git("worktree", "add", "-qb", "fix/isolated", str(wt))
        saved = self.state("save", text=text, cwd=wt)
        archive = Path(saved["contract_path"])
        git_dir = wt / self.git("-C", str(wt), "rev-parse", "--git-dir")
        registration = git_dir / "task-cycle-contract"
        self.assertEqual(registration.read_text(encoding="utf-8").splitlines(),
                         ["fix/isolated", archive.parent.name])
        self.state("authorize", "--action", "pr-write", cwd=wt)
        self.git("worktree", "remove", str(wt))
        self.assertFalse(registration.exists())
        self.assertTrue(archive.exists())
        self.assertEqual(self.state("inspect")["contract"], None)
        self.state("authorize", "--branch", "fix/isolated", "--action", "pr-write")
        self.state("authorize", "--branch", "fix/isolated", "--action", "base-push", ok=False)

    def test_staged_and_unstaged_are_candidates_not_completion(self):
        for staged in (False, True):
            with self.subTest(staged=staged):
                (self.repo / "code.txt").write_text("partial\n")
                if staged:
                    self.git("add", "code.txt")
                result = self.state("inspect")
                self.assertEqual(result["changes"], "M  code.txt" if staged else " M code.txt")
                self.assertNotIn("stage", result)
                self.assertIsNone(result["contract"])

    def test_bump_and_commit_do_not_prove_completion(self):
        (self.repo / "plugin.json").write_text('{"version":"2.0.0"}')
        self.git("add", ".")
        self.commit()
        result = self.state("inspect")
        self.assertEqual(result["changes"], "")
        self.assertNotIn("stage", result)
        self.assertIsNone(result["contract"])

    def test_untracked_is_visible(self):
        (self.repo / "new.txt").write_text("partial")
        self.assertIn("new.txt", self.state("inspect")["changes"])

    def test_contract_survives_cleanup_and_new_process(self):
        text = "# Example\n" + contract()
        path = self.repo / "tasks.md"
        path.write_text(text)
        saved = self.state("save", "--file", str(path))
        path.unlink()
        self.assertEqual(self.state("inspect")["contract"], text)
        self.assertTrue(Path(saved["contract_path"]).is_file())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_branch_contracts_do_not_overwrite(self):
        self.state("save", text=contract("first"))
        self.state("save", text=contract("different"), ok=False)
        self.assertEqual(self.state("inspect")["contract"], contract("first"))
        self.git("checkout", "-qb", "fix/second")
        self.assertIsNone(self.state("inspect")["contract"])
        self.state("save", text=contract("second"))
        self.git("checkout", "fix/example")
        self.assertEqual(self.state("inspect")["contract"], contract("first"))

    def test_clean_review_resume_verifies_head_without_committing(self):
        """The clean-tree branch of review-cycle Step 1 must still reach commit-guard.

        It may not attempt a commit (nothing to commit), but it may not skip the
        helper either: `--verify-head` is what judges an existing HEAD that was
        committed outside this harness before it is pushed or merged.
        """
        (self.repo / "code.txt").write_text("completed\n")
        self.git("add", ".")
        self.commit()
        review = SCRIPT.parents[2] / "task-review-cycle" / "SKILL.md"
        section = review.read_text().split("## Step 1: Commit, route, PR", 1)[1]
        block = section.split("```bash\n", 1)[1].split("```", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            skill = Path(directory)
            (skill / "scripts").mkdir()
            helper = skill / "scripts" / "commit-and-push.sh"
            # Fails the run on any invocation that is not the no-commit verification.
            helper.write_text(
                'for a in "$@"; do [ "$a" = "--verify-head" ] && '
                '{ echo verified; exit 0; }; done\n'
                "echo 'unexpected commit attempt' >&2\nexit 1\n"
            )
            block = block.replace("<absolute parent directory of the loaded SKILL.md>", str(skill))
            result = subprocess.run(["bash", "-e", "-c", block], cwd=self.repo,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("unexpected commit", result.stderr)
            # The clean branch must call the helper, not fabricate a sentinel.
            silent = block.replace(
                'RESULT=$(bash "$SKILL_DIR/scripts/commit-and-push.sh" --verify-head)',
                "RESULT='{\"committed\":false,\"resumed\":true}'")
            self.assertNotEqual(silent, block, "the clean branch no longer calls the helper")
            # And the dirty branch must still attempt a real commit: force it and
            # watch the stub reject anything that is not --verify-head.
            dirty_path = block.replace('if [[ -n "$DIRTY" ]]; then', 'if true; then')
            result = subprocess.run(["bash", "-e", "-c", dirty_path], cwd=self.repo,
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unexpected commit", result.stderr)

    def step1_blocks(self):
        review = SCRIPT.parents[2] / "task-review-cycle" / "SKILL.md"
        section = review.read_text().split("## Step 1: Commit, route, PR", 1)[1]
        section = section.split("\n## Step 2", 1)[0]
        return [chunk.split("```", 1)[0] for chunk in section.split("```bash\n")[1:]]

    def run_with_recording_helper(self, block):
        """Run a Step 1 block against stub helpers; return the args commit-and-push.sh got."""
        with tempfile.TemporaryDirectory() as directory:
            skill = Path(directory)
            (skill / "scripts").mkdir()
            log = skill / "args.log"
            (skill / "scripts" / "commit-and-push.sh").write_text(
                f'printf "%s\\n" "$@" > "{log}"\n'
                "echo '{\"pr_number\":\"1\",\"pr_url\":\"u/1\"}'\n")
            (skill / "scripts" / "preflight.sh").write_text(
                "echo '{\"base_branch\":\"main\"}'\n")
            block = block.replace("<absolute parent directory of the loaded SKILL.md>", str(skill))
            result = subprocess.run(["bash", "-e", "-c", block], cwd=self.repo,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return log.read_text().splitlines()

    def test_dirty_step1_passes_prefer_staged(self):
        """PR #291: a stray edit present before Step 1 must not ride into the commit.

        The cycle stages its reviewed in-scope files before validation; Step 1 then
        commits that index (--prefer-staged) instead of auto-staging every changed file.
        test_commit_and_push.py pins what the flag does; this pins that Step 1 passes it.
        """
        (self.repo / "code.txt").write_text("dirty\n")
        self.assertIn("--prefer-staged", self.run_with_recording_helper(self.step1_blocks()[0]))

    def test_hub_pr_block_never_commits(self):
        """PR #277: the hub PR block's --pr call must carry --no-commit, or it auto-stages
        a dirty file Step 1 left behind and pushes it in a second commit."""
        hub_block = next(b for b in self.step1_blocks() if "--pr " in b)
        (self.repo / "stray.txt").write_text("stray\n")
        args = self.run_with_recording_helper(hub_block)
        self.assertIn("--pr", args)
        self.assertIn("--no-commit", args)

    def test_save_refused_on_base_branch(self):
        # A --tree run's archive heredoc executes from the main checkout unless it cds
        # into the worktree; keying that contract to `main` blocks the next cycle's save.
        self.git("checkout", "-q", "main")
        error = self.state("save", text=contract("main"), ok=False)
        self.assertIn("base branch", error)
        self.assertIsNone(self.state("inspect")["contract"])

    def test_evidence_records_tree_and_invalidates_on_change(self):
        self.state("save", text=contract())
        recorded = self.state("evidence", "--command", "pytest -q", "--exit", "0",
                              "--log", "/tmp/run.log", "--env", "python 3.12")
        self.assertEqual(recorded["command"], "pytest -q")
        self.assertEqual(recorded["exit_code"], 0)
        seen = self.state("inspect")
        self.assertEqual(seen["evidence"][0]["log"], "/tmp/run.log")
        self.assertEqual(seen["evidence"][0]["environment"], "python 3.12")
        self.assertTrue(seen["tree_matches_current"])
        (self.repo / "code.txt").write_text("changed after the checks ran\n")
        self.git("add", "code.txt")
        self.assertFalse(self.state("inspect")["tree_matches_current"])

    def test_evidence_keeps_one_record_per_command(self):
        self.state("save", text=contract())
        self.state("evidence", "--command", "lint", "--exit", "1")
        self.state("evidence", "--command", "pytest -q", "--exit", "0")
        records = self.state("inspect")["evidence"]
        self.assertEqual([(r["command"], r["exit_code"]) for r in records],
                         [("lint", 1), ("pytest -q", 0)])
        # A rerun of the same command replaces its own record only, now the latest.
        self.state("evidence", "--command", "lint", "--exit", "0")
        records = self.state("inspect")["evidence"]
        self.assertEqual([(r["command"], r["exit_code"]) for r in records],
                         [("pytest -q", 0), ("lint", 0)])

    def test_unwritable_index_tree_is_a_mismatch(self):
        self.state("save", text=contract())
        self.git("checkout", "-q", "main")
        (self.repo / "code.txt").write_text("main side\n")
        self.git("add", "code.txt")
        self.commit()
        self.git("checkout", "-q", "fix/example")
        (self.repo / "code.txt").write_text("branch side\n")
        self.git("add", "code.txt")
        self.commit()
        # Neutralize ambient config: without an identity git refuses before merging (CI).
        subprocess.run(["git", "-C", str(self.repo), "-c", "core.hooksPath=/dev/null",
                        "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        "merge", "-q", "main"], capture_output=True)
        self.assertTrue(self.git("ls-files", "-u"), "fixture must leave an unmerged index")
        recorded = self.state("evidence", "--command", "pytest -q", "--exit", "0")
        self.assertIsNone(recorded["tree"])   # an unmerged index cannot be written
        self.assertFalse(self.state("inspect")["tree_matches_current"])

    def test_legacy_single_record_evidence_is_read(self):
        saved = self.state("save", text=contract())
        legacy = Path(saved["contract_path"]).with_name("evidence.json")
        tree = self.git("write-tree")
        legacy.write_text(json.dumps({"head": "x", "tree": tree, "command": "pytest",
                                      "exit_code": 0, "log": None, "environment": None}))
        seen = self.state("inspect")
        self.assertEqual([r["command"] for r in seen["evidence"]], ["pytest"])
        self.assertTrue(seen["tree_matches_current"])

    def test_evidence_requires_an_archived_contract(self):
        self.assertIn("save it before evidence",
                      self.state("evidence", "--command", "pytest", "--exit", "0", ok=False))

    def test_retire_frees_a_reused_branch_name(self):
        self.state("save", text=contract("first_cycle"))
        retired = self.state("retire")
        self.assertTrue(retired["retired"])
        self.assertIsNone(self.state("inspect")["contract"])
        # A later cycle deriving the same branch name now saves without --replace.
        self.state("save", text=contract("second_cycle"))
        self.assertEqual(self.state("inspect")["contract"], contract("second_cycle"))

    def test_retire_is_idempotent(self):
        self.assertFalse(self.state("retire")["retired"])

    def test_sonnet_attempt_survives_resave_but_not_contract_replacement(self):
        first_contract = contract("first_cycle")
        saved = self.state("save", text=first_contract)
        marker = Path(saved["contract_path"]).with_name("agy-test-gaps.run")
        marker.write_text("first-review", encoding="utf-8")
        self.state("save", text=first_contract)
        self.assertTrue(marker.is_file())
        self.state("save", "--replace", text=contract("second_cycle"))
        self.assertFalse(marker.exists())

    def test_review_dispositions_survive_retirement_and_scope_replacement(self):
        self.state("save", text=contract("first_cycle"))
        disposition = {"head": "abc", "id": "same-defect", "sources": ["code-review", "codex"],
                       "disposition": "dropped", "reason": "wrong"}
        note = "Review passed\nReview disposition " + json.dumps(disposition)
        self.state("note", text=note)
        self.state("save", "--replace", text=contract("second_cycle"))
        self.assertIsNone(self.state("inspect")["notes"])
        disposition = {**disposition, "head": "def", "sources": ["agy"], "reason": "out-of-scope"}
        self.state("note", text="Review disposition " + json.dumps(disposition))
        retired = self.state("retire")
        latest = Path(retired["review_dispositions_path"])
        self.assertEqual(json.loads(latest.read_text(encoding="utf-8")), disposition)
        self.assertEqual(len(list(latest.parent.glob("*.jsonl"))), 2)
        self.assertIsNone(self.state("inspect")["notes"])

    def test_contract_without_criteria_refused(self):
        self.assertIn("Acceptance criteria", self.state("save", text="just prose", ok=False))
        empty = "**Acceptance criteria:**\n**Out of scope:** none\n"
        self.assertIn("Acceptance criteria", self.state("save", text=empty, ok=False))

    def test_every_criterion_section_is_checked(self):
        # A batch aggregate contract carries one criteria section per unit.
        second = contract("b").replace(" → `pytest -k b`", "")
        self.assertIn("names no check", self.state("save", text=contract("a") + second, ok=False))
        self.state("save", text=contract("a") + contract("b").replace("→", "->"))

    def test_tasks_md_heading_form_is_checked(self):
        block = "# Sprint\nstatus: active\n## Acceptance criteria\n- [ ] works → `true`\n## Covers\n- [ ] item\n"
        self.assertIn("names no check",
                      self.state("save", text=block.replace(" → `true`", ""), ok=False))
        self.state("save", text=block)

    def test_notes_append_and_survive_for_a_fresh_session(self):
        self.assertIn("save it before", self.state("note", text="x", ok=False))
        self.state("save", text=contract())
        self.state("note", text="tried A: failed on B")
        self.state("note", text="next: check C")
        notes = self.state("inspect")["notes"]
        self.assertIn("tried A: failed on B", notes)
        self.assertLess(notes.index("tried A"), notes.index("next: check C"))
        self.state("note", text=" \n", ok=False)

    def test_replace_drops_the_previous_cycles_notes(self):
        self.state("save", text=contract("first"))
        self.state("note", text="old cycle: tried A")
        self.state("save", "--replace", text=contract("second"))
        self.assertIsNone(self.state("inspect")["notes"])

    def test_replace_drops_the_previous_cycles_evidence(self):
        # A command the revised contract dropped would otherwise hold tree_matches_current false.
        self.state("save", text=contract("first"))
        self.state("evidence", "--command", "pytest", "--exit", "0")
        self.state("save", "--replace", text=contract("second"))
        self.assertIsNone(self.state("inspect")["evidence"])

    def test_identical_legacy_contract_resaves_without_checks(self):
        # An archive written before criteria needed a check must still re-save idempotently.
        legacy = "**Acceptance criteria:**\n- [ ] works\n"
        slot = Path(self.state("inspect")["contract_path"])
        slot.parent.mkdir(parents=True)
        slot.write_text(legacy)
        self.state("save", text=legacy)

    def test_other_bullets_and_stray_arrows_do_not_pass(self):
        star = contract().replace("- [ ]", "* [ ]").replace(" → `pytest -k example`", "")
        self.assertIn("names no check", self.state("save", text=star, ok=False))
        inline = "**Acceptance criteria:**\n- [ ] maps a->b\n"
        self.assertIn("names no check", self.state("save", text=inline, ok=False))

    def test_heading_spelling_variants_are_recognised(self):
        for heading in ("**Acceptance criteria**:", "**Acceptance criteria**", "## Acceptance criteria:"):
            with self.subTest(heading=heading):
                bare = f"{heading}\n- [ ] works\n"
                self.assertIn("names no check", self.state("save", text=bare, ok=False))

    def test_wrapped_criterion_check_on_continuation_line(self):
        wrapped = ("**Acceptance criteria:**\n- [ ] a long criterion that wraps\n"
                   "  onto a second line → `pytest -k wrap`\n**Out of scope:** none\n")
        self.state("save", text=wrapped)


if __name__ == "__main__":
    unittest.main()
