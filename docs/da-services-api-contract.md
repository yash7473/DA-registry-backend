# DA Services ↔ DA Registry: API contract

For the DA Services (Frappe) team. How DA Services sends a Development Agent to
the DA Registry (OpenG2P) and reads it back.

DA Services talks to the registry in two ways:

- **Partner API** (this document), server to server, signed by DA Services:
  - **Bulk import:** push each DA from the Admin's Excel file. The registry
    validates it, checks the Fayda ID is unique, sends it through the
    two-stage approval and, once approved, gives it a DA-ID.
  - **DCI search** to look DAs up by DA-ID, Fayda ID or name.
- **Staff API**, with a Keycloak token: the single DA form, approving or
  rejecting a new DA, search and view, a DA editing their profile (change
  request), and the **status of a push** and the **exceptions list** (§3, §4
  below; they return names and Fayda IDs, so they need a token). Roles and
  Woreda scope are checked by the registry, and approvals happen in the
  registry. See [da-services-staff-api.md](da-services-staff-api.md).

The browser never calls the registry directly; the Frappe backend makes
these calls.

| | Local stack | Deployment |
|---|---|---|
| Partner API (push, DCI search) | `http://localhost:8106` | TODO(devops) |
| Staff API (status of a push, exceptions list) | `http://localhost:8101` | TODO(devops) |
| Signature / consent checks | off | on (see [Security](#security)) |

---

## 1. Push an approved DA

```
POST /partner/ingest_data?data_model=DA_SERVICES&register_id=6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3f90&intake_form_id=6f1c2d8e-4a7b-4c3e-9d2f-8b5a1e7c3f91
Content-Type: application/json
```

### Request body

```json
{
  "header": {
    "version": "1.0.0",
    "message_id": "9f0c2e5a1b7d4c3e8a6f2b1c0d9e8f7a",
    "message_ts": "2026-10-06T09:15:00Z",
    "sender_id": "da-services",
    "data_model": "DA_SERVICES"
  },
  "signature": "<signature of header + message>",
  "message": {
    "reference_id": "FR-DA-0001",
    "source": "WEB_INTAKE",
    "approved_by": "Dr. Tewodros M. (Woreda Supervisor, Tahtay Adiyabo)",
    "da": {
      "salutation": "Dr",
      "first_name": "Frehiwot",
      "father_name": "Assefa",
      "grandfather_name": "Bekele",
      "fayda_id": "9311804512345601",
      "gender": "Female",
      "marital_status": "Married",
      "birth_month_ec": 6,
      "birth_year_ec": 1986,
      "phone_number": "0911556677",
      "telegram_number": "0911556677",
      "alternate_number": null,
      "email": "frehiwot.assefa@example.org",
      "education_level": "Masters",
      "specialisation": "Agronomy",
      "position": "Senior DA",
      "joining_date": "2017-09-11",
      "passout_year": 2008,
      "kebele_id": "kebele-ET010101101001"
    }
  }
}
```

`header.message_id` must be unique per request. `sender_id` and `signature`
must be present (non-empty).

### `message`

| Field | Required | Meaning |
|---|---|---|
| `reference_id` | Yes | The DA's record id in DA Services. Stored in the registry (`upstream_reference`) for tracing |
| `source` | No (default `WEB_INTAKE`) | `WEB_INTAKE` (entered on a form) or `CSV_IMPORT` (from a bulk file). With `WEB_INTAKE` every required field below must be filled |
| `approved_by` | Recommended | Who approved it in DA Services. Recorded as the registry approver |
| `da` | Yes | The DA, below |

### `message.da`

Coded fields (salutation, gender, marital status, education level,
specialisation, position) are resolved against the Master Data lists the DA
form uses (openg2p-data pack `ETH-OAN`): send the code (`SENIOR_DA`), the
display (`Senior DA`) or a translated display; case, spaces, `_`, `-` and `.`
do not matter. Anything else is an EXCEPTION with the allowed displays
(`Position 'Manager' is not one of: Development Agent, Senior DA`). A value
added to the Master Data list is accepted from then on; the lists below are
what is seeded today, read them live from Master Data
(`POST /attributes/get_attribute_values`, see the staff API doc §2.2b).

| Field | Required | Format / values |
|---|---|---|
| `salutation` | No | `PREFIX` list: `MR`, `MRS`, `MISS`, `MS`, `DR` |
| `first_name` | **Yes** | Name. Letters (Latin or Ethiopic), spaces, `-`, `'`; max 100 |
| `father_name` | **Yes** | Father's name. Same format |
| `grandfather_name` | No | Grandfather's name. Same format |
| `fayda_id` | **Yes** | Fayda FAN, 16 digits (spaces / dashes are removed). One DA per Fayda ID (also enforced by a unique index on active registered DAs) |
| `gender` | Yes* | `GENDER` list: `MALE`, `FEMALE`, `OTHER`, `UNKNOWN` |
| `marital_status` | No | `DA_MARITAL_STATUS` list: `SINGLE`, `MARRIED`, `WIDOWED`, `DIVORCED`, `SEPARATED`. There is no `UNKNOWN`: leave it out when not known. |
| `birth_month_ec` | Yes* | 1–13 (Ethiopian calendar) |
| `birth_year_ec` | Yes* | 4-digit EC year, not in the future |
| `phone_number` | Yes* | Ethiopian number: `0911234567` or `+251911234567` (a 9-digit number gets its leading 0 back) |
| `telegram_number` | No | Phone number, same format |
| `alternate_number` | No | Phone number, same format |
| `email` | Yes* | Valid email; stored lower case |
| `position` | Yes* | `DA_POSITION` list: `DEVELOPMENT_AGENT`, `SENIOR_DA`, `SUPERVISOR`, `COMMUNICATION_OFFICER`, `EXECUTIVE_OFFICER`, `ADMIN`. (A later release may refuse the positions above `SENIOR_DA` in a push.) |
| `specialisation` | Yes* for `DEVELOPMENT_AGENT` and `SENIOR_DA` | `DA_SPECIALISATION` list: `CROP_PRODUCTION`, `LIVESTOCK`, `NATURAL_RESOURCES`, `AGRONOMY`, `HORTICULTURE`, `OTHER`. Not kept for other positions. |
| `joining_date` | No | `YYYY-MM-DD` (or `DD/MM/YYYY`); not in the future |
| `reports_to` | Yes* except for `ADMIN` | DA-ID of the person this one reports to, exactly as the register has it; must be an active record already in the register. A push without it, or with a DA-ID no one has, is refused and goes to the exceptions list. Not kept for `ADMIN`. |
| `education_level` | Yes* for `DEVELOPMENT_AGENT` and `SENIOR_DA` | `DA_EDUCATION_LEVEL` list: `CERTIFICATE`, `DIPLOMA`, `DEGREE`, `MASTERS` |
| `passout_year` | Yes* for `DEVELOPMENT_AGENT` and `SENIOR_DA` | Ethiopian calendar year the education was completed, 1950 to this year. Required whenever `education_level` is sent. |
| `kebele_id` | **Yes**, or the names (see *Work location by position*) | Master Data kebele id, e.g. `kebele-ET010101101001` (preferred: names repeat across woredas) |
| `region`, `zone`, `woreda`, `kebele` | Instead of `kebele_id` | Names as in Master Data; resolved region → kebele, as far down as the position needs |

**Work location by position.** How far down the location goes depends on `position`:

| `position` | Location sent | Kept in the registry |
|---|---|---|
| `DEVELOPMENT_AGENT`, `SENIOR_DA` | `kebele_id`, or `region`, `zone`, `woreda`, `kebele` | down to the Kebele; required |
| `SUPERVISOR` | `kebele_id` (cut back to its Woreda), or `region`, `zone`, `woreda` | down to the Woreda; required. A `kebele` name is not read; `kebele_code` and `kebele_name` stay empty |
| `EXECUTIVE_OFFICER` | `kebele_id` (cut back to its Zone), or `region`, `zone` | down to the Zone; required. `woreda` and `kebele` names are not read; the Woreda and Kebele codes and names stay empty |
| `ADMIN`, `COMMUNICATION_OFFICER` | nothing | no location. A location sent anyway is not kept, and the push is not refused for it |

A push that stops above the position's level (a Supervisor with no `woreda`) is
refused and goes to the exceptions list with the missing names.

\* Required for every `source` (`WEB_INTAKE` and `CSV_IMPORT`): a push with
one of them blank is refused with `Required: <section>: fill in <field>`.

`education_level` and `passout_year` become the person's **first education
record**; a push without them (allowed for the positions that need no
education record) creates none. `position`, `specialisation`, `joining_date`
and `reports_to` are the person's position and reporting. A person can have more
education records, and certificates, family members / dependents and a photo;
those are not part of a push. Add them after registration with change
requests through the staff API (`docs/da-services-staff-api.md` §2.3b, §5).

### Response

The registry answers as soon as it has accepted the request. Processing
(validation, duplicate check, approval, DA-ID) happens in the background,
usually within a minute or two.

```json
{
  "message": {
    "ack_status": "ACK",
    "timestamp": "2026-10-29 10:46:07.338021",
    "error": {"code": "", "message": ""},
    "correlation_id": "17fcd9871f1a4bb89467e5dff4e9a656"
  }
}
```

The reply uses the DCI acknowledgement shape (as every partner API reply does
on registry-platform rc.557). `ack_status` is `ACK` when the request was
accepted; anything else carries the reason in `error`. Keep
`message.correlation_id` with the DA in DA Services.

### What happens next

| Case | Registry outcome | How DA Services finds out |
|---|---|---|
| Valid, Fayda ID not yet used | Approved → register → DA-ID (`DA-` + 10 digits) | Status `GENERATED` with `da_id` (§3) |
| Fayda ID already registered, or in another pending submission | Stopped with the reason ("Fayda ID … is already registered as DA-…") | Status `EXCEPTION`, `DUPLICATE_IDENTITY` (§3) |
| Email already registered (DA or Staff register), or in another pending submission | Stopped with the reason ("Email … is already registered as DA-…") | Status `EXCEPTION`, `DUPLICATE_EMAIL` (§3) |
| Invalid (format, missing required field, unknown kebele) | Stopped with a reason | Status `EXCEPTION` with the reason (§3) |

So **check duplicates before you push** (§2: search by Fayda ID, and look
inside the file for repeats when importing). The registry check is the last
guard, not the place to discover duplicates.

---

## 2. Read DAs (DCI search)

```
POST /dci/sync/search
Content-Type: application/json
```

```json
{
  "signature": "<signature>",
  "header": {"version": "1.0.0", "message_id": "…", "message_ts": "…", "action": "search",
             "sender_id": "da-services", "receiver_id": "da-registry"},
  "message": {
    "transaction_id": "…",
    "search_request": [{
      "reference_id": "q1", "timestamp": "…", "locale": "eng",
      "search_criteria": {
        "version": "1.0.0", "reg_type": "DA", "reg_record_type": "DA",
        "query_type": "expression",
        "query": {"type": "expression",
                  "value": {"expression": {"query": {"search_text": {"$eq": "9311804512345601"}}}}}
      }
    }]
  }
}
```

`search_text` matches DA-ID, Fayda ID, names, phone, email and location
(partial match). Each result is under `reg_records[].da_details`:

```json
{
  "da_id": "DA-6453519520", "internal_record_id": "…", "fayda_id": "9311804512345601",
  "name": {"salutation": "DR", "given_name": "Frehiwot", "father_name": "Assefa",
           "grandfather_name": "Bekele", "full_name": "Frehiwot Assefa Bekele"},
  "sex": "female", "marital_status": "MARRIED", "birth_month_ec": 6, "birth_year_ec": 1986,
  "contact": {"phone_number": "0911556677", "telegram_number": "0911556677",
              "alternate_number": "", "email": "frehiwot.assefa@example.org"},
  "education_level": "MASTERS", "specialisation": "AGRONOMY", "position": "SENIOR_DA",
  "joined_date": "2017-09-11", "source": "WEB_INTAKE",
  "posting": {"region": "Tigray", "zone": "North Western", "woreda": "Tahtay Adiyabo",
              "kebele": "Adi Hageray", "region_code": "ET01", "zone_code": "ET0101",
              "woreda_code": "ET010101", "kebele_code": "ET010101101001",
              "geo_lowest_level_value_id": "kebele-ET010101101001"},
  "record_status": "ACTIVE", "registration_date": "…", "last_updated": "…"
}
```

`search_text` is a partial match, so check that a returned record's
`fayda_id` equals the Fayda ID you searched for before treating it as a
duplicate.

**Location codes.** `region_code`, `zone_code` and `woreda_code` are the OCHA
P-codes Master Data holds for those levels (`ET04` Oromia, `ET0403` Ilu Aba
Bora, `ET040301` Darimu); each code starts with its parent's. Kebeles have no
P-code in Master Data, so `kebele_code` is the Kebele's Master Data id without
its `kebele-` prefix (the staff API's records carry the same `kebele_code`).
Do not derive a Woreda from a Kebele code: Kebele ids do
not always carry their parents' codes. Use codes, not names, for scoping:
23 Woreda names and 790 Kebele names repeat across Ethiopia.

### Filter by location, position or change date

Expression queries also take exact filters on these DA fields (several fields
are combined with AND): `region_code`, `zone_code`, `woreda_code`,
`region_name`, `zone_name`, `woreda_name`, `kebele_name`,
`geo_lowest_level_value_id`, `position`, `specialisation`,
`upstream_reference`, and `last_approved_at`. Operators: `$eq`, `$ne`, `$in`,
`$nin` (and `$gt`/`$gte`/`$lt`/`$lte` on numbers and dates). Use the codes, not
`search_text` or names, to scope a Supervisor to their Woreda:

```json
"query": {"type": "expression", "value": {"expression": {"query": {
  "woreda_code": {"$eq": "ET010101"},
  "position": {"$eq": "SENIOR_DA"}
}}}}
```

**Changes since a time.** `last_approved_at` moves when a DA is registered and
when a change to it is approved, and is returned as `last_updated`. To refresh
DA Services' view, ask for the DAs changed after the last run:

```json
"query": {"type": "expression", "value": {"expression": {"query": {
  "last_approved_at": {"$gt": "2026-10-13T00:00:00"}
}}}}
```

`geo_lowest_level_value_id` with `$in` lists the DAs of several Kebeles.
Results are paged, 10 by default; add `"pagination": {"page_size": 50,
"page_number": 1}` to `search_criteria`. Each response carries
`pagination.total_count`.

### Mapping `get_da_list()` to a DCI query

DA Services' client (`DARegistryClient.get_da_list()`) takes
business names; the registry filters on these fields:

| `get_da_list()` parameter | DCI query field | Value |
|---|---|---|
| `woreda` | `woreda_code` | Woreda P-code, e.g. `ET040301` (not `ET04-W01`) |
| `kebele` | `geo_lowest_level_value_id` | Kebele Master Data id, `kebele-` + kebele code, e.g. `kebele-ET040301888007` |
| `active_status` | `record_status` | `ACTIVE` |
| `education_tier` | `education_level` | a `DA_EDUCATION_LEVEL` code (today `CERTIFICATE`, `DIPLOMA`, `DEGREE`, `MASTERS`) |
| `search` | `search_text` | partial match on DA-ID, names, Fayda ID, phone, email |
| `fayda_status` | none | see below |
| page / page size | `search_criteria.pagination` | `page_number` from 1; keep `page_size` at 200 or less (no hard cap, but a 1000-row page dropped the connection on the local stack) |

Rules the client has to follow:

- **Empty filters.** The registry rejects an empty expression query
  (`rjct.search_criteria.invalid`, "expression.query is required and must be
  non-empty"). To list all DAs send `{"record_status": {"$eq": "ACTIVE"}}`.
- **`fayda_status`.** The registry has no such field. In phase 1 the registry
  checks that a Fayda ID is unique, it does not verify it with Fayda (Option B,
  see the local setup guide §5), so every DA in the register has the same
  status. Do not send this filter; if DA Services keeps the parameter, answer
  it on its own side.
- **Several filters** go in one `query` object and are combined with AND.
- **`search` is partial.** Check the returned `da_id` or `fayda_id` before
  treating a hit as an exact match.

The whole mapping in Python:

```python
FIELD = {"woreda": "woreda_code", "kebele": "geo_lowest_level_value_id",
         "active_status": "record_status", "education_tier": "education_level",
         "search": "search_text"}

def dci_query(**filters) -> dict:
    """get_da_list() filters -> search_criteria.query.value.expression.query"""
    query = {}
    for name, value in filters.items():
        if value in (None, "") or name not in FIELD:
            continue
        if name == "kebele" and not str(value).startswith("kebele-"):
            value = f"kebele-{value}"
        query[FIELD[name]] = {"$eq": value}
    return query or {"record_status": {"$eq": "ACTIVE"}}  # empty query is rejected
```

---

## 3. Status of a push

**Staff API**, with a Keycloak token whose roles include the permission
`incomingMessage:view` (registry role Operations Administrator or Integration
Manager; DA Services' service account gets Integration Manager). Envelope,
token and CSRF header as in
[da-services-staff-api.md §1](da-services-staff-api.md#1-calling-the-staff-api).

```
POST /da/get_push_status
request_payload: {"correlation_id": "<from the push response>"}
             or: {"reference_id": "<your record id>"}
```

One of the two. With `reference_id` the latest push of that record is
returned. When nothing is found, or neither is given, the answer has
`response_status: ERROR` and the reason in `response_error_message`. Without a
token the staff API answers 401; with a token that lacks the permission, 403.

`response_payload`:

```json
{
  "correlation_id": "24507f2839fe49c8946a6d80b94c4ea7",
  "reference_id": "FR-DA-0001",
  "state": "GENERATED",
  "reason": null,
  "exception_type": null,
  "da_id": "DA-3803532319",
  "record_status": "ACTIVE",
  "application_reference": "2026OCT07-25529-1027",
  "received_at": "2026-10-07T07:04:55.793904",
  "updated_at": "2026-10-07T07:05:29.894349"
}
```

| `state` | Meaning | What DA Services does |
|---|---|---|
| `QUEUED` | Received, still being processed | Ask again in 10–30 s |
| `GENERATED` | Registered; `da_id` is set | Save the DA-ID on the DA |
| `EXCEPTION` | Stopped; `reason` says why | Show it to the Admin; send a corrected record |
| `FAILED_RETRY` | An attempt failed and the registry is retrying | Ask again later |

`exception_type` groups the reason for the exceptions panel:

| `exception_type` | Meaning |
|---|---|
| `DUPLICATE_IDENTITY` | The Fayda ID already belongs to an active DA or a live submission |
| `DUPLICATE_EMAIL` | The email already belongs to an active DA or staff member, or to a live submission |
| `INVALID_KEBELE` | The Kebele (or Region / Zone / Woreda name) is not in Master Data |
| `MISSING_MANDATORY_FIELD` | A required field is empty |
| `INVALID_FIELD` | A field has a wrong format or value |
| `REJECTED` | An approver rejected it |
| `FAILED_SYNC` | The record is fine but the registry failed to process it or write it into the register (database or connection error). The registry retries; no correction needed |

The registry retries every failed step a few times, a validation error
included, so a bad record shows `FAILED_RETRY` (already with its reason) for a
few minutes before it settles as `EXCEPTION`. A valid record usually reaches
`GENERATED` within one to two minutes.

---

## 4. Exceptions list

**Staff API**, same token and permission as §3.

```
POST /da/search_exceptions
request_payload: {"source": "file_import", "exception_type": null, "state": null}
pagination_request: {"current_page": 1, "page_size": 50}
```

Every DA that is stuck, newest first: DA Services pushes and rows of a file
imported in the registry portal or through the staff API. All filters are
optional:

| Field | Values |
|---|---|
| `source` | `da_services`, `file_import` |
| `exception_type` | as in §3 |
| `state` | `EXCEPTION`, `FAILED_RETRY` |
| `pagination_request` `current_page`, `page_size` | from 1; `page_size` 1–200; default page 1 of 50 |

`response_payload` is the list; `pagination_response` gives `number_of_items`
(all stuck DAs that match) and `number_of_pages`:

```json
{
  "response_header": {"response_status": "SUCCESS", "...": "..."},
  "response_body": {
    "pagination_response": {"number_of_items": 2, "number_of_pages": 1},
    "response_payload": [
    {
      "source": "file_import",
      "correlation_id": "0d9ad8dfee1a4efe956a1ca69be39d0f",
      "reference_id": null,
      "fayda_id": "9311412345678901",
      "name": "Abebe Kebede",
      "state": "EXCEPTION",
      "reason": "Location 'Nowhere' not found in Master Data",
      "exception_type": "INVALID_KEBELE",
      "application_reference": null,
      "received_at": "2026-10-14T09:00:00",
      "updated_at": null
    },
    {
      "source": "da_services",
      "correlation_id": "24507f2839fe49c8946a6d80b94c4ea7",
      "reference_id": "FR-DA-0001",
      "fayda_id": "9311804512345611",
      "name": "Tesfaye Bekele",
      "state": "EXCEPTION",
      "reason": "Fayda ID 804512345611 is already registered as DA-5891503619.",
      "exception_type": "DUPLICATE_IDENTITY",
      "application_reference": "2026OCT07-25529-1027",
      "received_at": "2026-10-07T07:04:55.793904",
      "updated_at": "2026-10-07T07:05:29.894349"
    }
    ]
  }
}
```

Each entry reads exactly as `POST /da/get_push_status` would report that record.
Only the latest attempt of a record is listed: once DA Services sends the same
`reference_id` again (or a file row with the same Fayda ID is imported again)
and it goes through, the old entry drops off. `correlation_id` works with §3.

Not covered yet: the registry does not record which file and row number an
imported row came from, so a file-import entry is identified by its Fayda ID
and name. A resolve action is not part of the API; the fix is to send a
corrected record.

---

## Security

In deployments the push and the search are checked:

- **Signature:** DA Services must be registered as a partner in Partner
  Management with its signing key, and sign `header` + `message`.
- **Consent (DCI search):** searches need a consent object, or DA Services must
  be allow-listed for searches across subjects.

Both are off in the local stack. TODO(devops): register DA Services as a
partner and agree the consent set-up per environment. The status lookup (§3)
and the exceptions list (§4) return Fayda IDs and names, so they are on the
staff API: every call needs a Keycloak token with `incomingMessage:view`
(earlier they were `GET /partner/da/status` and `/partner/da/exceptions` on
the partner API, which checks no caller; those paths no longer exist).

## Open items

1. **Updates** (a DA edits their profile): these go through the registry staff
   API as change requests, with DA Services' service account, not through
   this partner API. See [da-services-staff-api.md §5.1](da-services-staff-api.md).
2. **Bulk import:** push one request per DA and pace them (e.g. 1,000–2,000 at a time).
   Load test (local stack, 500 DAs by file import, default settings): all 500
   got a DA-ID in 49 minutes, about 10 a minute. The pipeline takes 4 records
   per stage every 20 s (`NO_OF_TASKS_TO_PROCESS`, celery beat); raise it
   before a large import.
3. Field names above are the registry's proposal; change requests welcome
   before DA Services builds against them.
