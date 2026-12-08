"""ci/deploy/require-green-checks.sh with a stand-in curl (no network): green deploys, failed and pending-too-long stop
the build, pending is read again, and both pipelines run the gate before anything is deployed."""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ci/deploy/require-green-checks.sh"
SHA = "4db9d979983b739639ece05110ec940c34253fe6"
# Answers in order from $ANSWERS/<n>.runs and <n>.status; the last pair repeats. Records each URL and header line.
CURL = r"""#!/usr/bin/env bash
url=${@: -1}
printf '%s\n' "$*" >> "$ANSWERS/calls"
case "$url" in
  */check-runs*) kind=runs; n=$(( $(cat "$ANSWERS/n" 2>/dev/null || echo 0) + 1 )); echo $n > "$ANSWERS/n" ;;
  */status) kind=status; n=$(cat "$ANSWERS/n") ;;
esac
while [ ! -f "$ANSWERS/$n.$kind" ]; do n=$((n - 1)); done
out=
while [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done
cat "$ANSWERS/$n.$kind" > "${out:-/dev/stdout}"
"""


def run(name, status="completed", conclusion="success", app="github-actions"):
    return {"name": name, "status": status, "conclusion": conclusion if status == "completed" else None,
            "app": {"slug": app}}


# The jobs of .github/workflows/checks.yml: a develop commit deploys only when each of them reported success.
REQUIRED = ("contracts", "chart")


@unittest.skipUnless(shutil.which("bash") and shutil.which("python3"), "needs bash and python3")
class RequireGreenChecks(unittest.TestCase):
    def gate(self, *answers, token="", wait="30", develop="0"):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "bin").mkdir()
            curl = tmp / "bin/curl"
            curl.write_text(CURL, newline="\n")
            curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
            for n, (runs, statuses) in enumerate(answers, 1):
                (tmp / f"{n}.runs").write_text(json.dumps({"total_count": len(runs), "check_runs": runs}))
                (tmp / f"{n}.status").write_text(json.dumps({"statuses": statuses}))
            env = dict(os.environ, PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}", ANSWERS=str(tmp),
                       GH_TOKEN=token, WAIT_MINUTES=wait, POLL_SECONDS="0", REQUIRE_DEVELOP_CHECKS=develop)
            done = subprocess.run(["bash", str(SCRIPT), "Centre-for-Open-Societal-Systems/da-registry", SHA],
                                  env=env, capture_output=True, text=True, timeout=60)
            calls = (tmp / "calls").read_text() if (tmp / "calls").exists() else ""
            return done.returncode, done.stdout + done.stderr, calls

    def test_all_green_deploys(self):
        code, out, calls = self.gate(([run("contracts"), run("chart"), run("build", conclusion="skipped")], []))
        self.assertEqual(code, 0, out)
        self.assertIn("green 3 check run(s): build, chart, contracts", out)
        self.assertIn(f"/commits/{SHA}/check-runs", calls)

    def test_a_failed_check_stops_at_once(self):
        code, out, _ = self.gate(([run("contracts", conclusion="failure"), run("chart", status="in_progress")], []))
        self.assertEqual(code, 1)
        self.assertIn("not green: contracts=failure; nothing is deployed", out)

    def test_a_failed_status_stops(self):
        code, out, _ = self.gate(([run("contracts")], [{"context": "ci/other", "state": "error"}]))
        self.assertEqual(code, 1)
        self.assertIn("ci/other=error", out)

    def test_pending_is_read_again_until_green(self):
        code, out, _ = self.gate(([], []), ([run("chart", status="queued")], []), ([run("chart")], []))
        self.assertEqual(code, 0, out)
        self.assertIn("waiting for checks", out)
        self.assertIn("no check runs reported yet", out)

    def test_pending_too_long_never_deploys(self):
        code, out, _ = self.gate(([run("chart", status="in_progress")], []), wait="0")
        self.assertEqual(code, 1)
        self.assertIn("still pending after 0 min (chart); nothing is deployed", out)

    def test_the_token_is_sent_but_never_printed(self):
        code, out, calls = self.gate(([run("chart")], []), token="t0ken-value")
        self.assertEqual(code, 0, out)
        self.assertIn("Authorization: Bearer t0ken-value", calls)
        self.assertNotIn("t0ken-value", out)

    def test_a_short_sha_is_refused(self):
        done = subprocess.run(["bash", str(SCRIPT), "o/r", "4db9d979983b"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)


@unittest.skipUnless(shutil.which("bash") and shutil.which("python3"), "needs bash and python3")
class DevelopNeedsEveryNamedCheck(unittest.TestCase):
    gate = RequireGreenChecks.gate

    def refused(self, runs, missing):
        code, out, _ = self.gate((runs, []), wait="0", develop="1")
        self.assertEqual(code, 1, out)
        self.assertIn(f"{missing} (needs success)", out)

    def test_every_required_check_green_deploys(self):
        code, out, calls = self.gate(([run(name) for name in REQUIRED], []), develop="1")
        self.assertEqual(code, 0, out)
        self.assertIn(f"/commits/{SHA}/check-runs", calls)

    def test_another_green_check_alone_does_not_deploy(self):
        self.refused([run("delivery")], REQUIRED[0])

    def test_each_missing_check_blocks(self):
        for missing in REQUIRED:
            with self.subTest(missing):
                self.refused([run(name) for name in REQUIRED if name != missing], missing)

    def test_a_skipped_or_neutral_required_check_blocks(self):
        for conclusion in ("skipped", "neutral"):
            with self.subTest(conclusion):
                self.refused([run(REQUIRED[0], conclusion=conclusion)] + [run(n) for n in REQUIRED[1:]], REQUIRED[0])

    def test_a_same_name_from_another_app_blocks(self):
        self.refused([run(REQUIRED[0], app="other-app")] + [run(n) for n in REQUIRED[1:]], REQUIRED[0])

    def test_checks_that_appear_after_the_dispatch_are_waited_for(self):
        code, out, _ = self.gate(([], []), ([run(name) for name in REQUIRED], []), develop="1")
        self.assertEqual(code, 0, out)
        self.assertIn("waiting for checks", out)

    def test_the_required_names_are_the_jobs_of_checks_yml(self):
        workflow = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        jobs = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\n", workflow.split("\njobs:\n", 1)[1])
        self.assertEqual(sorted(jobs), sorted(REQUIRED))


class PipelinesRunTheGateBeforeDeploying(unittest.TestCase):
    def test_develop_gates_before_the_first_deploy_stage(self):
        text = (ROOT / "ci/pipelines/dev.groovy").read_text(encoding="utf-8")
        gate = text.index("stage('Checks green')")
        self.assertLess(text.index("stage('Build & Push')"), gate)
        self.assertLess(gate, text.index("stage('Package chart')"))
        self.assertIn("""sh 'REQUIRE_DEVELOP_CHECKS=1 bash ci/deploy/require-green-checks.sh Centre-for-Open-Societal-Systems/da-registry "$(git rev-parse --verify HEAD)"'""", text)

    def test_staging_gates_before_the_promotion(self):
        text = (ROOT / "ci/pipelines/staging.groovy").read_text(encoding="utf-8")
        gate = text.index("stage('Checks green')")
        self.assertLess(gate, text.index("stage('Promote and deploy')"))
        self.assertIn("""sh 'bash ci/deploy/require-green-checks.sh Centre-for-Open-Societal-Systems/da-registry "$(git rev-parse --verify HEAD)"'""", text)


if __name__ == "__main__":
    unittest.main()
