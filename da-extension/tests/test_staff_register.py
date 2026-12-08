"""Staff register: its configuration, and that it stands apart from the DA register.

Reads the repository files only (no platform import), so it runs on a bare host.
The rules of the Staff form are in test_staff_domain_validation.py.
"""

import ast
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "da-extension" / "src" / "openg2p_registry_da_extension"
META = SRC / "meta_data"
SQL_FILE = META / "zz-staff" / "10_staff_register.sql"
SQL = SQL_FILE.read_text()

STAFF = "7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a10"
FORM = "7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a11"
DA = "6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3f90"

# The JSON values of the file, in the order they are written: the three list
# schemas of the register, then the five sections.
BLOCKS = [json.loads(text) for text in re.findall(r"\$staff\$(.*?)\$staff\$", SQL, re.S)]
DEDUPLICATE, SEARCH_RESULT, FILTERS = BLOCKS[:3]
RECORD, IDENTITY, CONTACT, SERVICE, LOCATION = BLOCKS[3:]
SECTIONS = {"record": RECORD, "identity": IDENTITY, "contact": CONTACT, "service": SERVICE, "location": LOCATION}

STAFF_FILES = [
    SRC / "register_domain" / "services" / "g2p_register_domain_service_staff.py",
    SRC / "register_domain" / "models" / "staff.py",
    SRC / "register_domain" / "schemas" / "staff.py",
    SRC / "ingestion_pipeline" / "enricher_services" / "g2p_staff_enricher_services.py",
]


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def widgets(section) -> list[dict]:
    return [node for node in walk(section) if "widget-id" in node]


def widget(section, widget_id: str) -> dict:
    return next(w for w in widgets(section) if w["widget-id"] == widget_id)


class FileTests(unittest.TestCase):
    def test_the_file_holds_three_list_schemas_and_five_sections(self):
        self.assertEqual(len(BLOCKS), 8)
        self.assertEqual(
            [s["section-id"] for s in (RECORD, IDENTITY, CONTACT, SERVICE, LOCATION)],
            ["staff_record", "staff_identity", "staff_contact", "staff_service", "staff_location"],
        )

    def test_it_is_in_a_folder_of_its_own_that_runs_after_the_da_overlays(self):
        self.assertEqual([p.name for p in (META / "zz-oan").glob("*staff*")], [])
        folders = sorted(p.name for p in META.iterdir() if p.is_dir())
        self.assertGreater(folders.index("zz-staff"), folders.index("zz-oan"))

    def test_every_statement_can_run_again(self):
        self.assertEqual(SQL.count("INSERT INTO"), SQL.count("ON CONFLICT"))


