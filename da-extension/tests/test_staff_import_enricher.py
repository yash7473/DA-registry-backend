"""Staff file import: what the enricher makes of a row (StaffImportFileEnricherService).

The Staff form is read from the repository's own configuration file, so the
rows are checked against the real form; Master Data is replaced by small lists.
Imports openg2p_registry_core, so it runs in the container.
"""

import json
import pathlib
import re
import unittest
from unittest import mock

from openg2p_registry_da_extension.ingestion_pipeline.enricher_services import g2p_staff_enricher_services as m
from openg2p_registry_da_extension.register_domain.services import import_approval_workflow

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "openg2p_registry_da_extension"
SQL = (SRC / "meta_data" / "zz-staff" / "10_staff_register.sql").read_text()
BLOCKS = [json.loads(text) for text in re.findall(r"\$staff\$(.*?)\$staff\$", SQL, re.S)]
SECTIONS = [(schema.get("section-title", ""), schema, False) for schema in BLOCKS[3:]]

LISTS = {
    "PREFIX": {"MR": "Mr", "MRS": "Mrs"},
    "GENDER": {"MALE": "Male", "FEMALE": "Female"},
    "DA_MARITAL_STATUS": {"SINGLE": "Single", "MARRIED": "Married"},
    "STAFF_DEPARTMENT": {"FINANCE_EXECUTIVE_OFFICE": "Finance Executive Office", "OROMIA_BUREAU_OF_AGRICULTURE": "Oromia Bureau of Agriculture",
                         "WOREDA_AGRICULTURE_OFFICE": "Woreda Agriculture Office", "MINISTRY_OF_AGRICULTURE": "Ministry of Agriculture"},
    "STAFF_POSITION": {"MINISTER": "Minister", "EXECUTIVE_OFFICER": "Executive Officer", "BUREAU_HEAD": "Bureau Head",
                       "ZONE_OFFICE_HEAD": "Zone Office Head", "WOREDA_OFFICE_HEAD": "Woreda Office Head", "FTC_HEAD": "FTC Head"},
}


def place(value_id, level, name, parent):
    return {"level_value_id": value_id, "level_id": level, "level_mnemonic": level, "level_value_mnemonic": name, "parent_level_value_id": parent}


GEO = {p["level_value_id"]: p for p in (
    place("ET", "country", "Ethiopia", None),
    place("region-ET04", "region", "Oromia", "ET"),
    place("zone-ET0401", "zone", "Arsi", "region-ET04"),
    place("woreda-ET040101", "woreda", "Asella", "zone-ET0401"),
    place("kebele-ET04010101", "kebele", "Burkitu", "woreda-ET040101"),
    place("region-ET03", "region", "Amhara", "ET"),
    place("zone-ET0301", "zone", "Awi", "region-ET03"),
    place("woreda-ET030101", "woreda", "Asella", "zone-ET0301"),  # the same Woreda name in another Zone
)}

ROW = {
    "Salutation": "Mr", "Name": "Abebe", "Father Name": "Kebede", "Grandfather Name": "Alemu", "Fayda ID": "4123 4567-8901 0001",
    "Gender": "male", "Marital Status": "Married", "Month of Birth (EC)": "4.0", "Year of Birth (EC)": "1985",
    "Phone Number": "911234567", "Email": "Abebe@Example.org", "Department": "Finance Executive Office",
    "Designation": "Executive Officer", "Joining Date": "2015-09-11 00:00:00", "Reports To (Staff ID)": "STAFF-1234567890",
}


def enrich(**changes) -> dict:
    row = {**ROW, **changes}
    with mock.patch.object(m, "load_sections_sync", return_value=SECTIONS), \
            mock.patch.object(m, "list_values", side_effect=lambda attribute: LISTS[attribute]), \
            mock.patch.object(m.master_data_api, "geo_index", return_value=GEO):
        return m.StaffImportFileEnricherService().enrich(row, session=None)


def refused(test: unittest.TestCase, message: str, **changes) -> None:
    with test.assertRaises(ValueError) as ctx:
        enrich(**changes)
    test.assertIn(message, str(ctx.exception))


