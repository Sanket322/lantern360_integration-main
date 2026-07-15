import json
import frappe
import requests
from frappe.utils import now_datetime, get_datetime, cint, getdate, date_diff, flt

from lantern360_integration.lantern360_integration.services.lantern360_client import (
    register_employee_in_lantern360,
    create_erpnext_checkin,
    _refresh_token,
    _get_department_id,
    _get_zone_id,
)


def _validate_api_key():
    """Validate the X-API-Key header against Lantern360 Settings and elevate.

    The endpoints in this module are decorated with ``allow_guest=True`` so
    they can be called from Lantern360's mobile app with only a shared
    secret. That secret IS the authentication, so once the key matches we
    switch the request's user context away from ``Guest`` — otherwise
    every downstream ``frappe.db.get_value("Employee", ...)`` and
    ``frappe.new_doc("Leave Application")`` fails with:

        "User Guest does not have doctype access via role permission for
         document Employee"

    The service user defaults to ``Administrator`` (the only account that
    reliably has access to every doctype Lantern360 touches — HR, checkins,
    leaves, employees). Sites can override this by setting
    ``lantern360_service_user`` in ``site_config.json`` if they want to
    reduce the blast radius later.
    """
    api_key = frappe.request.headers.get("X-API-Key")
    settings = frappe.get_single("Lantern360 Settings")

    if not settings.erp_api_key:
        frappe.throw("ERP API Key not configured in Lantern360 Settings", frappe.AuthenticationError)

    if api_key != settings.erp_api_key:
        frappe.throw("Invalid API Key", frappe.AuthenticationError)

    service_user = frappe.conf.get("lantern360_service_user") or "Administrator"
    if frappe.session.user != service_user:
        frappe.set_user(service_user)

    return True


@frappe.whitelist(allow_guest=False)
def get_all_employees(page=1, page_size=100):
    """Bulk Employee Fetch API for Lantern360.
    - Returns only Active employees
    - Preserves the original Lantern360-shaped fields (employeeCode, firstName, etc.)
    - Merges all raw Employee doctype fields on top (isActive, custom_*, bank_*, ...)
    """
    page = cint(page) or 1
    page_size = cint(page_size) or 100

    filters = {"status": "Active"}

    total = frappe.db.count("Employee", filters)
    start = (page - 1) * page_size

    employees = frappe.get_all(
        "Employee",
        filters=filters,
        fields=["*"],
        start=start,
        page_length=page_size,
        order_by="creation desc",
    )

    result = []
    for emp in employees:
        email = (
            emp.get("user_id")
            or emp.get("prefered_email")
            or emp.get("company_email")
            or emp.get("personal_email")
        )

        department = emp.get("custom_lantern360_department_id") or ""

        zone_id = None
        if emp.get("custom_lantern360_zone_id"):
            zone_id = frappe.db.get_value(
                "Lanten Zone", emp["custom_lantern360_zone_id"], "lantern360_zone_id"
            )

        reportee_code = emp.get("custom_lantern360_reportee_id") or ""
        hr_manager_code = emp.get("custom_lantern360_hr_manager_id") or ""
        username = (emp.get("name") or "").lower().replace(" ", ".")
        mobile = emp.get("cell_number") or ""
        lantern_role = emp.get("custom_lantern360_role") or ""

        item = dict(emp)

        for k, v in list(item.items()):
            if hasattr(v, "isoformat"):
                item[k] = v.isoformat() if hasattr(v, "hour") else str(v)

        item.update({
            "employeeCode": emp.get("name"),
            "username": username,
            "firstName": emp.get("first_name"),
            "lastName": emp.get("last_name") or "",
            "email": email,
            "password": f"Lantern@{emp.get('name')}",
            "mobileNo": mobile,
            "designation": emp.get("designation") or "Field Employee",
            "joiningDate": str(emp.get("date_of_joining")) if emp.get("date_of_joining") else None,
            "employmentType": "Permanent",
            "role": lantern_role,
            "department": department,
            "zoneId": zone_id,
            "reporteeEmployeeCode": reportee_code,
            "hrManagerEmployeeCode": hr_manager_code,
            "allocatedArea": "General",
            "birthDate": str(emp.get("date_of_birth")) if emp.get("date_of_birth") else None,
            "address": emp.get("permanent_address") or None,
            "lantern360UserId": emp.get("custom_lantern360_user_id") or None,
            "lantern360SyncStatus": emp.get("custom_lantern360_sync_status") or "Not Synced",
            "isActive": (emp.get("status") == "Active"),
        })
        result.append(item)

    return {
        "status": "success",
        "total": total,
        "page": page,
        "page_size": page_size,
        "count": len(result),
        "employees": result,
    }


@frappe.whitelist(allow_guest=False)
def get_all_roles():
    """Returns all Designations (roles) from ERP."""
    roles = frappe.get_all("Designation", pluck="name", order_by="name asc")
    return {
        "status": "success",
        "total": len(roles),
        "roles": roles,
    }


@frappe.whitelist(allow_guest=False)
def get_all_departments():
    """Returns all Departments from ERP."""
    departments = frappe.get_all(
        "Department",
        filters={"is_group": 0},
        fields=["name", "department_name", "company"],
        order_by="name asc",
    )
    return {
        "status": "success",
        "total": len(departments),
        "departments": [
            {
                "name": d.name,
                "departmentName": d.department_name,
                "company": d.company,
            }
            for d in departments
        ],
    }


