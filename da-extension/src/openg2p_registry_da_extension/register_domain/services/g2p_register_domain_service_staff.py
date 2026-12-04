"""Domain rules for the Staff register.

Looked up by the platform through G2PRegisterDomainFactory as
G2PRegisterDomainService<register mnemonic>, so the register mnemonic must be
"Staff".

The Staff register stands on its own: its rules are written here and do not
use the DA register's service or its rules (validation_rules.py), so a change
to a DA rule changes nothing for Staff, and the other way round. What is
shared is not a rule of either register: raising a validation error, reading
a date, the Ethiopian calendar, and the reader of required fields, which
checks a record against the register's own form (register metadata).

Not checked here yet: one record per Fayda ID, and that the Work location stops
at the level of the designation (the form and the file import see to it).
"""

import logging
import re
from datetime import date

from openg2p_registry_core.services import G2PRegisterDomainService
from sqlalchemy import text

from ... import email_uniqueness
from . import import_approval_workflow
from .domain_validation_utils import as_int, parse_date, validation_error
from .ethiopian_calendar import gregorian_to_ethiopic
from .required_fields import describe, hidden_fields, is_blank, load_sections, problems

_logger = logging.getLogger("g2p-register-domain-service")

STAFF_REGISTER_ID = "7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a10"

# A staff member imported from a file has no signed-in user behind the
# submission; it is sent for approval with the registry's service token, like
# any register that has a file import (import_approval_workflow.py).
import_approval_workflow.REGISTERS.add("Staff")

# ---------------------------------------------------------------- the rules --
# Latin plus Ethiopic (U+1200-U+137F), which covers Amharic and Afaan Oromo.
NAME_PATTERN = re.compile(r"^[A-Za-zሀ-፿][A-Za-zሀ-፿\s'-]*$")
NAME_MAX_LENGTH = 100
NAME_LABELS = {"first_name": "Name", "middle_name": "Father's name", "last_name": "Grandfather's name"}

# Fayda FAN: the 16-digit number printed on the card.
FAYDA_FAN_PATTERN = re.compile(r"^[0-9]{16}$")

# Ethiopian phone number: 9 digits, optionally after the trunk 0 or +251.
PHONE_PATTERN = re.compile(r"^(\+251|0)?[1-9][0-9]{8}$")
PHONE_LABELS = {"mobile_number": "Phone number", "telegram_number": "Telegram number", "alternate_number": "Alternate number"}

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# The same limit as the Home address box on the form.
HOME_ADDRESS_MAX = 100

# The earliest year of birth the form accepts, in the Ethiopian calendar.
MIN_BIRTH_YEAR_EC = 1920

# A record from the web intake form is filled in by a person; required fields
# are checked for those. A record without a source counts as one.
INTERACTIVE_SOURCES = {"WEB_INTAKE"}


REGISTER_TABLE = "g2p_register_staffs"


async def find_staff(staff_id: str) -> tuple[str, str] | None:
    """(record id, record status) of the staff member with this Staff ID, the
    active record first; None when the Staff register has no one with it."""
    from openg2p_fastapi_common.context import dbengine

    async with dbengine.get().connect() as conn:
        row = (
            await conn.execute(
                text(
                    f'SELECT "internal_record_id", "record_status" FROM "public"."{REGISTER_TABLE}" '
                    'WHERE "functional_record_id" = :id ORDER BY ("record_status" = \'ACTIVE\') DESC LIMIT 1'
                ),
                {"id": staff_id},
            )
        ).first()
    return None if row is None else (str(row[0]), str(row[1]))


def _text(record: dict, field: str) -> str:
    value = record.get(field)
    return "" if value is None else str(value).strip()