class StandsOnItsOwnTests(unittest.TestCase):
    """A change to the DA register changes nothing for Staff, and the other way round."""

    def test_the_configuration_reads_nothing_from_the_da_register(self):
        self.assertNotIn(DA[:8], SQL)
        self.assertNotIn("'DA'", SQL)
        self.assertNotIn(" FROM ", SQL.replace("-- ", ""))  # no INSERT ... SELECT from other rows
        self.assertNotIn("da_", " ".join(re.findall(r"'([a-z_0-9]+_section_[0-9]+)'", SQL)))

    def test_department_and_designation_are_lists_of_the_staff_register(self):
        # Marital status is the one list the two registers share: the same five values.
        lists = {node["attribute_id"] for node in walk(BLOCKS) if "attribute_id" in node}
        self.assertEqual(lists, {"GENDER", "PREFIX", "DA_MARITAL_STATUS", "STAFF_DEPARTMENT", "STAFF_POSITION"})
        self.assertEqual(widget(SERVICE, "reports_to")["oan-lookup"]["position_attribute"], "STAFF_POSITION")

    def test_every_field_of_the_form_is_a_field_of_the_staff_register(self):
        paths = []
        for node in walk(SECTIONS):
            path = node.get("widget-data-path")
            paths += list(path.values()) if isinstance(path, dict) else [path] if path else []
            condition = node.get("condition")
            if isinstance(condition, dict) and condition.get("field"):
                paths.append(condition["field"])
        self.assertTrue(paths)
        self.assertEqual([p for p in paths if not p.startswith(STAFF + ".")], [])

    def test_the_staff_code_does_not_use_the_da_code(self):
        # location_depth is not a DA rule: it reads the "oan-location-depth" rule of whichever form it is given.
        da_modules = {
            "g2p_register_domain_service_da", "validation_rules", "da", "position_rights",
            "fayda_uniqueness", "g2p_register_domain_service_qualification", "g2p_register_domain_service_dependent",
            "g2p_da_enricher_services", "code_lists",
        }
        for path in STAFF_FILES:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    module = (node.module or "").rsplit(".", 1)[-1]
                    self.assertNotIn(module, da_modules, f"{path.name} imports {node.module}")
                    self.assertFalse(
                        {alias.name for alias in node.names}
                        & {"G2PDA", "G2PSchemaDA", "G2PRegisterDomainServiceDA", "code_lists", "position_rights"},
                        f"{path.name} imports DA names",
                    )

    def test_the_da_code_and_configuration_do_not_know_the_staff_register(self):
        # The Staff files, the three places a register is announced to the platform, and the
        # one rule that spans both registers: an email belongs to one person (email_uniqueness).
        allowed = {p.resolve() for p in STAFF_FILES} | {
            SQL_FILE.resolve(),
            (META / "zz-staff" / "20_staff_import.sql").resolve(),
            (SRC / "awe_meta_data" / "50_staff_change_request.sql").resolve(),
            (SRC / "templates" / "import_file_to_openg2p_staff.json.j2").resolve(),
            (SRC / "ingestion_pipeline" / "enricher_services" / "__init__.py").resolve(),
            (SRC / "app.py").resolve(),
            (SRC / "email_uniqueness.py").resolve(),
            (SRC / "register_domain" / "id_generator" / "g2p_id_generator_service.py").resolve(),
            *[(SRC / "register_domain" / name / "__init__.py").resolve() for name in ("models", "schemas", "services")],
        }
        marks = re.compile(
            r"registry\.change_request\.staff|g2p_register_staffs|g2p_register_history_staffs|g2p_intake_form_staffs|G2P\w*Staff\b|7a2d3e9f"
            r"|STAFF_(DEPARTMENT|POSITION|MARITAL_STATUS|REGISTER_ID)|zz-staff|staff_\w+_section_\d"
        )
        found = [
            str(path.relative_to(SRC))
            for path in SRC.rglob("*")
            if path.suffix in {".py", ".sql", ".tpl", ".j2"} and path.resolve() not in allowed and marks.search(path.read_text())
        ]
        self.assertEqual(found, [])


