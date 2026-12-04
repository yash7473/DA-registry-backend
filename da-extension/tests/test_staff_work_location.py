"""The Work location of a staff member follows the designation, on every way in:
a save of the form, a change request and the form when it is sent for approval.

The sections are the ones the Staff register is seeded with
(meta_data/zz-staff/10_staff_register.sql), so the rule checked is the real
one: "oan-location-depth" on the Work location's widget.

Imports openg2p_registry_core, so it runs in the container, not on a bare host.
"""

import asyncio
import inspect
import json
import pathlib
import re
import unittest
from unittest import mock

from openg2p_registry_core.errors import G2PRegistryException
from openg2p_registry_da_extension.register_domain.services import g2p_register_domain_service_staff as staff
from openg2p_registry_da_extension.register_domain.services import location_depth, required_fields
from openg2p_registry_da_extension.register_domain.services.change_target import change_target
from openg2p_registry_da_extension.register_domain.services.required_fields_mixin import RequiredFieldsMixin

Service = staff.G2PRegisterDomainServiceStaff
REG = staff.STAFF_REGISTER_ID

SQL = (pathlib.Path(staff.__file__).resolve().parents[2] / "meta_data" / "zz-staff" / "10_staff_register.sql").read_text()
BLOCKS = [json.loads(text) for text in re.findall(r"\$staff\$(.*?)\$staff\$", SQL, re.S)]
RECORD, IDENTITY, CONTACT, SERVICE, LOCATION = BLOCKS[3:]
SECTIONS = [
    ("Personal details", IDENTITY, False), ("Contact details", CONTACT, False),
    ("Designation and reporting", SERVICE, False), ("Work location", LOCATION, False),
]
RULE = location_depth.find_rule(SECTIONS)


def entry(level: str, value_id: str, name: str) -> dict:
    return {"level": level, "level_id": "level-" + level, "level_mnemonic": level, "level_value_id": value_id,
            "level_value_mnemonic": name}


COUNTRY = entry("country", "country-ET", "Ethiopia")
REGION = entry("region", "region-ET01", "Tigray")
ZONE = entry("zone", "zone-ET0101", "North Western")
WOREDA = entry("woreda", "woreda-ET010108", "Shire Endaslasie town")
KEBELE = entry("kebele", "kebele-ET01010805", "Lekatit")


def chain(*entries) -> dict:
    return {"hierarchy": list(entries), "lowest_level_value_id": entries[-1]["level_value_id"]}


def location(*entries) -> dict:
    return {"geo_lowest_level_value_id": entries[-1]["level_value_id"], "geo_code_hierarchy_json": chain(*entries)}


IN_REGION = location(COUNTRY, REGION)
IN_KEBELE = location(COUNTRY, REGION, ZONE, WOREDA, KEBELE)
EMPTY = {"geo_lowest_level_value_id": None, "geo_code_hierarchy_json": None}


def validate(record: dict, stored: dict | None = None, target: str | None = None) -> dict:
    """Every check of the service on one record; `stored` is what the register
    or the intake form holds for the record, `target` the record a change
    request is for."""
    asked = []

    async def stored_values(record_id, fields):
        asked.append((record_id, fields))
        return {f: stored[f] for f in fields if f in stored} if stored else {}

    required_fields.set_sections_for_tests(REG, SECTIONS)
    token = change_target.set(target)
    try:
        free = mock.AsyncMock(return_value=(None, "ACTIVE"))
        with mock.patch.object(staff, "stored_values", stored_values), mock.patch.object(staff, "find_staff", free):
            asyncio.run(Service.validate_domain_attributes(Service.__new__(Service), [record]))
    finally:
        change_target.reset(token)
        required_fields.set_sections_for_tests(REG, None)
    record["_asked"] = asked
    return record


class TheSeededRuleTests(unittest.TestCase):
    def test_the_staff_form_states_a_level_for_each_designation(self):
        self.assertEqual(location_depth.position_field(RULE), "position")
        self.assertEqual(location_depth.depth_for(RULE, {"position": "MINISTER"}), "none")
        self.assertEqual(location_depth.depth_for(RULE, {"position": "BUREAU_HEAD"}), "region")
        self.assertEqual(location_depth.depth_for(RULE, {"position": "ZONE_OFFICE_HEAD"}), "zone")


