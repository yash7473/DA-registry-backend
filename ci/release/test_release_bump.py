"""ci/release/release_bump.py and its workflow, with a stand-in GitHub API (no network)."""
import base64
import re
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from release_bump import WORKFLOWS, bump, promotion, main

ROOT = Path(__file__).resolve().parents[2]
CHECKS = 'on:\n  push:\n  pull_request:\n  workflow_dispatch:\n'
NO_DISPATCH = 'on:\n  push:\n  # workflow_dispatch: not declared\n  pull_request:\n'


class VersionTests(unittest.TestCase):
    def test_bump_preserves_comments_and_newlines(self):
        self.assertEqual(bump(b'version: 1.0.1\n', b'# note\r\nversion: 1.0.1\r\n'),
                         b'# note\r\nversion: 1.0.2\r\n')

    def test_replay_or_new_release_does_not_bump(self):
        for version in (b'1.0.2', b'2.0.0'):
            self.assertIsNone(bump(b'version: 1.0.1\n', b'version: ' + version + b'\n'))

    def test_rejects_invalid_or_duplicate_version(self):
        for source in (b'version: 1.0\n', b'version: 1.0.1\nversion: 1.0.2\n'):
            with self.assertRaises(ValueError):
                bump(b'version: 1.0.1\n', source)


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.repo = 'org/registry'
        self.head = 'a' * 40
        self.base = 'b' * 40
        self.pr = dict(state='open', number=42,
                       head={'ref': 'develop', 'sha': self.head, 'repo': {'full_name': self.repo}},
                       base={'ref': 'staging', 'sha': self.base, 'repo': {'full_name': self.repo}})

    def test_only_open_same_repo_promotion(self):
        self.assertTrue(promotion(self.pr, self.repo))
        self.assertFalse(promotion(dict(self.pr, state='closed'), self.repo))
        self.assertFalse(promotion(dict(self.pr, head={'ref': 'develop', 'repo': None}), self.repo))

    def run_bot(self, develop, staging, expected='', live_pr=None, dispatches=None, checks=CHECKS,
                default_checks=CHECKS, dispatch_error=False, moved_after_bump=False, calls=None):
        calls = [] if calls is None else calls
        new_sha = 'c' * 40
        pr = self.pr if live_pr is None else live_pr
        source = {self.base: staging, self.head: develop}

        def not_found():
            raise subprocess.CalledProcessError(1, ['gh', 'api'], 'HTTP 404')

        def api(endpoint, *args, payload=None):
            if endpoint == f'repos/{self.repo}':
                return {'default_branch': 'main'}
            if '/contents/.github/workflows/' in endpoint:
                text = default_checks if endpoint.endswith('ref=main') else checks
                return not_found() if text is None else {'content': base64.b64encode(text.encode()).decode()}
            if endpoint.endswith('/pulls/42'):
                return pr
            if endpoint.endswith('/git/ref/heads/develop'):
                moved = 'd' * 40 if moved_after_bump else new_sha
                return {'object': {'sha': moved if new_sha in source else self.head}}
            if endpoint.endswith('/git/ref/heads/staging'):
                return {'object': {'sha': self.base}}
            if endpoint.endswith('/dispatches'):
                self.assertEqual(payload, {'ref': 'develop'})
                self.assertIn(new_sha, source)
                if dispatch_error:
                    not_found()
                if dispatches is not None:
                    dispatches.append(endpoint.rsplit('/', 2)[1])
                return None
            if endpoint == 'graphql':
                update = payload['variables']['input']
                self.assertEqual(update['expectedHeadOid'], self.head)
                self.assertEqual(update['branch']['branchName'], 'develop')
                addition, = update['fileChanges']['additions']
                self.assertEqual(addition['path'], 'init.yaml')
                source[new_sha] = base64.b64decode(addition['contents'])
                calls.append(source[new_sha])
                return {'data': {'createCommitOnBranch': {'commit': {'oid': new_sha}}}}
            content = source[endpoint.split('ref=')[1]]
            return not_found() if content is None else {'content': base64.b64encode(content).decode()}

        env = dict(GITHUB_REPOSITORY=self.repo, PROMOTION_PR='42', GH_TOKEN='test',
                   EXPECTED_VERSION=expected, OPENED_BASE_SHA='' if expected else self.base)
        with patch.dict('os.environ', env, clear=True), patch('release_bump.gh', side_effect=api):
            main()
        return calls

    def test_updates_develop_for_the_open_promotion(self):
        v = b'version: 1.0.1\n'
        self.assertEqual(self.run_bot(v, v), [b'version: 1.0.2\n'])

    def test_does_not_bump_again_when_develop_is_ahead(self):
        self.assertEqual(self.run_bot(b'version: 1.0.2\n', b'version: 1.0.1\n'), [])

    def test_manual_dispatch_prepares_existing_promotion(self):
        self.assertEqual(self.run_bot(b'version: 1.0.1\n', b'version: 1.0.0\n', '1.0.1'),
                         [b'version: 1.0.2\n'])
        self.assertEqual(self.run_bot(b'version: 1.0.2\n', b'version: 1.0.0\n', '1.0.1'), [])

    def test_does_not_write_for_closed_or_stale_promotion(self):
        v = b'version: 1.0.1\n'
        self.assertEqual(self.run_bot(v, v, live_pr=dict(self.pr, state='closed')), [])
        self.assertEqual(self.run_bot(v, v, live_pr=dict(self.pr, base=dict(self.pr['base'], sha='d' * 40))), [])

    def test_builtin_token_dispatches_every_validation_workflow_after_bump(self):
        dispatches = []
        v = b'version: 1.0.1\n'
        self.assertEqual(self.run_bot(v, v, dispatches=dispatches),
                         [b'version: 1.0.2\n'])
        self.assertEqual(dispatches, list(WORKFLOWS))

    def test_noop_does_not_dispatch_checks(self):
        dispatches = []
        self.assertEqual(self.run_bot(b'version: 1.0.2\n', b'version: 1.0.1\n',
                                      dispatches=dispatches), [])
        self.assertEqual(dispatches, [])

    def assert_refused_before_commit(self, error, **kwargs):
        calls, dispatches = [], []
        v = b'version: 1.0.1\n'
        with self.assertRaises(error):
            self.run_bot(v, kwargs.pop('staging', v), calls=calls, dispatches=dispatches, **kwargs)
        self.assertEqual((calls, dispatches), ([], []))

    def test_no_commit_when_develop_checks_cannot_be_dispatched(self):
        self.assert_refused_before_commit(RuntimeError, checks=NO_DISPATCH)

    def test_no_commit_when_default_branch_checks_cannot_be_dispatched(self):
        self.assert_refused_before_commit(RuntimeError, default_checks=NO_DISPATCH)

    def test_no_commit_when_default_branch_has_no_checks_workflow(self):
        self.assert_refused_before_commit(subprocess.CalledProcessError, default_checks=None)

    def test_no_commit_when_staging_has_no_version_file(self):
        self.assert_refused_before_commit(subprocess.CalledProcessError, staging=None)

    def test_failed_dispatch_fails_the_run(self):
        v = b'version: 1.0.1\n'
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_bot(v, v, dispatch_error=True)

    def test_develop_moving_after_the_bump_fails_without_dispatch(self):
        dispatches = []
        v = b'version: 1.0.1\n'
        with self.assertRaisesRegex(RuntimeError, 'Develop moved before dispatching'):
            self.run_bot(v, v, dispatches=dispatches, moved_after_bump=True)
        self.assertEqual(dispatches, [])