class RegisterTests(unittest.TestCase):
    def test_the_register_is_staff_and_gets_an_id(self):
        row = re.search(r"\('%s','Staff','Staff','[^']*',NULL,2,'TRUE','REGISTER'" % STAFF, SQL)
        self.assertIsNotNone(row)

    def test_the_staff_id_is_staff_and_ten_digits(self):
        service = (SRC / "register_domain" / "id_generator" / "g2p_id_generator_service.py").read_text()
        self.assertIn('if mnemonic == "staff":\n            return IdAffix(prefix="STAFF-", suffix="")', service)
        self.assertIn('if mnemonic == "da":\n            return IdAffix(prefix="DA-", suffix="")', service)
        pools = (ROOT / "docker" / "local-dev" / "id-generator.yaml").read_text()
        self.assertRegex(pools, r"\n    staff:\n      id_length: 10\n")
        self.assertRegex(pools, r"\n    da:\n      id_length: 10\n")

    def test_the_list_shows_the_staff_id_first(self):
        first = min(SEARCH_RESULT, key=lambda column: column["order"])
        self.assertEqual((first["field_name"], first["display_label"]), ("functional_record_id", "Staff ID"))
        self.assertEqual(DEDUPLICATE, [{"field_name": "foundational_id", "match_type": "exact", "weight": 1.0}])
        self.assertTrue(FILTERS)

    def test_the_filters_are_the_staff_register_s_own(self):
        by_field = {f["field_name"]: f for f in FILTERS}
        for gone in ("specialisation", "education_level"):  # fields of a development agent
            self.assertNotIn(gone, by_field)
        rule = widget(LOCATION, "staff_geo_hierarchy")["oan-location-depth"]["levels"]
        self.assertEqual({o["value"] for o in by_field["position"]["options_source"]}, set(rule))
        self.assertEqual(by_field["position"]["display_label"], "Designation")
        self.assertEqual(len(by_field["department"]["options_source"]), 73)
        self.assertIn({"label": "Finance Executive Office", "value": "FINANCE_EXECUTIVE_OFFICE"}, by_field["department"]["options_source"])
        self.assertEqual([f["order"] for f in FILTERS], list(range(1, len(FILTERS) + 1)))

    def test_the_list_page_takes_the_label_of_the_register_first(self):
        self.assertIn("'{\"id_staff\": \"Staff ID\"}'", SQL)
        self.assertIn('"functional_record_id_staff": "Staff ID"', SQL)
        page = (ROOT / "ui/staff-ui/overrides/src/app/[locale]/register/[type]/page.tsx").read_text()
        self.assertIn("const own = type ? `${key}_${type}` : '';", page)
        self.assertEqual(page.count("labelOf("), 4)  # the ID column, the ID under the name, each field and its value
        self.assertNotIn("t('id')", page)

    def test_the_list_names_every_designation(self):
        # The list shows the stored code; "<code>_staff" gives it the name of the Staff list.
        names = dict(re.findall(r'"([A-Z_]+)_staff": "([^"]+)"', SQL))
        rule = widget(LOCATION, "staff_geo_hierarchy")["oan-location-depth"]["levels"]
        self.assertEqual(set(names), set(rule))
        self.assertEqual((names["BUREAU_HEAD"], names["EXECUTIVE_OFFICER"], names["FTC_HEAD"]), ("Bureau Head", "Executive Officer", "FTC Head"))
        self.assertEqual(re.findall(r'^ "(?:EXECUTIVE_OFFICER|DEVELOPMENT_AGENT|BUREAU_HEAD)":', SQL, re.M), [])  # no label of a bare code
        page = (ROOT / "ui/staff-ui/overrides/src/app/[locale]/register/[type]/page.tsx").read_text()
        self.assertIn("value: field.value ? labelOf(field.value, field.value, registerType) : '',", page)

    def test_the_default_approvers_are_seeded_once_and_an_environment_s_own_are_kept(self):
        policy = (SRC / "awe_meta_data" / "50_staff_change_request.sql").read_text()
        rules = policy[policy.index('INSERT INTO "public"."approver_rule"'):]
        self.assertIn('AND NOT EXISTS (SELECT 1 FROM "public"."approver_rule" r WHERE r."stage_id" = v."stage_id")', rules)
        self.assertTrue(rules.rstrip().endswith('ON CONFLICT ("id") DO NOTHING;'))
        self.assertNotIn("DO UPDATE", rules)
        self.assertNotIn('"admin"', rules)

    def test_a_change_to_a_staff_member_needs_two_people(self):
        # The two safeguards of the policy are set as well; the separate approvers are what holds today (see the file).
        policy = (SRC / "awe_meta_data" / "50_staff_change_request.sql").read_text()
        row = re.search(r"\('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a40', 'registry\.change_request\.staff'.*?\)", policy).group(0)
        self.assertTrue(row.endswith("'seed', TRUE, TRUE)"), row)
        self.assertIn('"forbid_self_approval"    = v."forbid_self_approval"', policy)  # an older seed is corrected too
        self.assertIn('"forbid_repeat_approvers" = v."forbid_repeat_approvers"', policy)

    def test_the_form_and_the_record_page_list_the_sections_in_order(self):
        form = re.findall(r"\('staff_intake_section_\w+','[^']+','(staff_\w+)',(\d+)\)", SQL)
        self.assertEqual(
            [name for name, _ in sorted(form, key=lambda row: int(row[1]))],
            ["staff_identity_section_01", "staff_contact_section_04", "staff_service_section_02", "staff_location_section_03"],
        )
        page = re.findall(r"\('staff_tab_section_\w+','[^']+','staff_details_tab','(staff_\w+)',(\d+)\)", SQL)
        self.assertEqual(
            [name for name, _ in sorted(page, key=lambda row: int(row[1]))],
            ["staff_record_section_00", "staff_identity_section_01", "staff_contact_section_04",
             "staff_service_section_02", "staff_location_section_03"],
        )
        self.assertIn(f"('{FORM}','{STAFF}','Staff registration','Staff registration',1,'FALSE')", SQL)

    def test_no_text_of_the_form_names_a_development_agent(self):
        text = json.dumps(SECTIONS)
        for phrase in ("Development agent", "development agent", "DA-ID", "DA record"):
            self.assertNotIn(phrase, text)
        self.assertEqual(RECORD["section-title"], "Staff record")