class SavingTheWorkLocationAloneTests(unittest.TestCase):
    """Review comment 1: the Work location section does not carry the designation."""

    def test_a_minister_s_empty_work_location_is_saved(self):
        # Before: refused with "Required: Work location: fill in Region, zone, woreda and kebele".
        record = validate({"internal_record_id": "rec-1", **EMPTY}, stored={"position": "MINISTER"})
        self.assertIsNone(record["geo_lowest_level_value_id"])
        self.assertEqual(record["_asked"][0][0], "rec-1")
        self.assertIn("position", record["_asked"][0][1])

    def test_without_a_stored_designation_the_empty_location_is_still_asked_for(self):
        with self.assertRaises(G2PRegistryException) as raised:
            validate({"internal_record_id": "rec-1", **EMPTY}, stored={})
        self.assertIn("Required: Work location", str(raised.exception.message))

    def test_a_bureau_head_s_empty_work_location_is_refused(self):
        with self.assertRaises(G2PRegistryException) as raised:
            validate({"internal_record_id": "rec-1", **EMPTY}, stored={"position": "BUREAU_HEAD"})
        self.assertIn("Required: Work location", str(raised.exception.message))

    def test_a_location_typed_for_a_minister_is_emptied(self):
        record = validate({"internal_record_id": "rec-1", **IN_REGION}, stored={"position": "MINISTER"})
        self.assertIsNone(record["geo_lowest_level_value_id"])
        self.assertIsNone(record["geo_code_hierarchy_json"])
        self.assertIsNone(record["region_name"])

    def test_a_kebele_under_a_bureau_head_is_cut_back_to_the_region(self):
        record = validate({"internal_record_id": "rec-1", **IN_KEBELE}, stored={"position": "BUREAU_HEAD"})
        self.assertEqual(record["geo_lowest_level_value_id"], "region-ET01")
        self.assertEqual([e["level"] for e in record["geo_code_hierarchy_json"]["hierarchy"]], ["country", "region"])
        self.assertEqual((record["region_name"], record["zone_name"], record["kebele_name"]), ("Tigray", None, None))
        self.assertEqual((record["region_code"], record["kebele_code"]), ("ET01", None))

    def test_a_region_under_a_zone_office_head_is_refused_with_the_level_to_choose(self):
        with self.assertRaises(G2PRegistryException) as raised:
            validate({"internal_record_id": "rec-1", **IN_REGION}, stored={"position": "ZONE_OFFICE_HEAD"})
        self.assertIn("Work location: choose the", str(raised.exception.message))

    def test_the_designation_the_record_carries_wins_over_the_stored_one(self):
        record = validate({"internal_record_id": "rec-1", "position": "MINISTER", "department": "X", **IN_REGION},
                          stored={"position": "BUREAU_HEAD"})
        self.assertIsNone(record["geo_lowest_level_value_id"])

    def test_a_change_request_reads_the_record_it_is_for(self):
        record = validate(dict(EMPTY), stored={"position": "MINISTER"}, target="rec-of-the-change")
        self.assertEqual(record["_asked"][0][0], "rec-of-the-change")

    def test_a_record_with_no_id_and_no_change_request_reads_nothing(self):
        record = validate({"mobile_number": "0911223344"})
        self.assertEqual(record["_asked"], [])

    def test_the_names_next_to_the_location_follow_it(self):
        record = validate({"internal_record_id": "rec-1", **IN_REGION}, stored={"position": "BUREAU_HEAD"})
        self.assertEqual((record["region_name"], record["region_code"], record["zone_name"]), ("Tigray", "ET01", None))


