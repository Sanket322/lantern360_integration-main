import json
import frappe
from frappe.utils import now_datetime

from lantern360_integration.lantern360_integration.services.lantern360_client import (
    register_employee_in_lantern360,
    _refresh_token,
)


def bulk_sync_employees():
    """Syncs all unsynced active employees to Lantern360."""
    employees = frappe.get_all(
        "Employee",
        filters={"status": "Active"},
        fields=["name", "custom_lantern360_sync_status"],
        limit_page_length=0,
    )

    success_count = 0
    failed_count = 0
    skipped_count = 0

    for emp in employees:
        if emp.custom_lantern360_sync_status == "Synced":
            skipped_count += 1
            continue

        try:
            employee_doc = frappe.get_doc("Employee", emp.name)
            register_employee_in_lantern360(employee_doc=employee_doc)
            frappe.db.commit()
            success_count += 1
        except Exception as e:
            failed_count += 1
            frappe.db.rollback()
            frappe.log_error(
                title=f"Bulk Sync Failed: {emp.name}",
                message=str(e),
            )
            frappe.db.commit()

    # Create summary log
    frappe.get_doc({
        "doctype": "Lantern360 Sync Log",
        "log_type": "Bulk Sync",
        "status": "Success" if failed_count == 0 else "Failed",
        "request_payload": json.dumps({
            "total_employees": len(employees),
            "success": success_count,
            "failed": failed_count,
            "skipped": skipped_count,
        }),
        "synced_at": now_datetime(),
    }).insert(ignore_permissions=True)
    frappe.db.commit()


def refresh_lantern360_token():
    """Daily task to refresh Lantern360 access token."""
    try:
        _refresh_token()
    except Exception as e:
        frappe.log_error(
            title="Lantern360 Daily Token Refresh Failed",
            message=str(e),
        )