class ApprovalTests(unittest.TestCase):
    """Registering staff: two stages, as a development agent. Changing staff: two
    stages too, where a change to a development agent is applied without one."""

    AWE = SRC / "awe_meta_data"
    POLICY = (AWE / "50_staff_change_request.sql").read_text()

    def test_a_registration_uses_the_two_stage_policy(self):
        self.assertIn(f"'INTAKE_FORM','{STAFF}','{FORM}','','registry.intake_form','registry.intake_form.da'", SQL)
        stages = re.findall(r"\('[^']+', '6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3fc1', (\d), '[^']+', 'any-n', 1, NULL, NULL, '([^']+)'",
                            (self.AWE / "20_approval_stage.sql").read_text())
        self.assertEqual(stages, [("1", "null"), ("2", "null")])  # not skipped; a file import goes the same way

    def test_a_change_to_staff_has_a_policy_of_its_own(self):
        self.assertIn(f"'REGISTER','{STAFF}','','','registry.change_request','registry.change_request.staff'", SQL)
        self.assertNotIn("registry.change_request.da", SQL.split("-- 6. Approval")[1])
        policy = re.findall(r"\('([^']+)', 'registry\.change_request\.staff', 1, '[^']+', NULL::text, 'active', 'registry\.change_request'", self.POLICY)
        self.assertEqual(len(policy), 1)

    def test_its_two_stages_are_not_skipped(self):
        policy_id = re.search(r"\('([^']+)', 'registry\.change_request\.staff'", self.POLICY).group(1)
        stages = re.findall(r"\('([^']+)', '%s', (\d), '([^']+)', 'any-n', 1, NULL, NULL, '([^']+)', 'block'" % policy_id, self.POLICY)
        self.assertEqual([(order, name, skip) for _id, order, name, skip in stages],
                         [("1", "First approval", "null"), ("2", "Second approval", "null")])

    def test_the_approvers_are_those_of_a_registration(self):
        def approvers(text, stage_ids):
            found = {s: set() for s in stage_ids}
            for stage, user in re.findall(r"\('[^']+', '([^']+)', 'user', '\{\"user_id\": \"([^\"]+)\"\}', 'approver'", text):
                if stage in found:
                    found[stage].add(user)
            return [found[s] for s in stage_ids]

        registration = approvers((self.AWE / "30_approver_rule.sql").read_text(),
                                 ["6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3fd1", "6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3fd3"])
        change = approvers(self.POLICY, ["7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a41", "7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a42"])
        self.assertEqual(registration, [{"alex.carter", "admin"}, {"nina.patel", "admin"}])
        # A change needs two different people: admin, who is on both stages of a registration, is on neither here.
        self.assertEqual(change, [{"alex.carter"}, {"nina.patel"}])
        self.assertEqual(change[0] & change[1], set())

    def test_a_change_to_a_development_agent_is_still_applied_without_an_approval(self):
        da = re.findall(r"\('[^']+', '6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3fc0', \d, '[^']+', 'any-n', 1, NULL, NULL, '([^']+)'",
                        (self.AWE / "20_approval_stage.sql").read_text())
        self.assertEqual(da, ['{"==": [1, 1]}', '{"==": [1, 1]}'])
        bindings = (META / "awe-integration" / "g2p_registry_awe_policy_configurations.sql").read_text()
        self.assertIn("registry.change_request.da", bindings)
        self.assertNotIn("staff", bindings.lower())

    def test_the_policy_file_can_run_again(self):
        self.assertEqual(self.POLICY.count("INSERT INTO"), self.POLICY.count("ON CONFLICT"))


