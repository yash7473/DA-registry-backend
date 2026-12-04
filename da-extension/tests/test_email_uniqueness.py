"""One email, one person, across the DA and the Staff registers
(email_uniqueness, and _check_email_unique of both domain services). The
database is replaced by a connection that answers from a list, so this runs
without a database; the SQL itself is run on the local stack.

Imports openg2p_registry_core, so it runs in the container, not on a bare host.
"""

import asyncio
import unittest
from unittest import mock

from openg2p_registry_core.errors import G2PRegistryException
from openg2p_registry_da_extension import email_uniqueness as eu
from openg2p_registry_da_extension import startup_migration as sm
from openg2p_registry_da_extension.register_domain.services import g2p_register_domain_service_da as da_module
from openg2p_registry_da_extension.register_domain.services import g2p_register_domain_service_staff as staff_module
from openg2p_registry_da_extension.register_domain.services.push_status import exception_type

DA, STAFF = eu.REGISTERS
SERVICES = (
    ("DA", da_module.G2PRegisterDomainServiceDA),
    ("Staff", staff_module.G2PRegisterDomainServiceStaff),
)


def check(service, record: dict, owner: tuple):
    lookup = mock.AsyncMock(return_value=owner)
    with mock.patch.object(eu, "find_email_owner", lookup):
        asyncio.run(service._check_email_unique(record))
    return lookup


class TestBothServicesRefuseATakenEmail(unittest.TestCase):
    def test_a_free_email_passes(self):
        for name, service in SERVICES:
            with self.subTest(register=name):
                lookup = check(service, {"email": "a@example.org", "internal_record_id": ""}, (None, None))
                lookup.assert_awaited_once_with("a@example.org", "")

    def test_an_email_of_an_active_record_is_refused_whichever_register_holds_it(self):
        for name, service in SERVICES:
            for holder in ("DA-6170653590", "STAFF-1234567890"):
                with self.subTest(register=name, holder=holder):
                    with self.assertRaises(G2PRegistryException) as raised:
                        check(service, {"email": "a@example.org"}, (holder, None))
                    self.assertIn(f"Email a@example.org is already registered as {holder}", str(raised.exception.message))

    def test_an_email_of_a_submission_waiting_for_approval_is_refused(self):
        for name, service in SERVICES:
            with self.subTest(register=name):
                with self.assertRaises(G2PRegistryException) as raised:
                    check(service, {"email": "a@example.org"}, (None, "2026DEC04-13332-6706"))
                self.assertIn("already in submission 2026DEC04-13332-6706", str(raised.exception.message))

    def test_the_record_itself_is_left_out_of_the_lookup(self):
        for name, service in SERVICES:
            with self.subTest(register=name):
                lookup = check(service, {"email": "a@example.org", "internal_record_id": "0cafd44c"}, (None, None))
                lookup.assert_awaited_once_with("a@example.org", "0cafd44c")

    def test_a_section_without_an_email_skips_the_lookup(self):
        for name, service in SERVICES:
            for record in ({"mobile_number": "0913919921"}, {"email": None}, {"email": ""}):
                with self.subTest(register=name, record=record):
                    check(service, record, ("DA-1", None)).assert_not_awaited()

    def test_both_services_run_the_check_on_every_save(self):
        # validate_domain_attributes is the one way in for the form, a file, the push and a change request.
        import inspect

        for name, service in SERVICES:
            with self.subTest(register=name):
                self.assertIn("await self._check_email_unique(record)", inspect.getsource(service.validate_domain_attributes))