class G2PRegisterDomainServiceStaff(G2PRegisterDomainService):
    async def validate_domain_attributes(self, records: list[dict]):
        sections = await load_sections(STAFF_REGISTER_ID) if records else []
        for record in records:
            self._normalise_source(record)
            self._validate_names(record)
            self._validate_fayda_fan(record)
            self._validate_phones(record)
            self._validate_email(record)
            self._validate_home_address(record)
            self._derive_birth_ec(record)
            self._validate_birth_ec(record)
            self._validate_joined_date(record)
            self._clear_hidden_fields(record, sections)
            self._validate_required(record, sections)
            await self._validate_reports_to(record)
            await self._check_email_unique(record)

    # ------------------------------------------------------------ validation --
    @staticmethod
    def _normalise_source(record: dict) -> None:
        """Drop a blank source so an insert takes the column default and an
        update leaves the stored value alone."""
        if "source" in record and not _text(record, "source"):
            record.pop("source")

    @staticmethod
    def _validate_names(record: dict) -> None:
        for field, label in NAME_LABELS.items():
            if field not in record:  # a partial update of other fields
                continue
            text = _text(record, field)
            if not text:
                continue
            if len(text) > NAME_MAX_LENGTH:
                validation_error(f"{label}: too long. Enter {NAME_MAX_LENGTH} characters or fewer.")
            if not NAME_PATTERN.match(text):
                validation_error(f"{label}: use letters (Latin or Ethiopic), spaces, hyphens and apostrophes only.")
            record[field] = text

    @staticmethod
    def _validate_fayda_fan(record: dict) -> None:
        if "foundational_id" not in record:
            return
        text = _text(record, "foundational_id").replace(" ", "").replace("-", "")
        if not text:
            record["foundational_id"] = None
            return
        if not FAYDA_FAN_PATTERN.match(text):
            validation_error("Fayda ID (FAN): enter exactly 16 digits.")
        record["foundational_id"] = text

    @staticmethod
    def _validate_phones(record: dict) -> None:
        for field, label in PHONE_LABELS.items():
            if field not in record:
                continue
            text = _text(record, field).replace(" ", "").replace("-", "")
            if not text:
                record[field] = None
                continue
            if not PHONE_PATTERN.match(text):
                validation_error(f"{label}: enter an Ethiopian phone number, for example 0911234567.")
            record[field] = text

    @staticmethod
    def _validate_email(record: dict) -> None:
        if "email" not in record:
            return
        text = _text(record, "email")
        if not text:
            record["email"] = None
            return
        if not EMAIL_PATTERN.match(text):
            validation_error("Email: enter a valid email address, for example name@example.org.")
        record["email"] = text.lower()

    @staticmethod
    def _validate_home_address(record: dict) -> None:
        """Optional, one line, up to HOME_ADDRESS_MAX characters. A line break
        is refused, not removed: a change request stores what was sent."""
        if "address_line_1" not in record:
            return
        text = _text(record, "address_line_1")
        if not text:
            record["address_line_1"] = None
            return
        if "\n" in text or "\r" in text:
            validation_error("Home address: write it on one line, without line breaks.")
        if len(text) > HOME_ADDRESS_MAX:
            validation_error(f"Home address: use {HOME_ADDRESS_MAX} characters or fewer (this one has {len(text)}).")
        record["address_line_1"] = text

    @staticmethod
    def _derive_birth_ec(record: dict) -> None:
        """The form takes one date of birth on the Ethiopian calendar picker;
        the stored value is the Gregorian birth_date. The month and year of
        birth in the Ethiopian calendar follow from it."""
        if "birth_date" not in record:
            return
        raw = record.get("birth_date")
        if raw in (None, ""):
            record["birth_date"] = None
            return
        born = parse_date(raw)
        if born is None:
            validation_error("Date of birth: enter a valid date.")
        if born > date.today():
            validation_error("Date of birth: the date is in the future. Enter a date that has passed.")
        year, month, _ = gregorian_to_ethiopic(born)
        if year < MIN_BIRTH_YEAR_EC:
            validation_error(f"Date of birth: enter a date in {MIN_BIRTH_YEAR_EC} of the Ethiopian calendar or later.")
        record["birth_date"] = born.isoformat()
        record["birth_month_ec"] = month
        record["birth_year_ec"] = year

    @staticmethod
    def _validate_birth_ec(record: dict) -> None:
        """Month and year of birth in the Ethiopian calendar: a real month, a
        year of MIN_BIRTH_YEAR_EC or later, not in the future."""
        if "birth_month_ec" not in record and "birth_year_ec" not in record:
            return
        month = as_int(record.get("birth_month_ec")) if "birth_month_ec" in record else None
        year = as_int(record.get("birth_year_ec")) if "birth_year_ec" in record else None
        if "birth_month_ec" in record:
            given = record.get("birth_month_ec") not in (None, "")
            if (given and month is None) or (month is not None and not 1 <= month <= 13):
                validation_error("Month of birth (Ethiopian calendar): enter a number from 1 to 13.")
            record["birth_month_ec"] = month
        if "birth_year_ec" in record:
            if record.get("birth_year_ec") not in (None, "") and year is None:
                validation_error("Year of birth (Ethiopian calendar): enter a 4-digit year.")
            record["birth_year_ec"] = year
        if year is None:
            return
        if year < MIN_BIRTH_YEAR_EC:
            validation_error(f"Year of birth (Ethiopian calendar): enter {MIN_BIRTH_YEAR_EC} or later.")
        # Months on the 13-month Ethiopian year; an unknown month counts as the
        # first one so a birth in the current year is not refused as "future".
        today_year, today_month, _ = gregorian_to_ethiopic(date.today())
        if (today_year * 13 + today_month) - (year * 13 + (month or 1)) < 0:
            validation_error(
                "Month and year of birth (Ethiopian calendar): the date is in the future. Enter a date that has passed."
            )

    @staticmethod
    def _validate_joined_date(record: dict) -> None:
        joined = parse_date(record.get("joined_date"))
        if joined is not None and joined > date.today():
            validation_error("Joining date: the date is in the future. Enter today or an earlier date.")

    @staticmethod
    async def _check_email_unique(record: dict) -> None:
        """One email, one person: refuse an email that an active record or a
        live submission of any register of people already holds (see
        email_uniqueness)."""
        email = record.get("email")
        if not email:
            return
        registered, other = await email_uniqueness.find_email_owner(email, str(record.get("internal_record_id") or ""))
        message = email_uniqueness.duplicate_message(email, registered, other)
        if message:
            validation_error(message)

    @staticmethod
    async def _validate_reports_to(record: dict) -> None:
        """"Reports to" is the Staff ID of a person in the Staff register: an
        active record, and not the person's own. Checked on every way in (the
        form, a file, the API), after a hidden value was emptied. The ID must
        be written as the register has it: a change request stores what was
        sent, so an ID tidied here would still reach the register as it came."""
        if "reports_to" not in record:
            return
        value = "" if record.get("reports_to") is None else str(record.get("reports_to"))
        if not value.strip():
            record["reports_to"] = None
            return
        found = await find_staff(value)
        if found is None:
            validation_error(f"Reports to: no one in the Staff register has the ID {value}. Choose the person from the list.")
        record_id, status = found
        if status != "ACTIVE":
            validation_error(f"Reports to: {value} is no longer active in the Staff register. Choose another person.")
        if record_id == str(record.get("internal_record_id") or ""):
            validation_error("Reports to: a person cannot report to themselves. Choose another person.")

    @staticmethod
    def _clear_hidden_fields(record: dict, sections: list) -> None:
        """A field the form hides for this record keeps no value: the person
        the Minister reports to, the Work location of a federal position. The
        form can still send what was typed before the position was changed."""
        for _name, schema, is_list in sections:
            if is_list:
                continue
            for field in hidden_fields(schema, record):
                if field in record and not is_blank(record.get(field)):
                    record[field] = None

    @staticmethod
    def _validate_required(record: dict, sections: list) -> None:
        """Required fields (widget-required in the Staff form, with its show /
        hide / require conditions), for a record a person fills in. Only keys
        present in the record are checked here: the form saves one section at
        a time. A form left incomplete is refused when it is sent for approval."""
        source = _text(record, "source").upper()
        if source and source not in INTERACTIVE_SOURCES:
            return
        found = []
        for name, schema, is_list in sections:
            if is_list:
                continue
            phrases = problems(schema, record, absent_is_missing=False)
            if phrases:
                found.append(describe(name, phrases))
        if found:
            validation_error("Required: " + "; ".join(found))

    # --------------------------------------------------- search / record name --
    _NAME_KEYS = ("first_name", "middle_name", "last_name")
    _SEARCH_KEYS = (
        "functional_record_id", "foundational_id", "first_name", "middle_name", "last_name",
        "mobile_number", "telegram_number", "alternate_number", "email",
        "department", "position", "region_name", "zone_name", "woreda_name", "kebele_name",
    )

    @staticmethod
    def _joined(payload: dict, keys, extra: list[str] | None) -> str:
        parts = [str(item).strip() for item in (extra or []) if str(item).strip()]
        parts.extend(str(payload.get(key) or "").strip() for key in keys if str(payload.get(key) or "").strip())
        return " ".join(parts).strip()

    def construct_search_text(self, payload: dict, extra: list[str] = None) -> str:
        return self._joined(payload, self._SEARCH_KEYS, extra)

    def construct_record_name(self, payload: dict, extra: list[str] = None) -> str:
        return self._joined(payload, self._NAME_KEYS, extra)