class RowTests(unittest.TestCase):
    def test_a_row_becomes_a_staff_record(self):
        record = enrich()
        self.assertEqual(
            {k: record[k] for k in ("prefix", "first_name", "middle_name", "last_name", "foundational_id", "gender", "marital_status")},
            {"prefix": "MR", "first_name": "Abebe", "middle_name": "Kebede", "last_name": "Alemu",
             "foundational_id": "4123456789010001", "gender": "MALE", "marital_status": "MARRIED"},
        )
        self.assertEqual((record["department"], record["position"]), ("FINANCE_EXECUTIVE_OFFICE", "EXECUTIVE_OFFICER"))
        self.assertEqual(record["reports_to"], "STAFF-1234567890")
        self.assertEqual(record["source"], "CSV_IMPORT")

    def test_what_a_spreadsheet_does_to_numbers_is_undone(self):
        record = enrich()
        self.assertEqual((record["birth_month_ec"], record["birth_year_ec"]), (4, 1985))
        self.assertEqual(record["mobile_number"], "0911234567")  # the leading 0 a number cell drops
        self.assertEqual(record["joined_date"], "2015-09-11")
        self.assertEqual(record["email"], "abebe@example.org")

    def test_a_value_is_taken_as_its_label_or_its_code_whatever_the_case(self):
        for department, designation in (("finance executive office", "EXECUTIVE OFFICER"), ("FINANCE_EXECUTIVE_OFFICE", "executive_officer")):
            with self.subTest(department=department):
                record = enrich(Department=department, Designation=designation)
                self.assertEqual((record["department"], record["position"]), ("FINANCE_EXECUTIVE_OFFICE", "EXECUTIVE_OFFICER"))

    def test_headers_are_read_whatever_their_case_spaces_or_star(self):
        row = {(" " + k.upper() + " *"): v for k, v in ROW.items()}
        with mock.patch.object(m, "load_sections_sync", return_value=SECTIONS), \
                mock.patch.object(m, "list_values", side_effect=lambda attribute: LISTS[attribute]), \
                mock.patch.object(m.master_data_api, "geo_index", return_value=GEO):
            record = m.StaffImportFileEnricherService().enrich(row, session=None)
        self.assertEqual(record["position"], "EXECUTIVE_OFFICER")

    def test_a_file_with_the_old_position_heading_still_loads(self):
        row = {k: v for k, v in ROW.items() if k != "Designation"}
        row["Position"] = "Executive Officer"
        with mock.patch.object(m, "load_sections_sync", return_value=SECTIONS), \
                mock.patch.object(m, "list_values", side_effect=lambda attribute: LISTS[attribute]), \
                mock.patch.object(m.master_data_api, "geo_index", return_value=GEO):
            self.assertEqual(m.StaffImportFileEnricherService().enrich(row, session=None)["position"], "EXECUTIVE_OFFICER")

    def test_a_column_the_sheet_does_not_have_is_ignored(self):
        self.assertNotIn("specialisation", enrich(Specialisation="Livestock"))


class RefusalTests(unittest.TestCase):
    def test_a_row_without_a_name_or_a_fayda_id_is_refused(self):
        refused(self, "Missing: Name, Fayda ID", **{"Name": "", "Fayda ID": " "})

    def test_a_value_that_is_not_in_a_list_is_refused_with_what_is_allowed(self):
        refused(self, "Designation: 'Chief Wizard' is not in the list. Use one of: Minister, Executive Officer", Designation="Chief Wizard")
        refused(self, "Department: 'Wizardry' is not in the list.", Department="Wizardry")
        refused(self, "Gender: 'x' is not in the list. Use one of: Male, Female.", Gender="x")

    def test_what_the_staff_form_requires_is_required(self):
        refused(self, "Required: Designation and reporting: fill in Department", Department="")
        refused(self, "fill in Reports to (ID)", **{"Reports To (Staff ID)": ""})

    def test_the_minister_needs_no_reports_to(self):
        record = enrich(Department="Ministry of Agriculture", Designation="Minister", **{"Reports To (Staff ID)": ""})
        self.assertIsNone(record["reports_to"])

    def test_a_number_or_a_date_that_is_not_one_is_refused(self):
        refused(self, "Month of Birth (EC): 'April' is not a whole number.", **{"Month of Birth (EC)": "April"})
        refused(self, "Joining Date: 'last year' is not a date.", **{"Joining Date": "last year"})