class TestTheEmailIsAskedAgainAtSubmit(unittest.TestCase):
    """A draft does not hold its email, so the form is checked again when it is sent for approval."""

    @staticmethod
    def submit(record, owner):
        from openg2p_registry_da_extension.register_domain.services.required_fields_mixin import RequiredFieldsMixin

        lookup = mock.AsyncMock(return_value=owner)
        with mock.patch.object(eu, "find_email_owner", lookup):
            asyncio.run(RequiredFieldsMixin._check_email_at_submit(record))
        return lookup

    def test_a_free_email_is_submitted(self):
        lookup = self.submit({"email": "a@example.org", "internal_record_id": "0cafd44c"}, (None, None))
        lookup.assert_awaited_once_with("a@example.org", "0cafd44c", None)

    def test_an_email_another_form_was_submitted_with_stops_the_submit(self):
        with self.assertRaises(G2PRegistryException) as raised:
            self.submit({"email": "a@example.org", "internal_record_id": "0cafd44c"}, (None, "REF-1"))
        message = str(raised.exception.message)
        self.assertTrue(message.startswith("Cannot submit for approval. Email a@example.org is already in submission REF-1"))

    def test_an_email_registered_meanwhile_stops_the_submit(self):
        with self.assertRaises(G2PRegistryException) as raised:
            self.submit({"email": "a@example.org"}, ("STAFF-1", None))
        self.assertIn("is already registered as STAFF-1", str(raised.exception.message))

    def test_submits_of_one_email_take_turns(self):
        # The lock is taken on the submit's own transaction, before the email is looked up.
        from openg2p_registry_da_extension.register_domain.services.required_fields_mixin import RequiredFieldsMixin

        order = []
        session = mock.Mock()
        session.execute = mock.AsyncMock(side_effect=lambda statement, params: order.append((str(statement), params)))
        lookup = mock.AsyncMock(side_effect=lambda *_: order.append("lookup") or (None, None))
        with mock.patch.object(eu, "find_email_owner", lookup):
            asyncio.run(RequiredFieldsMixin._check_email_at_submit({"email": " A@Example.org "}, session))
        self.assertEqual(order, [(eu.SUBMIT_LOCK_SQL, {"email": "a@example.org"}), "lookup"])
        lookup.assert_awaited_once_with(" A@Example.org ", "", session)  # asked on the submit's own session
        self.assertIn("pg_advisory_xact_lock", eu.SUBMIT_LOCK_SQL)  # released when the submit is committed

    def test_a_form_without_an_email_is_not_looked_up(self):
        self.submit({"first_name": "Abebe"}, ("DA-1", None)).assert_not_awaited()

    def test_the_submit_step_runs_the_check_before_the_platform_takes_the_form(self):
        import inspect

        from openg2p_registry_da_extension.register_domain.services.required_fields_mixin import RequiredFieldsMixin

        source = inspect.getsource(RequiredFieldsMixin.finalize_submission_with_session)
        self.assertLess(source.index("_check_email_at_submit(parent, session)"), source.index("super().finalize_submission_with_session"))


class Conn:
    """Answers the three kinds of query of find_email_owner and keeps them."""

    def __init__(self, tables, registered=None, submissions=None):
        self.tables, self.registered, self.submissions = tables, registered or {}, submissions or {}
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def execute(self, statement, params):
        sql = str(statement)
        self.calls.append((sql, params))
        result = mock.Mock()
        if "information_schema.tables" in sql:
            result.scalars.return_value = [t for t in params["names"] if t in self.tables]
            return result
        for register in eu.REGISTERS:
            if f'"{register.register_table}"' in sql:
                found = self.registered.get(register.register_table)
                result.first.return_value = None if found is None else (found,)
                return result
            if f'"{register.intake_table}"' in sql:
                result.scalar_one_or_none.return_value = self.submissions.get(register.intake_table)
                return result
        raise AssertionError(f"unexpected query: {sql}")


ALL_TABLES = {DA.register_table, DA.intake_table, STAFF.register_table, STAFF.intake_table}


def find(conn, email="a@example.org", own=""):
    engine = mock.Mock()
    engine.connect.return_value = conn
    with mock.patch.object(eu, "dbengine") as dbengine:
        dbengine.get.return_value = engine
        return asyncio.run(eu.find_email_owner(email, own))


