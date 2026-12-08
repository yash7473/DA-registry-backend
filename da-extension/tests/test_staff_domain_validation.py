"""Staff domain rules (G2PRegisterDomainServiceStaff): formats, date of birth,
required fields, hidden fields, the record name, the tables and the Staff ID.

Imports openg2p_registry_core, so it runs in the container, not on a bare host.
"""

import asyncio
import datetime
import unittest
from unittest import mock

from openg2p_registry_core.errors import G2PRegistryException
from openg2p_registry_da_extension.register_domain.services import g2p_register_domain_service_staff as staff
from openg2p_registry_da_extension.register_domain.services import required_fields
from openg2p_registry_da_extension.register_domain.services import validation_rules as da_rules
from openg2p_registry_da_extension.register_domain.services.g2p_register_domain_service_da import (
    G2PRegisterDomainServiceDA,
)

Service = staff.G2PRegisterDomainServiceStaff
REG = staff.STAFF_REGISTER_ID


def field(name: str, label: str, **more) -> dict:
    return {"widget": "input", "widget-id": name, "widget-label": label, "widget-required": True,
            "widget-data-path": f"{REG}.{name}", **more}


# What the Staff form states: a few required fields, and "Reports to" hidden for the Minister.
SECTIONS = [
    ("Personal details", {"panels": [{"widgets": [field("first_name", "Name"), field("foundational_id", "Fayda ID (FAN)")]}]}, False),
    ("Designation and reporting", {"panels": [{"widgets": [
        field("department", "Department"),
        field("position", "Designation"),
        field("reports_to", "Reports to (ID)", **{"widget-data-options": {"actions": [
            {"action": "hide", "condition": {"field": f"{REG}.position", "value": "MINISTER", "operator": "equals"}}]}}),
    ]}]}, False),
]


# The Staff register as the "Reports to" check sees it: Staff ID -> (record id, status).
REGISTER = {
    "STAFF-1234567890": ("record-of-the-head", "ACTIVE"),
    "STAFF-0000000001": ("record-that-left", "INACTIVE"),
}


async def _find_staff(staff_id: str):
    return REGISTER.get(staff_id)


def validate(record: dict, sections=SECTIONS) -> dict:
    """Run every check the service runs, on one record."""
    required_fields.set_sections_for_tests(REG, sections)
    try:
        # No database here: no one else holds the Fayda ID or the email (test_staff_fayda_uniqueness and
        # test_email_uniqueness have the rules).
        free = mock.AsyncMock(return_value=(None, None))
        with mock.patch.object(staff, "find_staff", _find_staff), mock.patch.object(
            staff, "find_fayda_owner", free
        ), mock.patch.object(staff.email_uniqueness, "find_email_owner", free):
            asyncio.run(Service.validate_domain_attributes(Service.__new__(Service), [record]))
    finally:
        required_fields.set_sections_for_tests(REG, None)
    return record


def refused(test: unittest.TestCase, record: dict, message: str) -> None:
    with test.assertRaises(G2PRegistryException) as ctx:
        validate(record)
    test.assertIn(message, str(ctx.exception))


