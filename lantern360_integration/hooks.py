app_name = "lantern360_integration"
app_title = "Lantern360 Integration"
app_publisher = "Reformiqo"
app_description = "Integration between ERPNext and Lantern360 Workforce Management"
app_email = "admin@reformiqo.com"
app_license = "mit"

doc_events = {
    "Employee": {
        "after_insert": "lantern360_integration.lantern360_integration.events.employee_events.on_employee_create",
        "on_update": "lantern360_integration.lantern360_integration.events.employee_events.on_employee_update",
    },
    "Leave Application": {
        "on_submit": "lantern360_integration.lantern360_integration.events.leave_events.on_leave_submit",
        "on_cancel": "lantern360_integration.lantern360_integration.events.leave_events.on_leave_cancel",
        "on_update": "lantern360_integration.lantern360_integration.events.leave_events.on_leave_update",
    },
    "Lanten Zone": {
        "after_insert": "lantern360_integration.lantern360_integration.events.zone_events.on_zone_create",
    },
}

doctype_js = {
    "Employee": "public/js/employee_lantern360.js",
    "Lantern360 Settings": "public/js/lantern360_settings.js",
}

custom_fields = {
    "Employee": [
        {
            "fieldname": "custom_lantern360_section",
            "fieldtype": "Section Break",
            "label": "Lantern360 Integration",
            "insert_after": "bio",
            "collapsible": 1,
        },
        {
            "fieldname": "custom_lantern360_user_id",
            "fieldtype": "Data",
            "label": "Lantern360 User ID",
            "insert_after": "custom_lantern360_section",
            "read_only": 1,
        },
        {
            "fieldname": "custom_lantern360_sync_status",
            "fieldtype": "Select",
            "label": "Lantern360 Sync Status",
            "options": "Not Synced\nSynced\nFailed",
            "insert_after": "custom_lantern360_user_id",
            "read_only": 1,
            "default": "Not Synced",
        },
        {
            "fieldname": "custom_lantern360_synced_on",
            "fieldtype": "Datetime",
            "label": "Lantern360 Synced On",
            "insert_after": "custom_lantern360_sync_status",
            "read_only": 1,
        },
        {
            "fieldname": "custom_lantern360_col_break",
            "fieldtype": "Column Break",
            "insert_after": "custom_lantern360_synced_on",
        },
        {
            "fieldname": "custom_lantern360_role",
            "fieldtype": "Link",
            "label": "Lantern360 Role",
            "options": "Designation",
            "insert_after": "custom_lantern360_col_break",
        },
        {
            "fieldname": "custom_lantern360_department_id",
            "fieldtype": "Link",
            "label": "Lantern360 Department",
            "options": "Department",
            "insert_after": "custom_lantern360_role",
        },
        {
            "fieldname": "custom_lantern360_zone_id",
            "fieldtype": "Link",
            "label": "Lantern360 Zone",
            "options": "Lanten Zone",
            "insert_after": "custom_lantern360_department_id",
        },
        {
            "fieldname": "custom_lantern360_reportee_id",
            "fieldtype": "Link",
            "label": "Lantern360 Reportee",
            "options": "Employee",
            "insert_after": "custom_lantern360_zone_id",
        },
        {
            "fieldname": "custom_lantern360_hr_manager_id",
            "fieldtype": "Link",
            "label": "Lantern360 HR Manager",
            "options": "Employee",
            "insert_after": "custom_lantern360_reportee_id",
        },
    ]
}

scheduler_events = {
    "daily": [
        "lantern360_integration.lantern360_integration.tasks.refresh_lantern360_token",
    ]
}

fixtures = [
    {"dt": "Custom Field", "filters": [["module", "=", "Lantern360 Integration"]]},
    {"dt": "Client Script", "filters": [["module", "=", "Lantern360 Integration"]]},
]