class DepartmentAndPositionTests(unittest.TestCase):
    def test_department_comes_before_position_and_both_are_required(self):
        order = [w["widget-id"] for w in widgets(SERVICE)]
        self.assertEqual(order, ["department", "position", "joined_date", "reports_to"])
        for name, attribute in (("department", "STAFF_DEPARTMENT"), ("position", "STAFF_POSITION")):
            w = widget(SERVICE, name)
            self.assertEqual(w["widget"], "select")
            self.assertTrue(w["widget-required"])
            self.assertEqual(w["widget-data-path"], f"{STAFF}.{name}")
            self.assertEqual(w["widget-data-source"]["params"]["attribute_id"], attribute)
        self.assertEqual(widget(SERVICE, "department")["widget-label"], "Department")
        self.assertIn('"department": "Department"', SQL)

    def test_the_position_reads_designation(self):
        # The word staff read; the field, the list and its codes keep their names.
        self.assertEqual(widget(SERVICE, "position")["widget-label"], "Designation")
        self.assertEqual(SERVICE["section-title"], "Designation and reporting")
        self.assertIn('"position": "Designation"', SQL)
        labels = {c["field_name"]: c["display_label"] for c in SEARCH_RESULT + FILTERS}
        self.assertEqual(labels["position"], "Designation")
        shown = [v for node in walk(BLOCKS) for k, v in node.items()
                 if k in ("widget-label", "panel-title", "section-title", "display_label") and isinstance(v, str)]
        self.assertEqual([text for text in shown if "osition" in text], [])

    def test_reports_to_lists_the_staff_register_only(self):
        w = widget(SERVICE, "reports_to")
        self.assertEqual(w["widget"], "oan-reports-to")
        self.assertEqual(w["oan-lookup"]["register_id"], STAFF)
        self.assertNotIn("other_registers", w["oan-lookup"])
        self.assertTrue(w["widget-required"])

    def test_the_minister_reports_to_no_one(self):
        actions = widget(SERVICE, "reports_to")["widget-data-options"]["actions"]
        self.assertEqual(
            actions,
            [{"action": "hide", "condition": {"field": f"{STAFF}.position", "value": "MINISTER", "operator": "equals"}}],
        )

    def test_marital_status_is_the_list_the_da_form_uses(self):
        w = widget(IDENTITY, "marital_status")
        self.assertEqual(w["widget-data-source"]["params"]["attribute_id"], "DA_MARITAL_STATUS")


class WorkLocationTests(unittest.TestCase):
    RULE = widget(LOCATION, "staff_geo_hierarchy")["oan-location-depth"]

    def test_the_level_follows_the_position_of_the_staff_register(self):
        self.assertEqual(self.RULE["field"], f"{STAFF}.position")
        self.assertEqual(len(self.RULE["levels"]), 23)
        self.assertLessEqual(set(self.RULE["levels"].values()), {"none", "region", "zone", "woreda", "kebele"})

    def test_a_federal_position_has_no_work_location(self):
        for position in ("MINISTER", "STATE_MINISTER", "LEAD_EXECUTIVE_OFFICER", "EXECUTIVE_OFFICER", "DIRECTOR_GENERAL"):
            self.assertEqual(self.RULE["levels"][position], "none")

    def test_the_other_positions_end_at_their_own_level(self):
        expected = {
            "BUREAU_HEAD": "region", "DEPUTY_BUREAU_HEAD": "region", "DIRECTOR": "region",
            "ZONE_OFFICE_HEAD": "zone",
            "WOREDA_OFFICE_HEAD": "woreda", "WOREDA_SUPERVISOR": "woreda", "SUBJECT_MATTER_SPECIALIST": "woreda",
            "FTC_HEAD": "kebele", "DEVELOPMENT_AGENT": "kebele",
        }
        self.assertEqual({k: self.RULE["levels"][k] for k in expected}, expected)

    def test_no_da_position_is_in_the_rule(self):
        # ADMIN, SENIOR_DA, SUPERVISOR and COMMUNICATION_OFFICER are positions of the DA register only.
        self.assertFalse({"ADMIN", "SENIOR_DA", "SUPERVISOR", "COMMUNICATION_OFFICER"} & set(self.RULE["levels"]))


if __name__ == "__main__":
    unittest.main()