class TestWhoHoldsAnEmail(unittest.TestCase):
    def test_no_one_holds_it(self):
        conn = Conn(ALL_TABLES)
        self.assertEqual(find(conn), (None, None))
        # both registers and both intake tables were asked
        asked = " ".join(sql for sql, _ in conn.calls)
        for table in ALL_TABLES:
            self.assertIn(f'"{table}"', asked)

    def test_an_active_da_holds_it(self):
        self.assertEqual(find(Conn(ALL_TABLES, registered={DA.register_table: "DA-1"})), ("DA-1", None))

    def test_an_active_staff_member_holds_it(self):
        self.assertEqual(find(Conn(ALL_TABLES, registered={STAFF.register_table: "STAFF-1"})), ("STAFF-1", None))

    def test_a_submission_of_either_register_holds_it(self):
        for table in (DA.intake_table, STAFF.intake_table):
            with self.subTest(table=table):
                self.assertEqual(find(Conn(ALL_TABLES, submissions={table: "REF-1"})), (None, "REF-1"))

    def test_a_registered_record_is_reported_before_a_submission(self):
        conn = Conn(ALL_TABLES, registered={STAFF.register_table: "STAFF-1"}, submissions={DA.intake_table: "REF-1"})
        self.assertEqual(find(conn), ("STAFF-1", None))

    def test_a_record_without_an_id_yet_is_still_a_holder(self):
        self.assertEqual(find(Conn(ALL_TABLES, registered={DA.register_table: ""})), ("another record", None))

    def test_the_email_is_compared_trimmed_and_in_lower_case_and_the_own_record_is_passed(self):
        conn = Conn(ALL_TABLES)
        find(conn, email="  Abc.Def@Example.ORG ", own="0cafd44c")
        for sql, params in conn.calls[1:]:
            self.assertEqual(params, {"email": "abc.def@example.org", "own": "0cafd44c"})

    def test_a_caller_with_a_session_is_answered_on_it_and_no_other_connection_is_opened(self):
        conn = Conn(ALL_TABLES, registered={DA.register_table: "DA-1"})
        with mock.patch.object(eu, "dbengine") as dbengine:
            self.assertEqual(asyncio.run(eu.find_email_owner("a@example.org", "", conn)), ("DA-1", None))
        dbengine.get.assert_not_called()

    def test_a_blank_email_asks_nothing(self):
        for email in (None, "", "   "):
            conn = Conn(ALL_TABLES)
            self.assertEqual(find(conn, email=email), (None, None))
            self.assertEqual(conn.calls, [])

    def test_a_register_whose_tables_do_not_exist_is_left_out(self):
        conn = Conn({DA.register_table, DA.intake_table})
        self.assertEqual(find(conn), (None, None))
        self.assertFalse([sql for sql, _ in conn.calls if "staffs" in sql and "information_schema" not in sql])


class TestTheQueries(unittest.TestCase):
    def test_only_an_active_record_other_than_this_one_holds_an_email(self):
        for register in eu.REGISTERS:
            sql = eu.registered_sql(register)
            self.assertIn(f'"{register.register_table}"', sql)
            self.assertIn("\"record_status\" = 'ACTIVE'", sql)
            self.assertIn('"internal_record_id"::text <> :own', sql)
            self.assertIn('lower(btrim("email")) = :email', sql)

    def test_a_draft_or_a_rejected_submission_does_not_hold_an_email(self):
        for register in eu.REGISTERS:
            sql = eu.submission_sql(register)
            self.assertIn(f'"{register.intake_table}"', sql)
            self.assertIn("s.draft_status = 'FINAL'", sql)
            self.assertIn("s.approval_status = 'PENDING'", sql)
            self.assertIn("s.approval_status = 'APPROVED' AND s.register_ingest_process_status NOT IN", sql)
            self.assertNotIn("REJECTED", sql)
            self.assertIn("f.internal_record_id::text <> :own", sql)

    def test_the_rule_covers_the_da_and_the_staff_registers(self):
        self.assertEqual(
            [(r.register_table, r.intake_table) for r in eu.REGISTERS],
            [("g2p_register_das", "g2p_intake_form_das"), ("g2p_register_staffs", "g2p_intake_form_staffs")],
        )