class FormatTests(unittest.TestCase):
    def test_values_are_cleaned(self):
        record = validate({
            "first_name": "  Abebe ", "foundational_id": "3234 5678-9014 0001", "mobile_number": "0911 22 33 44",
            "email": "A@B.ORG", "address_line_1": "  Bole, Addis Ababa ",
        })
        self.assertEqual(record["first_name"], "Abebe")
        self.assertEqual(record["foundational_id"], "3234567890140001")
        self.assertEqual(record["mobile_number"], "0911223344")
        self.assertEqual(record["email"], "a@b.org")
        self.assertEqual(record["address_line_1"], "Bole, Addis Ababa")

    def test_a_blank_optional_value_is_stored_as_empty(self):
        record = validate({"telegram_number": "  ", "email": "", "address_line_1": " "})
        self.assertEqual((record["telegram_number"], record["email"], record["address_line_1"]), (None, None, None))

    def test_names_take_latin_and_ethiopic_letters(self):
        validate({"first_name": "አበበ", "middle_name": "O'Neil", "last_name": "Wolde-Mariam"})

    def test_rejections_name_the_field(self):
        cases = [
            ({"first_name": "Abc123"}, "Name: use letters"),
            ({"middle_name": "x" * 101}, "Father's name: too long. Enter 100 characters or fewer."),
            ({"foundational_id": "12345"}, "Fayda ID (FAN): enter exactly 16 digits."),
            ({"foundational_id": "556556221254"}, "Fayda ID (FAN): enter exactly 16 digits."),
            ({"foundational_id": "32345678901400012"}, "Fayda ID (FAN): enter exactly 16 digits."),
            ({"mobile_number": "12345"}, "Phone number: enter an Ethiopian phone number"),
            ({"telegram_number": "0011223344"}, "Telegram number: enter an Ethiopian phone number"),
            ({"alternate_number": "abc"}, "Alternate number: enter an Ethiopian phone number"),
            ({"email": "x@y"}, "Email: enter a valid email address"),
            ({"address_line_1": "line one\nline two"}, "Home address: write it on one line"),
            ({"address_line_1": "x" * 101}, "Home address: use 100 characters or fewer (this one has 101)."),
        ]
        for record, message in cases:
            with self.subTest(record=record):
                refused(self, record, message)


class DateTests(unittest.TestCase):
    def test_the_ethiopian_month_and_year_follow_the_date_of_birth(self):
        record = validate({"birth_date": "1992-09-11"})  # 1 Meskerem 1985
        self.assertEqual((record["birth_date"], record["birth_month_ec"], record["birth_year_ec"]), ("1992-09-11", 1, 1985))

    def test_a_date_of_birth_must_be_real_past_and_not_before_1920(self):
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        refused(self, {"birth_date": "not a date"}, "Date of birth: enter a valid date.")
        refused(self, {"birth_date": tomorrow}, "Date of birth: the date is in the future.")
        refused(self, {"birth_date": "1900-01-01"}, "Date of birth: enter a date in 1920 of the Ethiopian calendar or later.")

    def test_month_and_year_of_birth(self):
        self.assertEqual(validate({"birth_month_ec": "4", "birth_year_ec": "1985"})["birth_month_ec"], 4)
        validate({"birth_year_ec": 1920})
        refused(self, {"birth_year_ec": 1800}, "Year of birth (Ethiopian calendar): enter 1920 or later.")
        refused(self, {"birth_month_ec": 14, "birth_year_ec": 1985}, "Month of birth (Ethiopian calendar): enter a number from 1 to 13.")
        refused(self, {"birth_month_ec": "x"}, "Month of birth (Ethiopian calendar): enter a number from 1 to 13.")
        refused(self, {"birth_year_ec": "x"}, "Year of birth (Ethiopian calendar): enter a 4-digit year.")
        refused(self, {"birth_month_ec": 1, "birth_year_ec": 2100}, "the date is in the future")

    def test_a_joining_date_is_today_or_earlier(self):
        validate({"joined_date": datetime.date.today().isoformat()})
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        refused(self, {"joined_date": tomorrow}, "Joining date: the date is in the future.")


class RequiredTests(unittest.TestCase):
    def test_a_required_field_left_blank_is_refused_for_a_form_someone_fills_in(self):
        refused(self, {"first_name": "", "foundational_id": ""}, "Required: Personal details: fill in Name, Fayda ID (FAN)")
        refused(self, {"department": "", "position": "EXECUTIVE_OFFICER", "reports_to": "STAFF-1234567890"},
                "Required: Designation and reporting: fill in Department")

    def test_only_the_fields_sent_are_checked(self):
        # The form saves one section at a time; the rest is checked when it is sent for approval.
        validate({"mobile_number": "0911223344"})

    def test_a_record_from_another_system_is_not_checked_for_required_fields(self):
        validate({"first_name": "", "source": "CSV_IMPORT"})
        refused(self, {"first_name": "", "source": "WEB_INTAKE"}, "Required: Personal details: fill in Name")

    def test_reports_to_is_required_except_for_the_minister(self):
        refused(self, {"department": "MINISTRY_OF_AGRICULTURE", "position": "STATE_MINISTER", "reports_to": ""},
                "Required: Designation and reporting: fill in Reports to (ID)")
        validate({"department": "MINISTRY_OF_AGRICULTURE", "position": "MINISTER", "reports_to": ""})

    def test_a_hidden_field_keeps_no_value(self):
        record = validate({"department": "MINISTRY_OF_AGRICULTURE", "position": "MINISTER", "reports_to": "STAFF-1234567890"})
        self.assertIsNone(record["reports_to"])
        kept = validate({"department": "FINANCE_EXECUTIVE_OFFICE", "position": "EXECUTIVE_OFFICER", "reports_to": "STAFF-1234567890"})
        self.assertEqual(kept["reports_to"], "STAFF-1234567890")

    def test_a_blank_source_is_left_to_the_column_default(self):
        self.assertNotIn("source", validate({"source": " "}))


