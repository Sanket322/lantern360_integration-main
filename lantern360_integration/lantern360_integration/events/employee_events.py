import frappe


def on_employee_create(doc, method):
    """Triggered after new Employee is inserted. Syncs to Lantern360 in background."""
    settings = frappe.get_single("Lantern360 Settings")
    if not settings.enable_realtime_sync:
        return
    frappe.enqueue(
        "lantern360_integration.lantern360_integration.services.lantern360_client.register_employee_in_lantern360",
        queue="short",
        timeout=60,
        employee_name=doc.name,
    )


def on_employee_update(doc, method):
    """Placeholder for future employee update sync logic."""
    pass
