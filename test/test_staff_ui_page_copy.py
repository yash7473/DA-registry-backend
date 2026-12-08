"""The Staff register needs the register list page to label a field by register
("Staff ID", not the registry-wide "DA-ID"). The platform page has no such
lookup, so ui/staff-ui/overrides carries a copy of it with that one change.

A copy drifts: when the platform's page changes, the copy does not. These
tests bind the copy to the platform version it was taken from:

- the copy is exactly the platform's page at the pinned staff-ui commit plus
  the edits listed here (undoing them gives back the platform's file, byte for
  byte);
- the pin is the commit the copy was taken from.

When ui/staff-ui/deps.json moves to another commit, the second test fails.
Then: take the platform's page at the new commit, re-apply the edits below,
and update UPSTREAM_REF and UPSTREAM_SHA256.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "ui/staff-ui/overrides/src/app/[locale]/register/[type]/page.tsx"

# registry-platform commit, and the sha256 of ui/staff-ui/src/app/[locale]/register/[type]/page.tsx there.
UPSTREAM_REF = "29d2a2397ef9fa09308561e15ae9aa444a4fcd7c"
UPSTREAM_SHA256 = "519c485e1dc554bd0005a5ebb7bd087a0e0b66b3f4d50194d99256bc119fbe43"

# The whole difference: one helper, and the four places that use it. (ours, the platform's)
HELPER = """    // OAN: the only change to upstream's file. Upstream labels a field by its
    // name alone, so every register of the registry reads the same ("DA-ID").
    // A label can now differ by register: the translation "<key>_<register
    // type>" (e.g. "id_staff") wins over "<key>". The same holds for a value
    // shown as a code ("BUREAU_HEAD_staff" names a designation of Staff).
    const labelOf = (key: string, fallback: string, type?: string) => {
        const own = type ? `${key}_${type}` : '';
        if (own && t.has(own)) return t(own);
        return t.has(key) ? t(key) : fallback;
    };
"""
EDITS = [
    ("            header: labelOf('id', 'ID', registerType),\n",
     "            header: t.has('id') ? t('id') : 'ID',\n"),
    ("                    subtitleLabel={labelOf('id', 'ID', registerType)}\n",
     "                    subtitleLabel={t('id')}\n"),
    ("                        label: labelOf(field.field_name, field.field_name, registerType),\n"
     "                        value: field.value ? labelOf(field.value, field.value, registerType) : '',\n",
     "                        label: t.has(field.field_name) ? t(field.field_name) : field.field_name,\n"
     "                        value: field.value\n"
     "                            ? t.has(field.value)\n"
     "                                ? t(field.value)\n"
     "                                : field.value\n"
     "                            : '',\n"),
]


def platform_page() -> str:
    """The copy with every edit undone."""
    text = PAGE.read_text(encoding="utf-8")
    assert text.count(HELPER) == 1, "the label helper is not in the page as recorded here"
    text = text.replace(HELPER, "")
    for ours, theirs in EDITS:
        assert text.count(ours) == 1, f"an edit is not in the page as recorded here: {ours.strip()[:60]}"
        text = text.replace(ours, theirs)
    return text


def test_the_copy_is_the_platform_page_plus_the_recorded_edits():
    assert hashlib.sha256(platform_page().encode("utf-8")).hexdigest() == UPSTREAM_SHA256, (
        "the copied page differs from the platform's by more than the recorded edits: "
        "record the new edit in EDITS, or take it out of the page"
    )


def test_the_copy_was_taken_from_the_pinned_staff_ui():
    pin = json.loads((ROOT / "ui/staff-ui/deps.json").read_text(encoding="utf-8"))
    assert pin["ref"] == UPSTREAM_REF, (
        "ui/staff-ui/deps.json moved: take the platform's register/[type]/page.tsx at the new commit, "
        "re-apply EDITS, and update UPSTREAM_REF and UPSTREAM_SHA256 in this test"
    )


def test_the_edits_are_small():
    added = len(HELPER.splitlines()) + sum(len(ours.splitlines()) for ours, _ in EDITS)
    assert added <= 15, "the copy now changes more than a label lookup; consider proposing it upstream"