class ReportsToTests(unittest.TestCase):
    PERSON = {"department": "FINANCE_EXECUTIVE_OFFICE", "position": "EXECUTIVE_OFFICER"}

    def test_a_staff_member_of_the_register_is_accepted(self):
        self.assertEqual(validate({**self.PERSON, "reports_to": "STAFF-1234567890"})["reports_to"], "STAFF-1234567890")

    def test_an_id_no_one_has_is_refused(self):
        refused(self, {**self.PERSON, "reports_to": "STAFF-9999999999"},
                "Reports to: no one in the Staff register has the ID STAFF-9999999999. Choose the person from the list.")

    def test_the_id_of_a_development_agent_is_refused(self):
        # The Staff register only: a DA-ID is no one's Staff ID.
        refused(self, {**self.PERSON, "reports_to": "DA-1234567890"}, "Reports to: no one in the Staff register has the ID DA-1234567890.")

    def test_the_id_must_be_written_as_the_register_has_it(self):
        refused(self, {**self.PERSON, "reports_to": "staff-1234567890"}, "no one in the Staff register has the ID staff-1234567890")

    def test_someone_who_is_no_longer_active_is_refused(self):
        refused(self, {**self.PERSON, "reports_to": "STAFF-0000000001"},
                "Reports to: STAFF-0000000001 is no longer active in the Staff register. Choose another person.")

    def test_a_person_cannot_report_to_themselves(self):
        refused(self, {**self.PERSON, "internal_record_id": "record-of-the-head", "reports_to": "STAFF-1234567890"},
                "Reports to: a person cannot report to themselves.")

    def test_a_file_row_is_checked_too(self):
        refused(self, {**self.PERSON, "source": "CSV_IMPORT", "reports_to": "STAFF-9999999999"}, "no one in the Staff register has the ID")

    def test_a_record_that_does_not_send_the_field_is_not_asked_for_it(self):
        validate({"mobile_number": "0911223344"})

    def test_the_minister_s_hidden_value_is_emptied_and_not_looked_up(self):
        record = validate({"department": "MINISTRY_OF_AGRICULTURE", "position": "MINISTER", "reports_to": "STAFF-9999999999"})
        self.assertIsNone(record["reports_to"])

    def test_the_lookup_reads_the_staff_register_only(self):
        self.assertEqual(staff.REGISTER_TABLE, "g2p_register_staffs")


class RecordNameTests(unittest.TestCase):
    PERSON = {"first_name": "Abebe", "middle_name": "Kebede", "last_name": "Tesfaye", "functional_record_id": "STAFF-1234567890",
              "department": "FINANCE_EXECUTIVE_OFFICE", "position": "EXECUTIVE_OFFICER", "mobile_number": "0911223344"}

    def test_the_record_name_is_the_three_names(self):
        self.assertEqual(Service.construct_record_name(Service.__new__(Service), self.PERSON), "Abebe Kebede Tesfaye")

    def test_the_search_text_holds_the_id_the_names_the_department_and_the_position(self):
        text = Service.construct_search_text(Service.__new__(Service), self.PERSON)
        for part in ("STAFF-1234567890", "Abebe", "Kebede", "Tesfaye", "0911223344", "FINANCE_EXECUTIVE_OFFICE", "EXECUTIVE_OFFICER"):
            self.assertIn(part, text)

    def test_a_missing_value_leaves_no_gap(self):
        self.assertEqual(Service.construct_record_name(Service.__new__(Service), {"first_name": "Abebe", "last_name": " Tesfaye "}), "Abebe Tesfaye")


