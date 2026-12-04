"""The record a change request being created is for.

A change request carries only the fields that changed, so a rule that needs
another field of the record (the Work location depends on the designation)
reads it from the stored record. The id of that record is kept here while the
change request is created (ChangeTargetMixin in position_rights.py sets it for
every register); None outside one.
"""

import contextvars

change_target: contextvars.ContextVar = contextvars.ContextVar("change_target", default=None)