@frappe.whitelist()
def fetch_lantern360_zones():
    """Fetch all zones from Lantern360 API and create/update Lanten Zone records."""
    from lantern360_integration.lantern360_integration.services.lantern360_client import (
        get_valid_token,
        get_settings,
    )

    token = get_valid_token()
    settings = get_settings()
    url = f"{settings.base_url.rstrip('/')}/api/auth/zones"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    data = response.json()

    zones = data.get("data", [])
    created = 0
    updated = 0

    for zone in zones:
        zone_name = zone.get("name", "").strip()
        if not zone_name:
            continue

        if frappe.db.exists("Lanten Zone", zone_name):
            # Update existing
            frappe.db.set_value("Lanten Zone", zone_name, {
                "lantern360_zone_id": zone.get("id"),
                "zone_code": zone.get("zoneId", ""),
                "area": zone.get("area", ""),
                "city": zone.get("city", ""),
                "state": zone.get("state", ""),
                "pincode": zone.get("pincode", ""),
                "description": zone.get("description", ""),
                "is_active": 1 if zone.get("isActive") else 0,
            })
            updated += 1
        else:
            # Create new
            doc = frappe.get_doc({
                "doctype": "Lanten Zone",
                "zone_name": zone_name,
                "lantern360_zone_id": zone.get("id"),
                "zone_code": zone.get("zoneId", ""),
                "area": zone.get("area", ""),
                "city": zone.get("city", ""),
                "state": zone.get("state", ""),
                "pincode": zone.get("pincode", ""),
                "description": zone.get("description", ""),
                "is_active": 1 if zone.get("isActive") else 0,
            })
            doc.insert(ignore_permissions=True)
            created += 1

    frappe.db.commit()
    return {
        "status": "success",
        "message": f"Fetched {len(zones)} zones. Created: {created}, Updated: {updated}",
        "total": len(zones),
        "created": created,
        "updated": updated,
    }


