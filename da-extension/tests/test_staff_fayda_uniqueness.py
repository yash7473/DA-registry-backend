"""One staff member per Fayda ID (find_fayda_owner and _check_fayda_unique of the
Staff service), and the unique index that guards it at startup. The database
is replaced, so this runs without one.

Imports openg2p_registry_core, so it runs in the container, not on a bare host.
"""

import asyncio
import inspect
import unittest
from unittest import mock

from openg2p_registry_core.errors import G2PRegistryException
from openg2p_registry_da_extension import startup_migration as sm
from openg2p_registry_da_extension.register_domain.services import g2p_register_domain_service_staff as staff

Service = staff.G2PRegisterDomainServiceStaff


def check(record: dict, owner: tuple):
    lookup = mock.AsyncMock(return_value=owner)
    with mock.patch.object(staff, "find_fayda_owner", lookup):
        asyncio.run(Service._check_fayda_unique(record))
    return lookup


class TheCheckTests(unittest.TestCase):
    def test_a_free_fayda_id_passes(self):
        lookup = check({"foundational_id": "3234567890140001", "internal_record_id": ""}, (None, None))
        lookup.assert_awaited_once_with("3234567890140001", "")

    def test_a_fayda_id_of_an_active_staff_member_is_refused(self):
        with self.assertRaises(G2PRegistryException) as raised:
            check({"foundational_id": "3234567890140001"}, ("STAFF-1234567890", None))
        self.assertIn("Fayda ID 3234567890140001 is already registered as STAFF-1234567890", str(raised.exception.message))

    def test_a_fayda_id_of_a_submission_waiting_for_approval_is_refused(self):
        with self.assertRaises(G2PRegistryException) as raised:
            check({"foundational_id": "3234567890140001"}, (None, "2026DEC08-26855-1079"))
        self.assertIn("already in submission 2026DEC08-26855-1079", str(raised.exception.message))

    def test_the_record_itself_is_left_out_of_the_lookup(self):
        lookup = check({"foundational_id": "3234567890140001", "internal_record_id": "0cafd44c"}, (None, None))
        lookup.assert_awaited_once_with("3234567890140001", "0cafd44c")

    def test_a_section_without_a_fayda_id_skips_the_lookup(self):
        for record in ({"mobile_number": "0911223344"}, {"foundational_id": None}, {"foundational_id": ""}):
            check(record, ("STAFF-1", None)).assert_not_awaited()

    def test_every_save_runs_the_check(self):
        self.assertIn("await self._check_fayda_unique(record)", inspect.getsource(Service.validate_domain_attributes))

    def test_messages(self):
        self.assertIsNone(staff.fayda_duplicate_message("1", None, None))
        # the wording the push status and the exceptions list read as a duplicate identity
        self.assertIn("already registered", staff.fayda_duplicate_message("1", "STAFF-1", None))
        self.assertIn("already in submission", staff.fayda_duplicate_message("1", None, "REF"))


class Conn:
    def __init__(self, registered=None, submission=None):
        self.registered, self.submission, self.calls = registered, submission, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def execute(self, statement, params):
        sql = str(statement)
        self.calls.append((sql, params))
        result = mock.Mock()
        if f'"{staff.REGISTER_TABLE}"' in sql:
            result.first.return_value = None if self.registered is None else (self.registered,)
        else:
            result.scalar_one_or_none.return_value = self.submission
        return result


def find(conn, own=""):
    engine = mock.Mock()
    engine.connect.return_value = conn
    with mock.patch("openg2p_fastapi_common.context.dbengine") as dbengine:
        dbengine.get.return_value = engine
        return asyncio.run(staff.find_fayda_owner("3234567890140001", own))


class WhoHoldsAFaydaIdTests(unittest.TestCase):
    def test_no_one(self):
        conn = Conn()
        self.assertEqual(find(conn), (None, None))
        self.assertEqual(len(conn.calls), 2)  # the register, then the submissions

    def test_an_active_staff_member(self):
        conn = Conn(registered="STAFF-1")
        self.assertEqual(find(conn), ("STAFF-1", None))
        self.assertEqual(len(conn.calls), 1)

    def test_a_submission_waiting_for_approval(self):
        self.assertEqual(find(Conn(submission="REF-1")), (None, "REF-1"))

    def test_the_own_record_is_passed_to_both_queries(self):
        conn = Conn()
        find(conn, own="0cafd44c")
        self.assertEqual([p for _s, p in conn.calls], [{"fid": "3234567890140001", "own": "0cafd44c"}] * 2)

    def test_the_queries_read_the_staff_tables_and_only_live_holders(self):
        self.assertIn('"g2p_register_staffs"', staff._FAYDA_REGISTERED_SQL)
        self.assertIn("\"record_status\" = 'ACTIVE'", staff._FAYDA_REGISTERED_SQL)
        self.assertIn('"internal_record_id"::text <> :own', staff._FAYDA_REGISTERED_SQL)
        self.assertIn('"g2p_intake_form_staffs"', staff._FAYDA_SUBMISSION_SQL)
        self.assertIn("s.draft_status = 'FINAL'", staff._FAYDA_SUBMISSION_SQL)
        self.assertIn("s.approval_status = 'PENDING'", staff._FAYDA_SUBMISSION_SQL)
        self.assertNotIn("g2p_register_das", staff._FAYDA_REGISTERED_SQL + staff._FAYDA_SUBMISSION_SQL)


