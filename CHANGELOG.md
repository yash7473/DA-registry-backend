# Changelog

Notable changes to the DA Registry, newest first, in the format of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions are the repository version in `init.yaml` (see [release](docs/release.md)). Before this file, the history is
the git log and the pull requests.

## [Unreleased]

### Added

- A second register, **Staff** (staff of the Ministry of Agriculture and the bureaus), beside the DA register and
  apart from it: its own tables, form, rules, list and file import, and a Staff ID (`STAFF-` and 10 digits). The form
  asks for the Department and the Designation, from two new Master Data lists (`STAFF_DEPARTMENT`, `STAFF_POSITION`).
  Needs, before it is used on a cluster: those two lists in the cluster's Master Data (they are in openg2p-data since
  its PR #92). See "The Staff register" in the README.
- A change to a staff member is approved in two stages (`registry.change_request.staff`) by two different people
  (`alex.carter`, then `nina.patel`; `admin` is on neither stage). The seed adds these two only to a stage that has no
  approver, so an environment's own approvers are kept. A change to a development agent is applied without an
  approval, as before.
- One staff member per Fayda ID, checked on every save, with a unique index on the active records.
- The chart pin moves to `openg2p-da-registry` 1.0.0-dev.24, whose ID generator issues IDs of type `staff`.
- `import-templates/Staff_Import_Template.xlsx` and `.csv`.
- One email, one person, across the DA and the Staff registers: a record is refused when its email already belongs to
  an active record of either register or to a submission waiting for approval, on the web form, a file import, the DA
  Services push and a change request, and again when the form is sent for approval. DA Services sees it as the new
  exception type `DUPLICATE_EMAIL`. Records that already share an email are left as they are; see "One email, one
  person" in the README.
- Invite mail for a new Keycloak account: after the registry creates the account of an approved person, Keycloak
  mails them a link to set their own password. Nobody can sign in before the link is used. A mail that fails is
  recorded and tried again. On by default; `DA_KEYCLOAK_INVITE_EMAIL=false` switches it off for a realm without
  email settings. The local stack has a mail catcher (http://localhost:8025). See `docs/keycloak-users.md`.
- `ci/validate.sh` runs every test in `test/`, in GitHub and in Jenkins (#85).
- Guard tests for contracts between files that nothing checks at runtime (#86):
  - every field the widgets, schemas, templates and reporting views use is a column, and every dropdown list is in
    the pinned openg2p-data;
  - every seed INSERT has ON CONFLICT;
  - consent scope ids are releasable by the DCI search response;
  - `search_text` is built from real columns;
  - AWE policy keys join across the registry and AWE seeds;
  - every copy of the platform version follows the pin.
- A lint over every Python file with the rules in `ruff.toml`, and a coverage report of the extension tests, with no
  minimum yet. `ci/README.md`: where each check runs (#87).
- `docs/deployment.md`, including the reporting views, `docs/release.md` and this changelog.

### Changed

- The DA form, record page, list and import sheet say **Designation** where they said Position. The field
  (`position`), the `DA_POSITION` list and its codes are unchanged, and a file with the old "Position" heading still
  loads.

### Removed

- The shared first password of a Keycloak account (`DA_KEYCLOAK_INITIAL_PASSWORD`, `DA_KEYCLOAK_FORCE_PASSWORD_CHANGE`).
  The registry no longer gives an account a password; the settings do nothing if a deployment still sets them, and
  accounts made earlier keep the password they have. A realm needs its email settings before this is deployed to it.

### Known issues

- The import template writes `source` into each education record, and the Qualification register has no `source`
  column, so it is never stored.
- The family Relationship list `DA_RELATIONSHIP` is not in openg2p-data at the commit db-seed pins (`34b2394`), so the
  family Relationship field has no list to show. It is on openg2p-data develop.
- The local stack (`docker-compose.yml`, `docker/local-dev/data-loaders`) pins openg2p-data `dc7e7bf`, not the
  `34b2394` db-seed uses, so local dropdowns differ from the deployed ones.
- The sanity check's denied scope `qualifications` is never a key of the DCI response, so it cannot detect a leak.
- `scripts/bump-rp-version.sh` is out of date ([release](docs/release.md#changing-the-platform-version)).