class StandsOnItsOwnTests(unittest.TestCase):
    """A rule changed for one register does not change for the other."""

    def test_the_service_is_not_a_da_service(self):
        # The platform hands out the first registered instance of a class or of a
        # subclass, so a Staff service that subclassed DA's could be given as DA's.
        self.assertFalse(issubclass(Service, G2PRegisterDomainServiceDA))
        self.assertFalse(issubclass(G2PRegisterDomainServiceDA, Service))

    def test_a_changed_da_rule_does_not_reach_staff(self):
        with mock.patch.object(da_rules, "FAYDA_FAN_PATTERN", r"^[0-9]{12}$"), mock.patch.object(da_rules, "NAME_MAX_LENGTH", 5):
            record = validate({"first_name": "Abebebebe", "foundational_id": "3234567890140001"})
        self.assertEqual(record["foundational_id"], "3234567890140001")

    def test_a_changed_staff_rule_does_not_reach_da(self):
        with mock.patch.object(staff, "NAME_MAX_LENGTH", 5):
            refused(self, {"first_name": "Abebebebe"}, "Name: too long. Enter 5 characters or fewer.")
            record = {"first_name": "Abebebebe"}
            G2PRegisterDomainServiceDA._validate_names(record)
        self.assertEqual(record["first_name"], "Abebebebe")


class TablesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from openg2p_registry_da_extension.register_domain import models, schemas

        cls.models, cls.schemas = models, schemas

    def test_the_register_has_three_tables_of_its_own(self):
        self.assertEqual(self.models.G2PRegisterStaff.__tablename__, "g2p_register_staffs")
        self.assertEqual(self.models.G2PRegisterHistoryStaff.__tablename__, "g2p_register_history_staffs")
        self.assertEqual(self.models.G2PIntakeFormStaff.__tablename__, "g2p_intake_form_staffs")

    def test_the_tables_hold_the_staff_fields_and_not_the_da_ones(self):
        for model in (self.models.G2PRegisterStaff, self.models.G2PRegisterHistoryStaff, self.models.G2PIntakeFormStaff):
            columns = set(model.__table__.columns.keys())
            with self.subTest(model=model.__name__):
                self.assertLessEqual({"department", "position", "reports_to", "joined_date", "mobile_number", "email",
                                      "birth_month_ec", "birth_year_ec", "region_code", "kebele_code", "source"}, columns)
                self.assertFalse({"specialisation", "passout_year", "upstream_reference", "upstream_approved_by"} & columns)

    def test_the_da_tables_did_not_get_the_department(self):
        self.assertNotIn("department", self.models.G2PRegisterDA.__table__.columns.keys())
        self.assertIn("specialisation", self.models.G2PRegisterDA.__table__.columns.keys())

    def test_the_api_schemas_carry_the_department(self):
        for schema in (self.schemas.G2PRegisterSchemaStaff, self.schemas.G2PRegisterHistorySchemaStaff, self.schemas.G2PIntakeFormSchemaStaff):
            with self.subTest(schema=schema.__name__):
                self.assertIn("department", schema.model_fields)
                self.assertIn("address_line_1", schema.model_fields)
                self.assertNotIn("specialisation", schema.model_fields)
        self.assertNotIn("department", self.schemas.G2PRegisterSchemaDA.model_fields)


class StaffIdTests(unittest.TestCase):
    def test_a_staff_id_starts_with_staff_and_a_da_id_with_da(self):
        from openg2p_registry_da_extension.register_domain.id_generator.g2p_id_generator_service import G2PIdGeneratorService

        service = G2PIdGeneratorService.__new__(G2PIdGeneratorService)
        self.assertEqual(service.generate_prefix_suffix(None, "Staff").prefix, "STAFF-")
        self.assertEqual(service.generate_prefix_suffix(None, "Staff").suffix, "")
        self.assertEqual(service.generate_prefix_suffix(None, "DA").prefix, "DA-")


if __name__ == "__main__":
    unittest.main()