class WorkflowTests(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding='utf-8')

    def test_bot_runs_only_develop_code_with_minimal_permissions(self):
        text = self.read('.github/workflows/advance-release-version.yml')
        for expected in ('\npermissions: {}\n', 'branches: [staging]', 'types: [opened, reopened]',
                         "github.ref == 'refs/heads/develop'",
                         'github.event.pull_request.head.repo.full_name == github.repository',
                         'ref: refs/heads/develop', 'persist-credentials: false',
                         '      contents: write\n      actions: write\n      pull-requests: read\n    runs-on'):
            self.assertIn(expected, text)
        self.assertNotIn('secrets.', text)
        self.assertNotIn('pull_request.head.sha }}', text)

    def test_checks_can_be_dispatched_and_run_these_tests(self):
        self.assertIn('python -m unittest discover -s ci/release -v', self.read('.github/workflows/checks.yml'))

    def test_every_dispatched_workflow_declares_the_trigger(self):
        for workflow in WORKFLOWS:
            with self.subTest(workflow):
                self.assertRegex(self.read(f'.github/workflows/{workflow}'), r'(?m)^  workflow_dispatch:')

    def test_every_push_workflow_is_dispatched(self):
        pushed = sorted(path.name for path in (ROOT / '.github/workflows').glob('*.yml')
                        if re.search(r'(?m)^  push:', path.read_text(encoding='utf-8')))
        self.assertEqual(pushed, sorted(WORKFLOWS))


if __name__ == '__main__':
    unittest.main()