class PlanConn:
    def __init__(self, duplicates):
        self.duplicates = duplicates

    async def execute(self, statement, *_):
        sql = str(statement)
        result = mock.Mock()
        table = next((t for t in sm.FAYDA_UNIQUE if f'"{t}"' in sql), None)
        result.scalars.return_value.all.return_value = self.duplicates.get(table, [])
        return result


def plan(tables, indexes=(), duplicates=None):
    catalog = {"columns": {t: {"foundational_id": None} for t in tables}, "indexes": set(indexes), "triggers": set()}
    with mock.patch.object(sm, "read_catalog", mock.AsyncMock(return_value=catalog)), mock.patch.object(
        sm, "pending_ddl", return_value=[]
    ):
        return asyncio.run(sm._plan(PlanConn(duplicates or {})))


class TheUniqueIndexTests(unittest.TestCase):
    STAFF_TABLE, STAFF_INDEX = "g2p_register_staffs", "ux_g2p_register_staffs_foundational_id_active"

    def setUp(self):
        saved = dict(sm.FAYDA_UNIQUE)
        self.addCleanup(lambda: (sm.FAYDA_UNIQUE.clear(), sm.FAYDA_UNIQUE.update(saved)))

    def test_the_da_register_is_guarded_from_the_start_and_staff_once_the_app_names_it(self):
        self.assertEqual(sm.FAYDA_UNIQUE, {"g2p_register_das": sm.FAYDA_INDEX})
        sm.unique_fayda_on(self.STAFF_TABLE)
        sm.unique_fayda_on(self.STAFF_TABLE)  # twice changes nothing
        self.assertEqual(sm.FAYDA_UNIQUE, {"g2p_register_das": sm.FAYDA_INDEX, self.STAFF_TABLE: self.STAFF_INDEX})

    def test_the_app_names_the_staff_table_before_the_startup_step(self):
        from openg2p_registry_da_extension import app

        source = inspect.getsource(app.Initializer._migrate_extension_tables)
        self.assertLess(source.index("unique_fayda_on(G2PRegisterStaff.__tablename__)"), source.index("await migrate(dbengine.get())"))

    def test_each_table_gets_its_index_on_active_records(self):
        sm.unique_fayda_on(self.STAFF_TABLE)
        statements = plan(["g2p_register_das", self.STAFF_TABLE])
        self.assertEqual(len(statements), 2)
        self.assertIn(f'CREATE UNIQUE INDEX IF NOT EXISTS "{self.STAFF_INDEX}" ON "public"."{self.STAFF_TABLE}"', statements[1])
        self.assertIn("WHERE record_status = 'ACTIVE' AND foundational_id IS NOT NULL", statements[1])

    def test_an_index_that_exists_is_not_planned_again_and_a_missing_table_is_left_alone(self):
        sm.unique_fayda_on(self.STAFF_TABLE)
        self.assertEqual(plan(["g2p_register_das", self.STAFF_TABLE], indexes=[sm.FAYDA_INDEX, self.STAFF_INDEX]), [])
        self.assertEqual(len(plan(["g2p_register_das"])), 1)

    def test_duplicates_leave_the_index_out_and_do_not_stop_startup(self):
        sm.unique_fayda_on(self.STAFF_TABLE)
        with self.assertLogs(sm._logger, "WARNING") as logs:
            statements = plan(["g2p_register_das", self.STAFF_TABLE], duplicates={self.STAFF_TABLE: ["3234567890140001"]})
        self.assertEqual(len(statements), 1)
        self.assertIn("g2p_register_das", statements[0])
        self.assertIn(f"Not adding the unique Fayda ID index on {self.STAFF_TABLE}", logs.output[0])


if __name__ == "__main__":
    unittest.main()
