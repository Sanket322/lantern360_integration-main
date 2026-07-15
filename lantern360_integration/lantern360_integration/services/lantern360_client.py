import json
import frappe
import requests
from frappe.utils import now_datetime, add_to_date, get_datetime


def get_settings():
    """Returns the Lantern360 Settings singleton doc."""
    return frappe.get_single("Lantern360 Settings")


def _get_department_id(department_name):
    """Looks up Lantern360 department ID from Department name.
    Maps ERP Department names to Lantern360 numeric IDs."""
    if not department_name:
        return 1
    # Try to parse old format "3 - HR" for backward compatibility
    try:
        return int(department_name.split(" - ")[0])
    except (ValueError, IndexError, AttributeError):
        pass
    # Map department names to Lantern360 IDs
    dept_map = {
        "Sales": 1,
        "Procurement": 2,
        "HR": 3,
        "Human Resources": 3,
        "Other": 4,
        "I.C.S & Certification": 5,
        "QC": 8,
    }
    return dept_map.get(department_name, 1)


def _get_zone_id(zone_name):
    """Looks up Lantern360 numeric zone ID from Lanten Zone doctype."""
    if not zone_name:
        return None
    # Try old format "1 - North Zone" for backward compatibility
    try:
        return int(zone_name.split(" - ")[0])
    except (ValueError, IndexError, AttributeError):
        pass
    # Look up from Lanten Zone doctype
    zone_id = frappe.db.get_value("Lanten Zone", zone_name, "lantern360_zone_id")
    return zone_id


def get_valid_token():
    """Returns a valid access token, refreshing if expired or missing."""
    settings = get_settings()
    if settings.access_token and settings.token_expiry:
        expiry = get_datetime(settings.token_expiry)
        buffer_time = add_to_date(now_datetime(), minutes=5)
        if expiry > buffer_time:
            return settings.access_token

    token = _refresh_token()
    return token


