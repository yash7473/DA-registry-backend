"""One email, one person, across every register of people (DA and Staff).

An email is a person's sign-in: Keycloak keeps one account per email, so two
active people with one email cannot both sign in, whichever register each is
in. The check runs when a record is saved (web form, file import, the DA
Services push, a change request), as the Fayda ID check does, so the user is
told on the contact section and can correct it there.

An email is taken by:
  - an ACTIVE record of any register below;
  - a submission of any register below that is waiting for approval, or is
    approved and not yet written to the register.
It is not taken by a draft (an abandoned draft would hold the email for ever),
a rejected submission or a record that is no longer active (a development
agent who became staff keeps their email in the Staff register).

The record being saved is left out by its internal_record_id, so saving a
section again, or a change request on the record itself, is not a duplicate of
itself. Emails are compared trimmed and without regard to case.

This is the one file that names the tables of both registers. It reads the
email, the ID and the status of a record, and writes nothing. A register is
added to the rule by adding it to REGISTERS.
"""

from dataclasses import dataclass

from openg2p_fastapi_common.context import dbengine
from sqlalchemy import text


@dataclass(frozen=True)
class Register:
    register_table: str
    intake_table: str

    @property
    def index(self) -> str:
        """The unique index on the active records' emails (startup_migration)."""
        return f"ux_{self.register_table}_email_active"


REGISTERS = (
    Register("g2p_register_das", "g2p_intake_form_das"),
    Register("g2p_register_staffs", "g2p_intake_form_staffs"),
)

# How an email is compared, in SQL and in normalise().
EMAIL_KEY_SQL = 'lower(btrim("email"))'

# Held by a submit until it is committed, one lock per email: two submits of
# one email take turns (required_fields_mixin._check_email_at_submit).
SUBMIT_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('email:' || :email))"

_TABLES_SQL = text(
    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name = ANY(:names)"
)


def normalise(email) -> str:
    return "" if email is None else str(email).strip().lower()


def registered_sql(register: Register) -> str:
    return (
        f'SELECT "functional_record_id" FROM "public"."{register.register_table}" '
        f"WHERE {EMAIL_KEY_SQL} = :email AND \"record_status\" = 'ACTIVE' "
        'AND "internal_record_id"::text <> :own LIMIT 1'
    )


def submission_sql(register: Register) -> str:
    return (
        f'SELECT s.application_reference FROM "public"."{register.intake_table}" f '
        "JOIN g2p_intake_form_submissions s ON s.submission_id::text = f.submission_id::text "
        f"WHERE lower(btrim(f.email)) = :email AND f.internal_record_id::text <> :own "
        "AND s.draft_status = 'FINAL' AND (s.approval_status = 'PENDING' OR "
        "(s.approval_status = 'APPROVED' AND s.register_ingest_process_status NOT IN ('PROCESSED', 'FAILED'))) "
        "ORDER BY s.finalized_at LIMIT 1"
    )


def duplicate_message(email: str, registered_id: str | None, other_reference: str | None) -> str | None:
    # The wording ("Email … is already registered / in submission") is what the
    # push status API maps to DUPLICATE_EMAIL.
    if registered_id:
        return (
            f"Email {email} is already registered as {registered_id}. "
            "Two people cannot share an email: enter this person's own email."
        )
    if other_reference:
        return f"Email {email} is already in submission {other_reference}, which is waiting for a decision."
    return None


async def find_email_owner(email: str, own_record_id: str, session=None) -> tuple[str | None, str | None]:
    """(ID of the active record, reference of another live submission) that
    already holds this email, in any register of REGISTERS. A record without
    an ID yet is reported as "another record".

    Asked on `session` when the caller has one (the submit step does, and
    holds the email's lock on it); otherwise on a connection of its own."""
    params = {"email": normalise(email), "own": own_record_id or ""}
    if not params["email"]:
        return None, None
    if session is not None:
        return await _owner(session, params)
    async with dbengine.get().connect() as conn:
        return await _owner(conn, params)


async def _owner(conn, params: dict) -> tuple[str | None, str | None]:
    names = [name for r in REGISTERS for name in (r.register_table, r.intake_table)]
    present = set((await conn.execute(_TABLES_SQL, {"names": names})).scalars())
    registers = [r for r in REGISTERS if r.register_table in present]
    for register in registers:
        row = (await conn.execute(text(registered_sql(register)), params)).first()
        if row is not None:
            return str(row[0] or "another record"), None
    for register in registers:
        if register.intake_table not in present:
            continue
        reference = (await conn.execute(text(submission_sql(register)), params)).scalar_one_or_none()
        if reference:
            return None, str(reference)
    return None, None
