# DA Registry promotion version

Opening or reopening a same-repository `develop` to `staging` PR prepares the
version on `develop`. If the two branches have the same version, the bot bumps
the patch once. If `develop` already has a different version, the bot leaves it
alone.

Wait for the new PR head's checks and for Jenkins to publish a `develop` chart
from the exact tree the PR will merge. Then merge the promotion PR. Staging
inherits `init.yaml` and deploys `<version>-staging.<build>` using the existing
Jenkins promotion. The bot does not merge PRs or write to `staging`.

The workflow uses the built-in `GITHUB_TOKEN` for the version commit. That
commit does not trigger push workflows, so the bot explicitly dispatches
`checks.yml` on `develop`. The Jenkins develop gate
(`REQUIRE_DEVELOP_CHECKS=1 ci/deploy/require-green-checks.sh`) requires the
`contracts` and `chart` jobs to succeed on its exact source commit. No repository secret is
required.

Before it commits, the bot checks that each dispatched workflow declares
`workflow_dispatch` on `develop` and on the default branch, because GitHub
refuses the dispatch otherwise. It also stops if `staging` has no `init.yaml`.

GitHub takes `pull_request_target` and `workflow_dispatch` workflows from the
**default branch**. This repository's default branch is `main`, while
promotions go from `develop` to `staging`. The bot runs only once
`advance-release-version.yml` and a dispatchable `checks.yml` are on the default
branch (or the default branch is changed to `develop`).

If a dispatch fails after the commit was created, do not bump again. With the
bump still at the tip of `develop`, manually dispatch the missing workflow on
`develop`. Confirm the workflow run shows the bump SHA before retrying Jenkins.

For the first or an already-open promotion, dispatch **Prepare staging release
version** on `develop` with the PR number and exact current develop version
to increment. Rerunning with the same expected version does not increment twice.