class AfterAChangeRequestTests(unittest.TestCase):
    """Review comment 2: a change request that carries only the designation."""

    def fit(self, **record) -> dict:
        row = {name: None for name in staff.FLAT_GEO_COLUMNS}
        row.update({"internal_record_id": "rec-1", "reports_to": None, **EMPTY, **record})
        return Service.fitted_to_designation(row, SECTIONS)

    def test_a_bureau_head_made_minister_loses_the_work_location(self):
        # Before: the change was approved and the Region stayed on the Minister's record.
        changes = self.fit(position="MINISTER", region_name="Tigray", region_code="ET01", **IN_REGION)
        self.assertEqual(changes["geo_lowest_level_value_id"], None)
        self.assertEqual(changes["geo_code_hierarchy_json"], None)
        self.assertEqual((changes["region_name"], changes["region_code"]), (None, None))

    def test_a_minister_keeps_no_one_to_report_to(self):
        changes = self.fit(position="MINISTER", reports_to="STAFF-1234567890")
        self.assertEqual(changes, {"reports_to": None})

    def test_a_kebele_under_a_new_zone_office_head_is_cut_back_to_the_zone(self):
        changes = self.fit(position="ZONE_OFFICE_HEAD", reports_to="STAFF-1", region_name="Tigray", zone_name="North Western",
                           woreda_name="Shire Endaslasie town", kebele_name="Lekatit", **IN_KEBELE)
        self.assertEqual(changes["geo_lowest_level_value_id"], "zone-ET0101")
        self.assertEqual([e["level"] for e in changes["geo_code_hierarchy_json"]["hierarchy"]], ["country", "region", "zone"])
        self.assertEqual((changes["woreda_name"], changes["kebele_name"]), (None, None))
        self.assertNotIn("region_name", changes)  # unchanged

    def test_a_record_that_fits_is_left_alone(self):
        self.assertEqual(self.fit(position="BUREAU_HEAD", reports_to="STAFF-1", region_name="Tigray", region_code="ET01", **IN_REGION), {})
        self.assertEqual(self.fit(position="MINISTER"), {})

    def test_a_location_above_the_level_is_left_for_the_next_edit(self):
        changes = self.fit(position="ZONE_OFFICE_HEAD", reports_to="STAFF-1", region_name="Tigray", region_code="ET01", **IN_REGION)
        self.assertEqual(changes, {})

    def test_a_chain_stored_as_text_is_read_too(self):
        changes = self.fit(position="MINISTER", geo_lowest_level_value_id="region-ET01",
                           geo_code_hierarchy_json=json.dumps(chain(COUNTRY, REGION)), region_name="Tigray")
        self.assertIsNone(changes["geo_lowest_level_value_id"])

    def test_missing_names_of_a_location_that_fits_are_filled(self):
        changes = self.fit(position="BUREAU_HEAD", reports_to="STAFF-1", **IN_REGION)
        self.assertEqual((changes["region_name"], changes["region_code"]), ("Tigray", "ET01"))
        self.assertNotIn("geo_lowest_level_value_id", changes)

    def test_the_change_is_written_to_the_staff_register_after_the_platform_s_own_step(self):
        row = {name: None for name in staff.FLAT_GEO_COLUMNS}
        row.update({"internal_record_id": "rec-1", "position": "MINISTER", "reports_to": "STAFF-1", "region_name": "Tigray", **IN_REGION})
        statements = []

        async def execute(statement, params):
            statements.append((str(statement), params))
            result = mock.Mock()
            result.mappings.return_value.first.return_value = row
            return result

        session = mock.Mock(execute=execute)
        required_fields.set_sections_for_tests(REG, SECTIONS)
        try:
            with mock.patch.object(staff.G2PRegisterDomainService, "post_approve", new=mock.AsyncMock()) as platform:
                asyncio.run(Service.__new__(Service).post_approve(mock.Mock(internal_record_id="rec-1"), session))
        finally:
            required_fields.set_sections_for_tests(REG, None)
        platform.assert_awaited_once()
        update, params = statements[-1]
        self.assertTrue(update.startswith('UPDATE "public"."g2p_register_staffs" SET'))
        self.assertIn('"geo_code_hierarchy_json" = CAST(:geo_code_hierarchy_json AS jsonb)', update)
        self.assertEqual((params["geo_lowest_level_value_id"], params["geo_code_hierarchy_json"], params["reports_to"]), (None, None, None))
        self.assertEqual(params["id"], "rec-1")

    def test_nothing_is_written_when_the_record_fits(self):
        row = {name: None for name in staff.FLAT_GEO_COLUMNS}
        row.update({"internal_record_id": "rec-1", "position": "MINISTER", "reports_to": None, **EMPTY})
        statements = []

        async def execute(statement, params):
            statements.append(str(statement))
            result = mock.Mock()
            result.mappings.return_value.first.return_value = row
            return result

        required_fields.set_sections_for_tests(REG, SECTIONS)
        try:
            with mock.patch.object(staff.G2PRegisterDomainService, "post_approve", new=mock.AsyncMock()):
                asyncio.run(Service.__new__(Service).post_approve(mock.Mock(internal_record_id="rec-1"), mock.Mock(execute=execute)))
        finally:
            required_fields.set_sections_for_tests(REG, None)
        self.assertEqual(len(statements), 1)  # the read only


class TheIntakeGuardTests(unittest.TestCase):
    """The guard in front of the platform's intake service acts on the form's
    own register, not always on the DA register."""

    class Guard(RequiredFieldsMixin):
        def __init__(self):
            self.resolved = []

        async def _get_submission_or_error(self, submission_id, session):
            return mock.Mock(submission_id=submission_id)

        async def _resolve_intake_form_class(self, register_id, session):
            self.resolved.append(register_id)
            return "intake-class-of-" + register_id

        async def _get_intake_rows(self, intake_class, submission_id, session):
            return self.rows

    def row(self, **values):
        row = mock.Mock(spec=list(values) + list(staff.FLAT_GEO_COLUMNS))
        for key, value in values.items():
            setattr(row, key, value)
        row.to_dict = None
        return row

    def test_the_parent_record_is_read_from_the_form_s_own_register(self):
        guard = self.Guard()
        guard.rows = {}
        asyncio.run(guard._parent_record("sub-1", None, REG))
        self.assertEqual(guard.resolved, [REG])

    def test_the_stored_location_of_a_staff_form_is_fitted_with_the_staff_rule(self):
        guard = self.Guard()
        stored = self.row(position="MINISTER", **IN_REGION)
        guard.rows = {"rec-1": stored}
        session = mock.Mock(flush=mock.AsyncMock())
        required_fields.set_sections_for_tests(REG, SECTIONS)
        try:
            asyncio.run(guard._fit_stored_location("sub-1", session, REG))
        finally:
            required_fields.set_sections_for_tests(REG, None)
        self.assertEqual(guard.resolved, [REG])
        self.assertIsNone(stored.geo_lowest_level_value_id)
        self.assertIsNone(stored.geo_code_hierarchy_json)
        session.flush.assert_awaited_once()

    def test_a_save_passes_the_form_s_register_on(self):
        source = inspect.getsource(RequiredFieldsMixin.save_intake_form_submission_with_session)
        self.assertIn("self._parent_record(submission_id, session, register_id)", source)
        self.assertIn("section_register_id == form_register", source)
        self.assertNotIn("section_register_id == DA_REGISTER_ID", source)


if __name__ == "__main__":
    unittest.main()