class WorkLocationTests(unittest.TestCase):
    def test_a_federal_designation_has_no_work_location_even_when_the_row_names_one(self):
        record = enrich(Region="Oromia", Zone="Arsi")
        self.assertIsNone(record["geo_lowest_level_value_id"])
        self.assertIsNone(record["geo_code_hierarchy_json"])
        self.assertEqual((record["region_name"], record["region_code"]), (None, None))

    def test_a_regional_designation_ends_at_the_region(self):
        record = enrich(Department="Oromia Bureau of Agriculture", Designation="Bureau Head", Region="oromia", Zone="Arsi")
        self.assertEqual(record["geo_lowest_level_value_id"], "region-ET04")
        self.assertEqual([e["level_mnemonic"] for e in record["geo_code_hierarchy_json"]["hierarchy"]], ["country", "region"])
        self.assertEqual((record["region_name"], record["zone_name"]), ("Oromia", None))
        self.assertEqual((record["region_code"], record["zone_code"]), ("ET04", None))

    def test_a_woreda_designation_ends_at_the_woreda_of_its_own_zone(self):
        record = enrich(Department="Woreda Agriculture Office", Designation="Woreda Office Head", Region="Amhara", Zone="Awi", Woreda="Asella", Kebele="Burkitu")
        self.assertEqual(record["geo_lowest_level_value_id"], "woreda-ET030101")
        self.assertEqual((record["region_name"], record["zone_name"], record["woreda_name"], record["kebele_name"]), ("Amhara", "Awi", "Asella", None))

    def test_a_kebele_designation_goes_down_to_the_kebele(self):
        record = enrich(Department="Woreda Agriculture Office", Designation="FTC Head", Region="Oromia", Zone="Arsi", Woreda="Asella", Kebele="Burkitu")
        self.assertEqual(record["geo_lowest_level_value_id"], "kebele-ET04010101")
        self.assertEqual(record["kebele_code"], "ET04010101")

    def test_the_columns_a_designation_needs_must_be_filled(self):
        refused(self, "Missing: Region", Department="Oromia Bureau of Agriculture", Designation="Bureau Head")
        refused(self, "Missing: Zone, Woreda", Department="Woreda Agriculture Office", Designation="Woreda Office Head", Region="Oromia")

    def test_a_place_that_is_not_there_is_named(self):
        refused(self, "Region 'Atlantis' was not found.", Department="Oromia Bureau of Agriculture", Designation="Bureau Head", Region="Atlantis")
        refused(self, "Woreda 'Asella' was not found in Amhara / Awi" if False else "Zone 'Arsi' was not found in Amhara.",
                Department="Woreda Agriculture Office", Designation="Zone Office Head", Region="Amhara", Zone="Arsi")


class ApprovalTests(unittest.TestCase):
    def test_an_imported_staff_member_is_sent_for_approval_like_an_imported_da(self):
        self.assertEqual(import_approval_workflow.REGISTERS, {"DA", "Staff"})

    def test_the_list_of_registers_is_fixed_where_it_is_read(self):
        # Not added by another module when it is imported: the workflow module alone states it, and it cannot change.
        import inspect
        import sys

        self.assertIsInstance(import_approval_workflow.REGISTERS, frozenset)
        fresh = dict(sys.modules)
        staff_module = "openg2p_registry_da_extension.register_domain.services.g2p_register_domain_service_staff"
        self.assertNotIn("import_approval_workflow", inspect.getsource(sys.modules.get(staff_module) or __import__(staff_module, fromlist=["x"])))
        self.assertEqual(set(sys.modules) - set(fresh), set())


if __name__ == "__main__":
    unittest.main()
