import frappe


def _should_notify(doc):
    return (
        getattr(doc, "custom_leave_source_system", None) == "Lantern360"
        and getattr(doc, "custom_lantern360_leave_id", None)
        and not getattr(doc, "custom_lantern360_callback_sent", 0)
    )


def _enqueue(doc):
    frappe.enqueue(
        "lantern360_integration.lantern360_integration.services.lantern360_client.notify_leave_status",
        leave_application_name=doc.name,
        queue="short",
        timeout=60,
        is_async=True,
    )


def on_leave_submit(doc, method=None):
    if _should_notify(doc):
        _enqueue(doc)


def on_leave_cancel(doc, method=None):
    if _should_notify(doc):
        _enqueue(doc)


def on_leave_update(doc, method=None):
    if _should_notify(doc) and doc.status == "Rejected":
        _enqueue(doc)
