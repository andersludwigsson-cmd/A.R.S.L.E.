"""Cable state. Renault sends plug state and battery level in the same report."""
def connection_status(values):
    if len(values) != 1:
        return 'Unknown'
    return {'on':'Plugged in','off':'Unplugged'}.get(values[0],'Unknown')


def update_connection(data, status, report):
    """Track plug-in from report timestamps, not from when HA happened to poll."""
    if status == 'Unplugged':
        data.pop('connected', None)
        data['unplugged_report'] = report
    elif status == 'Plugged in' and report and 'connected' not in data:
        data['connected'] = report
    data['connection_status'] = status


def report_valid(data, report):
    """The level must not predate the last unplugged report.

    A parked, plugged-in car sends no new reports, so age alone must not
    prevent a planned start."""
    return bool(report) and report >= data.get('unplugged_report', 0)