class TestMessagesAndPushStatus(unittest.TestCase):
    def test_messages(self):
        self.assertIsNone(eu.duplicate_message("a@example.org", None, None))
        self.assertIn("is already registered as STAFF-1", eu.duplicate_message("a@example.org", "STAFF-1", None))
        self.assertIn("is already in submission REF", eu.duplicate_message("a@example.org", None, "REF"))

    def test_an_email_reason_is_a_duplicate_email_and_a_fayda_reason_stays_a_duplicate_identity(self):
        self.assertEqual(exception_type(eu.duplicate_message("a@example.org", "DA-1", None)), "DUPLICATE_EMAIL")
        self.assertEqual(exception_type(eu.duplicate_message("a@example.org", None, "REF")), "DUPLICATE_EMAIL")
        # wrapped by the pipeline
        self.assertEqual(
            exception_type("Validation failed: Email a@example.org is already registered as DA-1. Two people ..."),
            "DUPLICATE_EMAIL",
        )
        self.assertEqual(exception_type("Fayda ID 1 is already registered as DA-1."), "DUPLICATE_IDENTITY")
        self.assertEqual(exception_type("Fayda ID 1 is already in submission REF, which is waiting"), "DUPLICATE_IDENTITY")


class PlanConn:
    def __init__(self, shared):
        self.shared, self.asked = shared, []

    async def execute(self, statement, *_):
        sql = str(statement)
        self.asked.append(sql)
        result = mock.Mock()
        table = next((r.register_table for r in eu.REGISTERS if f'"{r.register_table}"' in sql), None)
        result.scalar_one.return_value = self.shared.get(table, 0)
        result.scalars.return_value.all.return_value = []
        return result


def plan(catalog, shared=None):
    conn = PlanConn(shared or {})
    with mock.patch.object(sm, "read_catalog", mock.AsyncMock(return_value=catalog)), mock.patch.object(
        sm, "pending_ddl", return_value=[]
    ):
        return asyncio.run(sm._plan(conn)), conn


def catalog(tables, indexes=()):
    return {"columns": {t: {"email": None} for t in tables}, "indexes": {sm.FAYDA_INDEX, *indexes}, "triggers": set()}


class TestTheUniqueIndex(unittest.TestCase):
    BOTH = [DA.register_table, STAFF.register_table]

    def test_the_index_is_on_the_active_records_emails_without_regard_to_case(self):
        ddl = sm.email_index_ddl(DA)
        self.assertIn('CREATE UNIQUE INDEX IF NOT EXISTS "ux_g2p_register_das_email_active"', ddl)
        self.assertIn('((lower(btrim("email"))))', ddl)
        self.assertIn("WHERE record_status = 'ACTIVE' AND email IS NOT NULL AND btrim(email) <> ''", ddl)

    def test_each_register_gets_its_index(self):
        statements, _ = plan(catalog(self.BOTH))
        self.assertEqual(statements, [sm.email_index_ddl(DA), sm.email_index_ddl(STAFF)])

    def test_an_index_that_exists_is_not_planned_again(self):
        statements, _ = plan(catalog(self.BOTH, indexes=[DA.index, STAFF.index]))
        self.assertEqual(statements, [])

    def test_a_register_whose_table_does_not_exist_is_left_alone(self):
        statements, _ = plan(catalog([DA.register_table]))
        self.assertEqual(statements, [sm.email_index_ddl(DA)])

    def test_shared_emails_leave_the_index_out_and_do_not_stop_startup(self):
        with self.assertLogs(sm._logger, "WARNING") as logs:
            statements, _ = plan(catalog(self.BOTH), shared={DA.register_table: 3})
        self.assertEqual(statements, [sm.email_index_ddl(STAFF)])
        self.assertIn("3 emails are shared", logs.output[0])
        self.assertNotIn("@", logs.output[0])  # the emails themselves are not logged


if __name__ == "__main__":
    unittest.main()