@frappe.whitelist(allow_guest=True)
def receive_attendance(**kwargs):
    """Receives attendance check-in/check-out from Lantern360."""
    # Validate API key
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"status": "error", "message": "Invalid or missing API Key"}

    # Parse request data
    if frappe.request.data:
        data = json.loads(frappe.request.data)
    else:
        data = kwargs

    employee_code = data.get("employeeCode")
    action = data.get("action")
    timestamp = data.get("timestamp")
    location = data.get("location", "")
    latitude = data.get("latitude")
    longitude = data.get("longitude")

    # Validate required fields
    if not employee_code or not action or not timestamp:
        return {
            "status": "error",
            "message": "Missing required fields: employeeCode, action, timestamp",
            "employeeCode": employee_code,
        }

    if action not in ("check_in", "check_out"):
        return {
            "status": "error",
            "message": f"Invalid action: {action}. Must be check_in or check_out",
            "employeeCode": employee_code,
        }

    # Handle zero-padded employee codes from Lantern360
    # e.g., CB00021 → CB21, CB00001 → CB1
    if not frappe.db.exists("Employee", employee_code):
        import re
        match = re.match(r"^([A-Za-z]+)0*(\d+)$", employee_code)
        if match:
            stripped_code = match.group(1) + match.group(2)
            if frappe.db.exists("Employee", stripped_code):
                employee_code = stripped_code

    # Check if employee exists
    if not frappe.db.exists("Employee", employee_code):
        return {
            "status": "error",
            "message": f"Employee not found: {employee_code}",
            "employeeCode": employee_code,
        }

    employee_name = frappe.db.get_value("Employee", employee_code, "name")

    # Create attendance log first (audit trail)
    attendance_log = frappe.get_doc({
        "doctype": "Lantern360 Attendance Log",
        "employee_code": employee_code,
        "employee": employee_name,
        "action": action,
        "timestamp": get_datetime(timestamp),
        "location": location,
        "latitude": latitude,
        "longitude": longitude,
        "processing_status": "Pending",
    })
    attendance_log.insert(ignore_permissions=True)
    frappe.db.commit()

    try:
        checkin_name = create_erpnext_checkin(
            employee_code=employee_code,
            action=action,
            timestamp=timestamp,
            location=location,
            latitude=latitude,
            longitude=longitude,
        )

        attendance_log.processing_status = "Processed"
        attendance_log.erpnext_checkin = checkin_name
        attendance_log.save(ignore_permissions=True)

        # Create sync log
        frappe.get_doc({
            "doctype": "Lantern360 Sync Log",
            "log_type": "Attendance Sync",
            "status": "Success",
            "employee_code": employee_code,
            "employee": employee_name,
            "request_payload": json.dumps(data),
            "response_payload": json.dumps({"checkin": checkin_name}),
            "synced_at": now_datetime(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()

        return {
            "status": "success",
            "message": "Attendance recorded successfully",
            "employeeCode": employee_code,
            "action": action,
            "erpnextCheckin": checkin_name,
            "timestamp": timestamp,
        }
    except Exception as e:
        attendance_log.processing_status = "Failed"
        attendance_log.error_message = str(e)
        attendance_log.save(ignore_permissions=True)

        frappe.get_doc({
            "doctype": "Lantern360 Sync Log",
            "log_type": "Attendance Sync",
            "status": "Failed",
            "employee_code": employee_code,
            "employee": employee_name,
            "request_payload": json.dumps(data),
            "error_message": str(e),
            "synced_at": now_datetime(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()

        frappe.log_error(
            title=f"Lantern360 Attendance Error: {employee_code}",
            message=str(e),
        )

        return {
            "status": "error",
            "message": str(e),
            "employeeCode": employee_code,
        }


@frappe.whitelist()
def sync_employee_to_lantern360(employee_name):
    """Manually sync a single employee to Lantern360."""
    try:
        register_employee_in_lantern360(employee_name=employee_name)
        employee = frappe.get_doc("Employee", employee_name)

        if employee.custom_lantern360_sync_status == "Synced":
            return {
                "status": "success",
                "message": f"Employee {employee_name} synced successfully",
                "lantern360_user_id": employee.custom_lantern360_user_id,
                "sync_status": employee.custom_lantern360_sync_status,
            }
        else:
            # Get the latest sync log error message for this employee
            error_msg = frappe.db.get_value(
                "Lantern360 Sync Log",
                {"employee": employee_name, "status": "Failed"},
                "error_message",
                order_by="synced_at desc",
            ) or "Sync failed. Please check employee Lantern360 fields."
            return {
                "status": "error",
                "message": error_msg,
                "employee_name": employee_name,
            }
    except Exception as e:
        return {
            "status": "error",
            "message": str(e),
            "employee_name": employee_name,
        }


@frappe.whitelist()
def trigger_bulk_sync():
    """Triggers bulk employee sync in background."""
    frappe.enqueue(
        "lantern360_integration.lantern360_integration.tasks.bulk_sync_employees",
        queue="long",
        timeout=3600,
    )
    return {
        "status": "queued",
        "message": "Bulk sync started in background",
    }


def _resolve_employee(employee_code):
    """Resolve Employee by code, handling zero-padded variants (CB00021 -> CB21)."""
    if not employee_code:
        return None
    if frappe.db.exists("Employee", employee_code):
        return employee_code
    import re
    match = re.match(r"^([A-Za-z]+)0*(\d+)$", str(employee_code))
    if match:
        stripped = match.group(1) + match.group(2)
        if frappe.db.exists("Employee", stripped):
            return stripped
    return None


def _get_leave_approver(employee_id):
    """Get leave approver for employee."""
    approver = frappe.db.get_value("Employee", employee_id, "leave_approver")
    if approver:
        return approver
    department = frappe.db.get_value("Employee", employee_id, "department")
    if department:
        approver = frappe.db.get_value(
            "Department Approver",
            {"parent": department, "parentfield": "leave_approvers"},
            "approver",
        )
        if approver:
            return approver
    return None


def _current_fiscal_year():
    """Return the current fiscal year name."""
    try:
        from erpnext.accounts.utils import get_fiscal_year
        fy = get_fiscal_year(frappe.utils.nowdate())
        return fy[0] if fy else None
    except Exception:
        return frappe.defaults.get_defaults().get("fiscal_year")


def _log_leave_sync(log_type, status, employee_code, employee, request_payload=None,
                    response_payload=None, error_message=None):
    """Create a Lantern360 Sync Log entry for leave operations."""
    try:
        frappe.get_doc({
            "doctype": "Lantern360 Sync Log",
            "log_type": log_type,
            "status": status,
            "employee_code": employee_code,
            "employee": employee,
            "request_payload": json.dumps(request_payload) if request_payload else None,
            "response_payload": json.dumps(response_payload) if response_payload else None,
            "error_message": error_message,
            "synced_at": now_datetime(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.log_error(
            title="Lantern360 Leave Sync Log Failed",
            message=frappe.get_traceback(),
        )


@frappe.whitelist(allow_guest=True)
def get_leave_balance(employee_code=None, leave_type=None, **kwargs):
    """GET leave balance and allocation for an employee.
    Query params: employee_code (required), leave_type (optional)
    Auth: X-API-Key header
    """
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    leave_type_filter = leave_type

    if not employee_code:
        frappe.local.response["http_status_code"] = 400
        return {"success": False, "error": "employee_code is required"}

    employee_id = _resolve_employee(employee_code)
    if not employee_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {employee_code}"}

    employee_doc = frappe.db.get_value(
        "Employee", employee_id, ["employee_name"], as_dict=True
    )
    fiscal_year = _current_fiscal_year()

    fy_start = fy_end = None
    if fiscal_year:
        fy_start, fy_end = frappe.db.get_value(
            "Fiscal Year", fiscal_year, ["year_start_date", "year_end_date"]
        ) or (None, None)

    alloc_filters = {"employee": employee_id, "docstatus": 1}
    if fy_start and fy_end:
        alloc_filters["from_date"] = [">=", fy_start]
        alloc_filters["to_date"] = ["<=", fy_end]
    if leave_type_filter:
        alloc_filters["leave_type"] = leave_type_filter

    allocations = frappe.get_all(
        "Leave Allocation",
        filters=alloc_filters,
        fields=["leave_type", "total_leaves_allocated"],
    )

    allocated_map = {}
    for alloc in allocations:
        allocated_map.setdefault(alloc.leave_type, 0)
        allocated_map[alloc.leave_type] += flt(alloc.total_leaves_allocated)

    app_filters = {"employee": employee_id, "docstatus": ["!=", 2]}
    if fy_start and fy_end:
        app_filters["from_date"] = [">=", fy_start]
        app_filters["to_date"] = ["<=", fy_end]
    if leave_type_filter:
        app_filters["leave_type"] = leave_type_filter

    applications = frappe.get_all(
        "Leave Application",
        filters=app_filters,
        fields=["leave_type", "total_leave_days", "status", "docstatus"],
    )

    used_map = {}
    pending_map = {}
    for app in applications:
        lt = app.leave_type
        days = flt(app.total_leave_days)
        if app.docstatus == 1 and app.status == "Approved":
            used_map[lt] = used_map.get(lt, 0) + days
        elif app.docstatus == 0 and app.status == "Open":
            pending_map[lt] = pending_map.get(lt, 0) + days

    leave_types = set(allocated_map.keys()) | set(used_map.keys()) | set(pending_map.keys())
    balances = []
    for lt in sorted(leave_types):
        total = flt(allocated_map.get(lt, 0))
        used = flt(used_map.get(lt, 0))
        pending = flt(pending_map.get(lt, 0))
        balances.append({
            "leave_type": lt,
            "total_allocated": total,
            "used": used,
            "pending_approval": pending,
            "remaining": total - used - pending,
        })

    response = {
        "success": True,
        "employee_code": employee_id,
        "employee_name": employee_doc.employee_name if employee_doc else employee_id,
        "fiscal_year": fiscal_year,
        "leave_balances": balances,
    }

    _log_leave_sync(
        "Leave Balance Check", "Success",
        employee_id, employee_id,
        request_payload={"employee_code": employee_code, "leave_type": leave_type_filter},
        response_payload=response,
    )

    return response


@frappe.whitelist(allow_guest=True, methods=["POST"])
def receive_leave_application(**kwargs):
    """POST: Receives a leave application submitted from Lantern360 mobile app."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    if frappe.request.data:
        try:
            data = json.loads(frappe.request.data)
        except Exception:
            data = kwargs
    else:
        data = kwargs

    required = ["employeeCode", "leaveType", "fromDate", "toDate", "reason"]
    missing = [f for f in required if not data.get(f)]
    if missing:
        _log_leave_sync("Leave Apply", "Failed", data.get("employeeCode"), None,
                        request_payload=data,
                        error_message=f"Missing required fields: {', '.join(missing)}")
        return {"success": False, "error": f"Missing required fields: {', '.join(missing)}"}

    employee_code = data.get("employeeCode")
    employee_id = _resolve_employee(employee_code)
    if not employee_id:
        _log_leave_sync("Leave Apply", "Failed", employee_code, None,
                        request_payload=data,
                        error_message=f"Employee not found: {employee_code}")
        return {"success": False, "error": f"Employee not found: {employee_code}"}

    leave_type = data.get("leaveType")
    if not frappe.db.exists("Leave Type", leave_type):
        _log_leave_sync("Leave Apply", "Failed", employee_id, employee_id,
                        request_payload=data,
                        error_message=f"Leave Type not found: {leave_type}")
        return {"success": False, "error": f"Leave Type not found: {leave_type}"}

    settings = frappe.get_single("Lantern360 Settings")
    allowed = [x.strip() for x in (settings.allowed_leave_types or "").splitlines() if x.strip()]
    if allowed and leave_type not in allowed:
        _log_leave_sync("Leave Apply", "Failed", employee_id, employee_id,
                        request_payload=data,
                        error_message=f"Leave type '{leave_type}' is not allowed")
        return {"success": False, "error": f"Leave type '{leave_type}' is not allowed"}

    lantern360_leave_id = data.get("lantern360LeaveId")
    if lantern360_leave_id:
        existing = frappe.db.get_value(
            "Leave Application",
            {"custom_lantern360_leave_id": lantern360_leave_id},
            ["name", "status", "total_leave_days"],
            as_dict=True,
        )
        if existing:
            response = {
                "success": True,
                "message": "Leave application already exists (idempotent)",
                "leave_application": existing.name,
                "employee_code": employee_id,
                "status": existing.status,
                "total_days": flt(existing.total_leave_days),
                "lantern360_leave_id": lantern360_leave_id,
            }
            _log_leave_sync("Leave Apply", "Success", employee_id, employee_id,
                            request_payload=data, response_payload=response)
            return response

    from_date = getdate(data.get("fromDate"))
    to_date = getdate(data.get("toDate"))
    if to_date < from_date:
        return {"success": False, "error": "toDate cannot be before fromDate"}

    overlapping = frappe.db.sql(
        """
        SELECT name FROM `tabLeave Application`
        WHERE employee = %s
          AND docstatus != 2
          AND status != 'Rejected'
          AND from_date <= %s
          AND to_date >= %s
        LIMIT 1
        """,
        (employee_id, to_date, from_date),
    )
    if overlapping:
        _log_leave_sync("Leave Apply", "Failed", employee_id, employee_id,
                        request_payload=data,
                        error_message=f"Overlapping leave exists: {overlapping[0][0]}")
        return {"success": False,
                "error": f"An overlapping leave application already exists ({overlapping[0][0]})"}

    try:
        leave_app = frappe.new_doc("Leave Application")
        leave_app.employee = employee_id
        leave_app.leave_type = leave_type
        leave_app.from_date = from_date
        leave_app.to_date = to_date
        leave_app.description = data.get("reason")
        leave_app.status = "Open"
        leave_app.follow_via_email = 0
        leave_app.custom_leave_source_system = "Lantern360"
        leave_app.custom_lantern360_leave_id = lantern360_leave_id

        if data.get("halfDay"):
            leave_app.half_day = 1
            leave_app.half_day_date = getdate(data.get("halfDayDate") or data.get("fromDate"))

        approver = _get_leave_approver(employee_id)
        if approver:
            leave_app.leave_approver = approver

        leave_app.insert(ignore_permissions=True)
        frappe.db.commit()

        response = {
            "success": True,
            "message": "Leave application created successfully",
            "leave_application": leave_app.name,
            "employee_code": employee_id,
            "status": leave_app.status,
            "total_days": flt(leave_app.total_leave_days),
            "lantern360_leave_id": lantern360_leave_id,
        }
        _log_leave_sync("Leave Apply", "Success", employee_id, employee_id,
                        request_payload=data, response_payload=response)
        return response
    except Exception as e:
        frappe.db.rollback()
        err = str(e)
        _log_leave_sync("Leave Apply", "Failed", employee_id, employee_id,
                        request_payload=data, error_message=err)
        frappe.log_error(title=f"Lantern360 Leave Apply Error: {employee_id}",
                         message=frappe.get_traceback())
        return {"success": False, "error": err}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cancel_leave_application(**kwargs):
    """POST: Cancel a pending leave application submitted from Lantern360."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    if frappe.request.data:
        try:
            data = json.loads(frappe.request.data)
        except Exception:
            data = kwargs
    else:
        data = kwargs

    employee_code = data.get("employeeCode")
    lantern360_leave_id = data.get("lantern360LeaveId")
    reason = data.get("reason", "")

    if not employee_code or not lantern360_leave_id:
        return {"success": False,
                "error": "Missing required fields: employeeCode, lantern360LeaveId"}

    caller_id = _resolve_employee(employee_code)
    if not caller_id:
        return {"success": False, "error": f"Employee not found: {employee_code}"}

    # Resolve the leave by lantern360 id alone — the caller may be HR cancelling
    # someone else's leave, so we don't constrain the lookup to caller_id.
    leave_app_name = frappe.db.get_value(
        "Leave Application",
        {"custom_lantern360_leave_id": lantern360_leave_id},
        "name",
    )
    if not leave_app_name:
        _log_leave_sync("Leave Cancel", "Failed", caller_id, caller_id,
                        request_payload=data,
                        error_message=f"Leave Application not found for id {lantern360_leave_id}")
        return {"success": False,
                "error": f"Leave Application not found for lantern360LeaveId {lantern360_leave_id}"}

    leave_app = frappe.get_doc("Leave Application", leave_app_name)

    # Authorisation: employee may cancel own leave; HR-scope may cancel any.
    is_owner = (leave_app.employee == caller_id)
    if not (is_owner or _is_hr_scope(caller_id)):
        _log_leave_sync("Leave Cancel", "Failed", caller_id, caller_id,
                        request_payload=data,
                        error_message=f"{caller_id} not authorised to cancel {lantern360_leave_id}")
        frappe.local.response["http_status_code"] = 403
        return {"success": False,
                "error": f"You are not authorised to cancel leave {lantern360_leave_id}"}

    # Status matrix (FRD §3.6 extended):
    #   Open       (docstatus 0) -> delete draft (today's behaviour)
    #   Approved   (docstatus 1) -> cancel doc (docstatus 2); balance auto-reverses
    #   Rejected   (docstatus 1) -> error (nothing to cancel)
    #   Cancelled  (docstatus 2) -> idempotent success
    if leave_app.docstatus == 2:
        response = {
            "success": True,
            "message": "Leave application already cancelled (idempotent)",
            "leave_application": leave_app_name,
            "employee_code": leave_app.employee,
            "lantern360_leave_id": lantern360_leave_id,
            "reason": reason,
        }
        _log_leave_sync("Leave Cancel", "Success", leave_app.employee, leave_app.employee,
                        request_payload=data, response_payload=response)
        return response

    if leave_app.docstatus == 1 and leave_app.status == "Rejected":
        _log_leave_sync("Leave Cancel", "Failed", leave_app.employee, leave_app.employee,
                        request_payload=data,
                        error_message="Rejected leaves cannot be cancelled")
        return {"success": False,
                "error": "Rejected leave applications cannot be cancelled"}

    try:
        if leave_app.docstatus == 0:
            # Open draft — delete as before.
            frappe.delete_doc("Leave Application", leave_app_name, ignore_permissions=True)
        else:
            # Approved (docstatus 1) — cancel the submitted doc; ERPNext reverses
            # the consumed leave balance automatically.
            leave_app.flags.ignore_permissions = True
            leave_app.cancel()
        frappe.db.commit()
        response = {
            "success": True,
            "message": "Leave application cancelled successfully",
            "leave_application": leave_app_name,
            "employee_code": leave_app.employee,
            "lantern360_leave_id": lantern360_leave_id,
            "reason": reason,
        }
        _log_leave_sync("Leave Cancel", "Success", leave_app.employee, leave_app.employee,
                        request_payload=data, response_payload=response)
        return response
    except Exception as e:
        frappe.db.rollback()
        err = str(e)
        _log_leave_sync("Leave Cancel", "Failed", leave_app.employee, leave_app.employee,
                        request_payload=data, error_message=err)
        return {"success": False, "error": err}


@frappe.whitelist()
def test_connection():
    """Tests connection to Lantern360 by refreshing the token."""
    try:
        token = _refresh_token()
        return {
            "status": "success",
            "message": "Connected to Lantern360 successfully",
            "token_preview": token[:20] + "..." if token else "",
        }
    except Exception as e:
        return {
            "status": "error",
            "message": str(e),
        }


# =============================================================================
# CO1-I47 — Leave management additions (Reportee / Employee / HR)
#
# Implements the client's "Leave API – Required Updates" document. Auth model
# (per the reply doc §6 recommended answers):
#   Q1  caller identity passed in the request; X-API-Key gates access.
#   Q2  HR-scope = Employee code listed in Lantern360 Settings.hr_employee_codes
#       (or whose custom_lantern360_role is HR/Admin).
#   Q3  reportee = direct reports by default; ?include_indirect=true walks tree.
#   Q5  modify allowed only while status = Open.
#   Q6  date filters use overlap semantics on the leave's [from_date, to_date].
# =============================================================================

# Canonical fields pulled from every Leave Application for list responses.
_LEAVE_FIELDS = [
    "name", "custom_lantern360_leave_id", "employee", "employee_name",
    "leave_type", "from_date", "to_date", "total_leave_days",
    "half_day", "half_day_date", "status", "docstatus", "description",
    "leave_approver", "creation", "modified",
]


def _parse_body(kwargs):
    """Read JSON body if present, else fall back to kwargs.

    Guarded so it is safe in test context where frappe.request is unbound.
    """
    try:
        if frappe.request and frappe.request.data:
            return json.loads(frappe.request.data)
    except Exception:
        pass
    return kwargs


def _normalize_status(status):
    """Map the client's vocabulary to ERPNext's canonical status value.
    'Pending' -> 'Open'. Returns None when no status is supplied."""
    if not status:
        return None
    mapping = {
        "pending": "Open", "open": "Open",
        "approved": "Approved", "rejected": "Rejected",
        "cancelled": "Cancelled", "canceled": "Cancelled",
    }
    return mapping.get(str(status).strip().lower(), status)


def _effective_status(row):
    """Derive the status a mobile client should see from docstatus + status."""
    if cint(row.get("docstatus")) == 2:
        return "Cancelled"
    return row.get("status") or "Open"


def _leave_row(row):
    """Shape one Leave Application dict into the API response row."""
    approver_name = None
    if row.get("leave_approver"):
        approver_name = frappe.db.get_value(
            "Employee", {"user_id": row["leave_approver"]}, "employee_name"
        ) or row.get("leave_approver")
    status = _effective_status(row)
    approved_on = None
    if status == "Approved" and row.get("modified"):
        approved_on = row["modified"].isoformat() if hasattr(row["modified"], "isoformat") else str(row["modified"])
    return {
        "leave_application": row.get("name"),
        "lantern360_leave_id": row.get("custom_lantern360_leave_id"),
        "employee_code": row.get("employee"),
        "employee_name": row.get("employee_name"),
        "leave_type": row.get("leave_type"),
        "from_date": str(row.get("from_date")) if row.get("from_date") else None,
        "to_date": str(row.get("to_date")) if row.get("to_date") else None,
        "total_days": flt(row.get("total_leave_days")),
        "half_day": bool(cint(row.get("half_day"))),
        "half_day_date": str(row.get("half_day_date")) if row.get("half_day_date") else None,
        "status": status,
        "reason": row.get("description"),
        "applied_on": row["creation"].isoformat() if row.get("creation") and hasattr(row["creation"], "isoformat") else (str(row.get("creation")) if row.get("creation") else None),
        "approver_name": approver_name,
        "approved_on": approved_on,
    }


def _is_hr_scope(employee_id):
    """True if the employee is an HR-scope caller (Settings list or lantern role)."""
    if not employee_id:
        return False
    settings = frappe.get_single("Lantern360 Settings")
    hr_codes = {
        _resolve_employee(x.strip()) or x.strip()
        for x in (getattr(settings, "hr_employee_codes", "") or "").splitlines()
        if x.strip()
    }
    if employee_id in hr_codes:
        return True
    role = (frappe.db.get_value("Employee", employee_id, "custom_lantern360_role") or "").strip().lower()
    return role in ("hr", "admin", "hr manager", "hradmin", "hr admin")


def _direct_report_ids(manager_id):
    """Employee ids that report to manager_id. Prefers the lantern360 reportee
    mapping; falls back to the standard reports_to field."""
    ids = set()
    for fld in ("custom_lantern360_reportee_id", "reports_to"):
        try:
            ids.update(frappe.get_all("Employee", filters={fld: manager_id}, pluck="name"))
        except Exception:
            continue
    ids.discard(manager_id)
    return ids


def _all_report_ids(manager_id, _seen=None):
    """Full reporting tree under manager_id."""
    if _seen is None:
        _seen = set()
    result = set()
    for emp in _direct_report_ids(manager_id):
        if emp in _seen:
            continue
        _seen.add(emp)
        result.add(emp)
        result |= _all_report_ids(emp, _seen)
    return result


def _query_leaves(employee_ids, status=None, from_date=None, to_date=None, limit=50):
    """Core list query shared by the three listing endpoints.

    `employee_ids` is an iterable of Employee names, or None for 'all employees'
    (HR scope). Status maps Pending->Open. Dates use overlap semantics on the
    leave's [from_date, to_date] window.
    """
    conditions = ["1=1"]
    params = {}

    if employee_ids is not None:
        ids = list(employee_ids)
        if not ids:
            return []
        conditions.append("la.employee IN %(emps)s")
        params["emps"] = tuple(ids)

    norm = _normalize_status(status)
    if norm == "Open":
        conditions.append("la.docstatus = 0 AND la.status = 'Open'")
    elif norm in ("Approved", "Rejected"):
        conditions.append("la.docstatus = 1 AND la.status = %(st)s")
        params["st"] = norm
    elif norm == "Cancelled":
        conditions.append("la.docstatus = 2")
    else:
        conditions.append("la.docstatus < 3")

    # Overlap: leave.from_date <= to_date AND leave.to_date >= from_date
    if from_date:
        conditions.append("la.to_date >= %(fd)s")
        params["fd"] = getdate(from_date)
    if to_date:
        conditions.append("la.from_date <= %(td)s")
        params["td"] = getdate(to_date)

    where = " AND ".join(conditions)
    field_list = ", ".join(f"la.{f}" for f in _LEAVE_FIELDS)
    rows = frappe.db.sql(
        f"""
        SELECT {field_list}
        FROM `tabLeave Application` la
        WHERE {where}
        ORDER BY la.from_date DESC, la.name DESC
        LIMIT %(lim)s
        """,
        {**params, "lim": cint(limit) or 50},
        as_dict=True,
    )
    return [_leave_row(r) for r in rows]


@frappe.whitelist(allow_guest=True)
def list_leaves_for_reportee(manager_employee_code=None, status=None,
                             from_date=None, to_date=None,
                             include_indirect=None, limit=50, **kwargs):
    """GET: list leaves of employees reporting to a manager. FRD §3.1.
    Query: manager_employee_code (req), status, from_date, to_date,
           include_indirect (default false), limit."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    if not manager_employee_code:
        frappe.local.response["http_status_code"] = 400
        return {"success": False, "error": "manager_employee_code is required"}

    manager_id = _resolve_employee(manager_employee_code)
    if not manager_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {manager_employee_code}"}

    include_indirect_bool = str(include_indirect or "").strip().lower() in ("1", "true", "yes")
    report_ids = _all_report_ids(manager_id) if include_indirect_bool else _direct_report_ids(manager_id)

    leaves = _query_leaves(
        report_ids,
        status=status,
        from_date=from_date,
        to_date=to_date,
        limit=limit or 50,
    )
    return {
        "success": True,
        "manager_employee_code": manager_id,
        "total": len(leaves),
        "leaves": leaves,
    }


@frappe.whitelist(allow_guest=True)
def list_leaves_for_employee(employee_code=None, status=None,
                             from_date=None, to_date=None,
                             limit=50, **kwargs):
    """GET: list the logged-in employee's own leaves. FRD §3.2.
    Query: employee_code (req), status, from_date, to_date, limit."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    if not employee_code:
        frappe.local.response["http_status_code"] = 400
        return {"success": False, "error": "employee_code is required"}

    employee_id = _resolve_employee(employee_code)
    if not employee_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {employee_code}"}

    leaves = _query_leaves(
        [employee_id],
        status=status,
        from_date=from_date,
        to_date=to_date,
        limit=limit or 50,
    )
    return {
        "success": True,
        "employee_code": employee_id,
        "total": len(leaves),
        "leaves": leaves,
    }


@frappe.whitelist(allow_guest=True)
def list_leaves_hr(caller_employee_code=None, employee_code=None,
                   status=None, from_date=None, to_date=None,
                   limit=50, **kwargs):
    """GET: HR full-access leave list (no mapping restriction). FRD §3.3.
    Query: caller_employee_code (req, HR-scope), employee_code (opt),
           status, from_date, to_date, limit."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    if not caller_employee_code:
        frappe.local.response["http_status_code"] = 400
        return {"success": False, "error": "caller_employee_code is required"}
    caller_code = caller_employee_code

    caller_id = _resolve_employee(caller_code)
    if not caller_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {caller_code}"}

    if not _is_hr_scope(caller_id):
        frappe.local.response["http_status_code"] = 403
        return {"success": False,
                "error": f"{caller_id} is not an HR-scope caller"}

    employee_filter = None
    if employee_code:
        emp = _resolve_employee(employee_code)
        if not emp:
            frappe.local.response["http_status_code"] = 404
            return {"success": False, "error": f"Employee not found: {employee_code}"}
        employee_filter = [emp]

    effective_limit = min(cint(limit or 100), 500)
    leaves = _query_leaves(
        employee_filter,  # None => all employees
        status=status,
        from_date=from_date,
        to_date=to_date,
        limit=effective_limit,
    )
    return {
        "success": True,
        "caller_employee_code": caller_id,
        "total": len(leaves),
        "leaves": leaves,
    }


def _find_leave_by_lantern_id(lantern_id):
    """Return the Leave Application name for a lantern360 leave id, or None."""
    if not lantern_id:
        return None
    return frappe.db.get_value(
        "Leave Application", {"custom_lantern360_leave_id": lantern_id}, "name"
    )


def _is_authorized_approver(approver_id, leave_doc):
    """True if approver_id may approve/reject this leave: they are the leave's
    assigned leave_approver, OR the manager of the leave's employee."""
    approver_user = frappe.db.get_value("Employee", approver_id, "user_id")
    if approver_user and leave_doc.leave_approver and approver_user == leave_doc.leave_approver:
        return True
    mgr = (
        frappe.db.get_value("Employee", leave_doc.employee, "custom_lantern360_reportee_id")
        or frappe.db.get_value("Employee", leave_doc.employee, "reports_to")
    )
    return bool(mgr) and mgr == approver_id


def _decide_leave(action, **kwargs):
    """Shared Approve / Reject implementation. action in ('Approved','Rejected')."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    data = _parse_body(kwargs)
    approver_code = data.get("approver_employee_code")
    lantern_id = data.get("lantern360_leave_id") or data.get("lantern360LeaveId")
    remarks = data.get("remarks", "")
    reason = data.get("reason", "")

    if not approver_code or not lantern_id:
        frappe.local.response["http_status_code"] = 400
        return {"success": False,
                "error": "Missing required fields: approver_employee_code, lantern360_leave_id"}
    if action == "Rejected" and not reason:
        frappe.local.response["http_status_code"] = 400
        return {"success": False, "error": "reason is required to reject a leave"}

    approver_id = _resolve_employee(approver_code)
    if not approver_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {approver_code}"}

    leave_name = _find_leave_by_lantern_id(lantern_id)
    if not leave_name:
        frappe.local.response["http_status_code"] = 404
        return {"success": False,
                "error": f"Leave Application not found for lantern360_leave_id {lantern_id}"}

    leave = frappe.get_doc("Leave Application", leave_name)
    if leave.docstatus != 0 or leave.status != "Open":
        return {"success": False,
                "error": f"Only Open leaves can be {action.lower()} (current status: {_effective_status(leave.as_dict())})"}

    if not (_is_authorized_approver(approver_id, leave) or _is_hr_scope(approver_id)):
        frappe.local.response["http_status_code"] = 403
        return {"success": False,
                "error": f"You are not authorised to {action.lower()} leave {lantern_id}"}

    try:
        leave.status = action
        # Ensure a leave_approver is set so the submitted doc is consistent and
        # the callback reports a sensible approver name.
        approver_user = frappe.db.get_value("Employee", approver_id, "user_id")
        if approver_user:
            leave.leave_approver = approver_user
        leave.flags.ignore_permissions = True
        leave.submit()
        frappe.db.commit()
    except Exception as e:
        frappe.db.rollback()
        err = str(e)
        _log_leave_sync(f"Leave {action}", "Failed", leave.employee, leave.employee,
                        request_payload=data, error_message=err)
        frappe.log_error(title=f"Lantern360 Leave {action} Error: {leave_name}",
                         message=frappe.get_traceback())
        return {"success": False, "error": err}

    response = {
        "success": True,
        "message": f"Leave application {action.lower()}",
        "leave_application": leave_name,
        "lantern360_leave_id": lantern_id,
        "status": action,
        "approver_employee_code": approver_id,
        "approver_name": frappe.db.get_value("Employee", approver_id, "employee_name") or approver_id,
    }
    if action == "Approved":
        response["approved_on"] = now_datetime().isoformat()
        if remarks:
            response["remarks"] = remarks
    else:
        response["reason"] = reason
    _log_leave_sync(f"Leave {action}", "Success", leave.employee, leave.employee,
                    request_payload=data, response_payload=response)
    return response


@frappe.whitelist(allow_guest=True, methods=["POST"])
def approve_leave_application(**kwargs):
    """POST: approve an Open leave from mobile. FRD §3.4.
    On success the existing on_submit callback fires to Lantern360."""
    return _decide_leave("Approved", **kwargs)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def reject_leave_application(**kwargs):
    """POST: reject an Open leave from mobile. FRD §3.5. reason required."""
    return _decide_leave("Rejected", **kwargs)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def modify_leave_application(**kwargs):
    """POST: HR-only edit of an Open leave application. FRD §3.7.
    Allowed only while status = Open (post-approval changes need cancel+re-apply)."""
    try:
        _validate_api_key()
    except Exception:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "error": "Invalid or missing API Key"}

    data = _parse_body(kwargs)
    caller_code = data.get("caller_employee_code")
    lantern_id = data.get("lantern360_leave_id") or data.get("lantern360LeaveId")

    if not caller_code or not lantern_id:
        frappe.local.response["http_status_code"] = 400
        return {"success": False,
                "error": "Missing required fields: caller_employee_code, lantern360_leave_id"}

    caller_id = _resolve_employee(caller_code)
    if not caller_id:
        frappe.local.response["http_status_code"] = 404
        return {"success": False, "error": f"Employee not found: {caller_code}"}

    if not _is_hr_scope(caller_id):
        frappe.local.response["http_status_code"] = 403
        return {"success": False, "error": f"{caller_id} is not an HR-scope caller"}

    leave_name = _find_leave_by_lantern_id(lantern_id)
    if not leave_name:
        frappe.local.response["http_status_code"] = 404
        return {"success": False,
                "error": f"Leave Application not found for lantern360_leave_id {lantern_id}"}

    leave = frappe.get_doc("Leave Application", leave_name)
    if leave.docstatus != 0 or leave.status != "Open":
        return {"success": False,
                "error": "Only Open leave applications can be modified"}

    # Apply optional changes.
    if data.get("leave_type"):
        lt = data["leave_type"]
        if not frappe.db.exists("Leave Type", lt):
            return {"success": False, "error": f"Leave Type not found: {lt}"}
        leave.leave_type = lt
    if data.get("from_date"):
        leave.from_date = getdate(data["from_date"])
    if data.get("to_date"):
        leave.to_date = getdate(data["to_date"])
    if leave.to_date and leave.from_date and getdate(leave.to_date) < getdate(leave.from_date):
        return {"success": False, "error": "to_date cannot be before from_date"}
    if "half_day" in data:
        leave.half_day = 1 if data.get("half_day") else 0
        if leave.half_day:
            leave.half_day_date = getdate(data.get("half_day_date") or leave.from_date)
        else:
            leave.half_day_date = None
    if data.get("reason"):
        leave.description = data["reason"]

    try:
        leave.flags.ignore_permissions = True
        leave.save(ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:
        frappe.db.rollback()
        err = str(e)
        _log_leave_sync("Leave Modify", "Failed", leave.employee, leave.employee,
                        request_payload=data, error_message=err)
        return {"success": False, "error": err}

    response = {
        "success": True,
        "message": "Leave application updated",
        "leave_application": leave_name,
        "lantern360_leave_id": lantern_id,
        "status": leave.status,
        "total_days": flt(leave.total_leave_days),
    }
    _log_leave_sync("Leave Modify", "Success", leave.employee, leave.employee,
                    request_payload=data, response_payload=response)
    return response