def _refresh_token():
    """Authenticates with Lantern360 and returns a new access token."""
    settings = get_settings()
    url = f"{settings.base_url.rstrip('/')}/api/auth/login"
    payload = {
        "email": settings.admin_email,
        "password": settings.get_password("admin_password"),
    }

    try:
        response = requests.post(url, json=payload, timeout=30)
        response.raise_for_status()
        data = response.json()
        token = data["tokens"]["access"]

        token_expiry = add_to_date(now_datetime(), hours=23)
        frappe.db.set_value(
            "Lantern360 Settings",
            "Lantern360 Settings",
            {
                "access_token": token,
                "token_expiry": token_expiry,
            },
        )
        frappe.db.commit()

        frappe.get_doc(
            {
                "doctype": "Lantern360 Sync Log",
                "log_type": "Token Refresh",
                "status": "Success",
                "request_payload": json.dumps({"email": settings.admin_email}),
                "response_payload": json.dumps({"token_preview": token[:50] + "..."}),
                "synced_at": now_datetime(),
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()

        return token
    except Exception as e:
        frappe.log_error(
            title="Lantern360 Token Refresh Failed",
            message=str(e),
        )
        frappe.get_doc(
            {
                "doctype": "Lantern360 Sync Log",
                "log_type": "Token Refresh",
                "status": "Failed",
                "error_message": str(e),
                "synced_at": now_datetime(),
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()
        frappe.throw(f"Failed to authenticate with Lantern360: {e}")


def register_employee_in_lantern360(employee_name=None, employee_doc=None):
    """Registers an ERPNext employee in Lantern360."""
    if employee_doc is None:
        employee_doc = frappe.get_doc("Employee", employee_name)

    token = get_valid_token()
    settings = get_settings()

    username = employee_doc.name.lower().replace(" ", ".")
    email = (
        employee_doc.prefered_email
        or employee_doc.company_email
        or employee_doc.personal_email
        or employee_doc.user_id
    )
    if not email:
        frappe.db.set_value("Employee", employee_doc.name, "custom_lantern360_sync_status", "Failed")
        frappe.get_doc({
            "doctype": "Lantern360 Sync Log",
            "log_type": "Employee Sync",
            "status": "Failed",
            "employee_code": employee_doc.name,
            "employee": employee_doc.name,
            "error_message": f"Employee {employee_doc.name} ({employee_doc.employee_name}) has no email address. Please add an email before syncing.",
            "synced_at": now_datetime(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        return
    mobile = (
        employee_doc.cell_number
        or getattr(employee_doc, "personal_mobile_no", None)
        or "0000000000"
    )
    birth_date = (
        str(employee_doc.date_of_birth) if employee_doc.date_of_birth else None
    )

    lantern_role = getattr(employee_doc, "custom_lantern360_role", None) or "Fieldemployee"
    lantern_dept_id = _get_department_id(
        getattr(employee_doc, "custom_lantern360_department_id", None)
    )
    lantern_zone_id = _get_zone_id(
        getattr(employee_doc, "custom_lantern360_zone_id", None)
    )

    if not lantern_zone_id:
        frappe.db.set_value("Employee", employee_doc.name, "custom_lantern360_sync_status", "Failed")
        frappe.get_doc({
            "doctype": "Lantern360 Sync Log",
            "log_type": "Employee Sync",
            "status": "Failed",
            "employee_code": employee_doc.name,
            "employee": employee_doc.name,
            "error_message": f"Employee {employee_doc.name} ({employee_doc.employee_name}) has no Lantern360 Zone selected. Please set a zone before syncing.",
            "synced_at": now_datetime(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        return

    payload = {
        "username": username,
        "firstName": employee_doc.first_name,
        "lastName": employee_doc.last_name or "",
        "email": email,
        "password": f"Lantern@{employee_doc.name}",
        "role": lantern_role,
        "employeeCode": employee_doc.name,
        "departmentId": lantern_dept_id,
        "mobileNo": mobile,
        "birthDate": birth_date,
        "address": employee_doc.permanent_address or None,
        "allocatedArea": "General",
        "zoneId": lantern_zone_id,
        "reporteeEmployeeCode": employee_doc.custom_lantern360_reportee_id or "",
        "hrManagerEmployeeCode": employee_doc.custom_lantern360_hr_manager_id or "",
        "designation": employee_doc.designation or "Field Employee",
        "joiningDate": str(employee_doc.date_of_joining),
        "employmentType": "Permanent",
    }

    url = f"{settings.base_url.rstrip('/')}/api/auth/register"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        response_data = response.json() if response.text else {}

        if response.status_code in (200, 201):
            lantern_user_id = str(
                response_data.get("user", {}).get("id", response_data.get("id", ""))
            )
            frappe.db.set_value(
                "Employee",
                employee_doc.name,
                {
                    "custom_lantern360_user_id": lantern_user_id,
                    "custom_lantern360_sync_status": "Synced",
                    "custom_lantern360_synced_on": now_datetime(),
                },
            )

            frappe.get_doc(
                {
                    "doctype": "Lantern360 Sync Log",
                    "log_type": "Employee Sync",
                    "status": "Success",
                    "employee_code": employee_doc.name,
                    "employee": employee_doc.name,
                    "lantern360_user_id": lantern_user_id,
                    "request_payload": json.dumps(payload),
                    "response_payload": json.dumps(response_data),
                    "synced_at": now_datetime(),
                }
            ).insert(ignore_permissions=True)
            frappe.db.commit()
        else:
            error_msg = response_data.get("message", response.text)

            # Handle duplicate employee — Lantern360 returns error if employee already exists
            is_duplicate = "already present" in str(error_msg).lower() or "already exist" in str(error_msg).lower()

            if is_duplicate:
                lantern_user_id = str(
                    response_data.get("user", {}).get("id", response_data.get("id", ""))
                ) or ""
                frappe.db.set_value(
                    "Employee",
                    employee_doc.name,
                    {
                        "custom_lantern360_user_id": lantern_user_id,
                        "custom_lantern360_sync_status": "Synced",
                        "custom_lantern360_synced_on": now_datetime(),
                    },
                )
                frappe.get_doc(
                    {
                        "doctype": "Lantern360 Sync Log",
                        "log_type": "Employee Sync",
                        "status": "Success",
                        "employee_code": employee_doc.name,
                        "employee": employee_doc.name,
                        "lantern360_user_id": lantern_user_id,
                        "request_payload": json.dumps(payload),
                        "response_payload": json.dumps(response_data),
                        "error_message": f"Already registered in Lantern360: {error_msg}",
                        "synced_at": now_datetime(),
                    }
                ).insert(ignore_permissions=True)
                frappe.db.commit()
            else:
                frappe.db.set_value(
                    "Employee",
                    employee_doc.name,
                    "custom_lantern360_sync_status",
                    "Failed",
                )
                frappe.get_doc(
                    {
                        "doctype": "Lantern360 Sync Log",
                        "log_type": "Employee Sync",
                        "status": "Failed",
                        "employee_code": employee_doc.name,
                        "employee": employee_doc.name,
                        "request_payload": json.dumps(payload),
                        "response_payload": json.dumps(response_data),
                        "error_message": str(error_msg),
                        "synced_at": now_datetime(),
                    }
                ).insert(ignore_permissions=True)
                frappe.db.commit()
                frappe.log_error(
                    title=f"Lantern360 Employee Sync Failed: {employee_doc.name}",
                    message=str(error_msg),
                )
    except Exception as e:
        frappe.db.set_value(
            "Employee",
            employee_doc.name,
            "custom_lantern360_sync_status",
            "Failed",
        )
        frappe.get_doc(
            {
                "doctype": "Lantern360 Sync Log",
                "log_type": "Employee Sync",
                "status": "Failed",
                "employee_code": employee_doc.name,
                "employee": employee_doc.name,
                "request_payload": json.dumps(payload),
                "error_message": str(e),
                "synced_at": now_datetime(),
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()
        frappe.log_error(
            title=f"Lantern360 Employee Sync Error: {employee_doc.name}",
            message=str(e),
        )


def get_all_employees_for_lantern360():
    """Returns list of all active employees formatted for Lantern360."""
    employees = frappe.get_all(
        "Employee",
        filters={"status": "Active"},
        fields=["name"],
        limit_page_length=0,
    )

    result = []
    for emp in employees:
        doc = frappe.get_doc("Employee", emp.name)
        username = doc.name.lower().replace(" ", ".")
        email = doc.prefered_email or doc.company_email or doc.personal_email
        if not email:
            continue
        mobile = (
            doc.cell_number
            or getattr(doc, "personal_mobile_no", None)
            or "0000000000"
        )
        birth_date = str(doc.date_of_birth) if doc.date_of_birth else None

        lantern_role = getattr(doc, "custom_lantern360_role", None) or "Fieldemployee"
        lantern_dept_id = _get_department_id(getattr(doc, "custom_lantern360_department_id", None))

        result.append(
            {
                "username": username,
                "firstName": doc.first_name,
                "lastName": doc.last_name or "",
                "email": email,
                "password": f"Lantern@{doc.name}",
                "role": lantern_role.lower(),
                "employeeCode": doc.name,
                "departmentId": lantern_dept_id,
                "mobileNo": mobile,
                "birthDate": birth_date,
                "address": doc.permanent_address or None,
                "allocatedArea": "General",
                "zoneId": doc.custom_lantern360_zone_id or 1,
                "reporteeId": doc.custom_lantern360_reportee_id or 1,
                "hrManagerId": doc.custom_lantern360_hr_manager_id or 1,
                "designation": doc.designation or "Field Employee",
                "joiningDate": str(doc.date_of_joining),
                "employmentType": "Permanent",
            }
        )

    return result


def create_zone_in_lantern360(zone_name=None, zone_doc=None):
    """Push a newly-created Lanten Zone to Lantern360 via POST /api/auth/create-zones.
    Skips if the zone already has lantern360_zone_id (meaning it came from Lantern360)."""
    try:
        if zone_doc is None:
            zone_doc = frappe.get_doc("Lanten Zone", zone_name)

        if zone_doc.lantern360_zone_id:
            return

        settings = get_settings()
        token = get_valid_token()

        url = f"{settings.base_url.rstrip('/')}/api/auth/create-zones"
        payload = {
            "name": zone_doc.zone_name,
            "area": zone_doc.area or "",
            "city": zone_doc.city or "",
            "state": zone_doc.state or "",
            "pincode": zone_doc.pincode or "",
            "description": zone_doc.description or "",
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        response = requests.post(url, json=payload, headers=headers, timeout=30)
        response_data = {}
        try:
            response_data = response.json()
        except Exception:
            response_data = {"text": response.text[:500]}

        if 200 <= response.status_code < 300 and response_data.get("success"):
            data = response_data.get("data", {}) or {}
            frappe.db.set_value(
                "Lanten Zone",
                zone_doc.name,
                {
                    "lantern360_zone_id": data.get("id"),
                    "zone_code": data.get("zoneId", ""),
                    "is_active": 1 if data.get("isActive") else 0,
                },
                update_modified=False,
            )
            frappe.db.commit()

            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Zone Sync",
                "status": "Success",
                "request_payload": json.dumps(payload),
                "response_payload": json.dumps(response_data),
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
        else:
            error_msg = response_data.get("message") or response.text
            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Zone Sync",
                "status": "Failed",
                "request_payload": json.dumps(payload),
                "response_payload": json.dumps(response_data),
                "error_message": str(error_msg),
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
            frappe.log_error(
                title=f"Lantern360 Zone Push Failed: {zone_doc.name}",
                message=str(error_msg),
            )
    except Exception as e:
        try:
            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Zone Sync",
                "status": "Failed",
                "error_message": str(e),
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
        except Exception:
            pass
        frappe.log_error(
            title=f"Lantern360 Zone Push Error: {zone_name or (zone_doc and zone_doc.name)}",
            message=frappe.get_traceback(),
        )


def notify_leave_status(leave_application_name):
    """Notify Lantern360 when a Leave Application is approved or rejected.
    Non-blocking: errors logged but never raised."""
    try:
        settings = get_settings()
        if not settings.get("enable_leave_sync"):
            return

        leave_app = frappe.get_doc("Leave Application", leave_application_name)

        if getattr(leave_app, "custom_leave_source_system", None) != "Lantern360":
            return
        if not getattr(leave_app, "custom_lantern360_leave_id", None):
            return
        if getattr(leave_app, "custom_lantern360_callback_sent", 0):
            return

        callback_url = settings.get("leave_status_callback_url")
        if not callback_url:
            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Leave Status Callback",
                "status": "Failed",
                "employee_code": leave_app.employee,
                "employee": leave_app.employee,
                "error_message": "leave_status_callback_url not configured",
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
            return

        status = "Approved" if leave_app.docstatus == 1 and leave_app.status == "Approved" else (
            "Rejected" if leave_app.status == "Rejected" or leave_app.docstatus == 2 else leave_app.status
        )

        approver_name = leave_app.leave_approver or ""
        if leave_app.leave_approver:
            emp_name = frappe.db.get_value(
                "Employee",
                {"user_id": leave_app.leave_approver},
                "employee_name",
            )
            if emp_name:
                approver_name = emp_name

        payload = {
            "employeeCode": leave_app.employee,
            "lantern360LeaveId": leave_app.custom_lantern360_leave_id,
            "leaveType": leave_app.leave_type,
            "fromDate": str(leave_app.from_date),
            "toDate": str(leave_app.to_date),
            "totalDays": float(leave_app.total_leave_days or 0),
            "status": status,
            "approverName": approver_name,
            "processedOn": now_datetime().isoformat(),
            "remarks": leave_app.status or "",
        }

        headers = {"Content-Type": "application/json"}
        try:
            token = get_valid_token()
            if token:
                headers["Authorization"] = f"Bearer {token}"
        except Exception:
            pass

        try:
            response = requests.post(callback_url, json=payload, headers=headers, timeout=30)
            ok = 200 <= response.status_code < 300
            response_body = {}
            try:
                response_body = response.json()
            except Exception:
                response_body = {"text": response.text[:500]}

            if ok:
                frappe.db.set_value(
                    "Leave Application",
                    leave_app.name,
                    "custom_lantern360_callback_sent",
                    1,
                    update_modified=False,
                )
                frappe.db.commit()

            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Leave Status Callback",
                "status": "Success" if ok else "Failed",
                "employee_code": leave_app.employee,
                "employee": leave_app.employee,
                "request_payload": json.dumps(payload),
                "response_payload": json.dumps(response_body),
                "error_message": None if ok else f"HTTP {response.status_code}",
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
        except Exception as e:
            frappe.get_doc({
                "doctype": "Lantern360 Sync Log",
                "log_type": "Leave Status Callback",
                "status": "Failed",
                "employee_code": leave_app.employee,
                "employee": leave_app.employee,
                "request_payload": json.dumps(payload),
                "error_message": str(e),
                "synced_at": now_datetime(),
            }).insert(ignore_permissions=True)
            frappe.db.commit()
            frappe.log_error(
                title=f"Lantern360 Leave Callback Failed: {leave_app.name}",
                message=frappe.get_traceback(),
            )
    except Exception:
        frappe.log_error(
            title=f"Lantern360 notify_leave_status Error: {leave_application_name}",
            message=frappe.get_traceback(),
        )


def create_erpnext_checkin(employee_code, action, timestamp, location, latitude, longitude):
    """Creates an Employee Checkin record in ERPNext from Lantern360 attendance data."""
    if not frappe.db.exists("Employee", employee_code):
        raise ValueError(f"Employee not found: {employee_code}")

    log_type = "IN" if action == "check_in" else "OUT"
    checkin_time = get_datetime(timestamp)

    # Check for duplicate within 60 seconds
    existing = frappe.db.sql(
        """
        SELECT name FROM `tabEmployee Checkin`
        WHERE employee = %s
        AND ABS(TIMESTAMPDIFF(SECOND, time, %s)) <= 60
        AND log_type = %s
        LIMIT 1
        """,
        (employee_code, checkin_time, log_type),
        as_dict=True,
    )
    if existing:
        return existing[0].name

    checkin = frappe.get_doc(
        {
            "doctype": "Employee Checkin",
            "employee": employee_code,
            "log_type": log_type,
            "time": checkin_time,
            "device_id": "Lantern360",
            "latitude": latitude,
            "longitude": longitude,
        }
    )
    checkin.insert(ignore_permissions=True)
    frappe.db.commit()
    return checkin.name
