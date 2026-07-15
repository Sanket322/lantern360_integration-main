import frappe


def on_zone_create(doc, method=None):
    """After Lanten Zone is inserted in ERP, push it to Lantern360.
    Skips zones that already have lantern360_zone_id (meaning they were fetched FROM Lantern360)."""
    if doc.lantern360_zone_id:
        return

    frappe.enqueue(
        "lantern360_integration.lantern360_integration.services.lantern360_client.create_zone_in_lantern360",
        zone_name=doc.name,
        queue="short",
        timeout=60,
        is_async=True,
        enqueue_after_commit=True,
    )
