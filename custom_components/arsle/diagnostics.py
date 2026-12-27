"""A report to attach to a bug report. Contains no account, vehicle number or position."""
from datetime import datetime

HIDDEN = ("vehicle", "economy")


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in HIDDEN}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value.isoformat() if isinstance(value, datetime) else value


async def async_get_config_entry_diagnostics(hass, entry) -> dict:
    planner = entry.runtime_data
    return {"settings": dict(entry.options), "state": _clean(planner.state), "data": _clean(planner.data)}
