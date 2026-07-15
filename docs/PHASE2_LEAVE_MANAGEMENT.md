# Phase 2 — Leave Management API Integration

Integration between **ERPNext** and **Lantern360** for employee leave balance,
leave application submission, leave cancellation, and outbound approval/rejection
callbacks.

- **App**: `lantern360_integration`
- **Site**: `cowberry_.com`
- **ERPNext Role**: Master for leave policy, allocation, and approval
- **Lantern360 Role**: Mobile front-end for viewing balance and submitting leaves

---

## 1. Architecture

```
┌─────────────────┐                               ┌──────────────────────┐
│   Lantern360    │                               │      ERPNext         │
│   Mobile App    │                               │  (lantern360_        │
│                 │                               │   integration app)   │
└────────┬────────┘                               └──────────┬───────────┘
         │                                                    │
         │  1. GET /get_leave_balance                          │
         │──────────────────────────────────────────────────▶ │
         │ ◀─ balance per leave type ──────────────────────── │
         │                                                    │
         │  2. POST /receive_leave_application                 │
         │──────────────────────────────────────────────────▶ │  creates Leave
         │ ◀─ leave_application name, status=Open ──────────  │  Application
         │                                                    │  (docstatus=0)
         │                                                    │
         │  3. POST /cancel_leave_application                  │
         │──────────────────────────────────────────────────▶ │  deletes if
         │ ◀─ success / error ──────────────────────────────  │  still Open
         │                                                    │
         │                       (approver approves in ERP)   │
         │                                                    │
         │  4. POST /api/leave/status-update  ◀──────────────  │  background
         │     (Bearer <Lantern360 admin token>)               │  hook fires
         │ ────────────── 200 OK ─────────────────────────▶   │  notify_leave_status
         │                                                    │
└────────────────┘                                 └─────────────────────┘
```

---

## 2. Authentication

### Inbound (Lantern360 → ERPNext)

| Header | Value |
|--------|-------|
| `X-API-Key` | `3e66cdecfd62266:5b4d158c24b30dd` |
| `Content-Type` | `application/json` (POST only) |

The key is stored in `Lantern360 Settings → ERP Attendance API Key`
(field: `erp_api_key`). The same key is reused from Phase 1 (attendance).

**Failure responses**

| Condition | HTTP | Body |
|-----------|------|------|
| Missing/invalid `X-API-Key` | 401 | `{"success": false, "error": "Invalid or missing API Key"}` |
| `erp_api_key` unset in settings | 401 | Raises `AuthenticationError` |

### Outbound (ERPNext → Lantern360)

When ERPNext calls back to Lantern360, it uses `Authorization: Bearer <token>`
where the token is obtained via the cached `get_valid_token()` in
`services/lantern360_client.py` (same flow as Phase 1). If the token cannot
be obtained, the callback is still attempted without the header; the failure
is logged but does not block the ERP approval workflow.

---

## 3. Endpoints

Base URL: `https://cowberry_.com`

### 3.1 GET — Leave Balance

Returns total allocation, used, pending, and remaining days per leave type for
an employee, scoped to the current fiscal year.

**URL**
```
GET /api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance
```

**Query parameters**

| Name | Required | Description |
|------|----------|-------------|
| `employee_code` | yes | ERPNext Employee ID (e.g. `CB236`). Zero-padded variants like `CB00236` are auto-resolved. |
| `leave_type` | no | Filter to a single ERPNext Leave Type (e.g. `Casual Leave`). URL-encode spaces. |

**Success response** — `HTTP 200`
```json
{
  "message": {
    "success": true,
    "employee_code": "CB236",
    "employee_name": "Sneha Solanki",
    "fiscal_year": "2026-2027",
    "leave_balances": [
      {
        "leave_type": "Casual Leave",
        "total_allocated": 12.0,
        "used": 0.0,
        "pending_approval": 0.0,
        "remaining": 12.0
      },
      {
        "leave_type": "Sick Leave",
        "total_allocated": 7.0,
        "used": 0.0,
        "pending_approval": 2.0,
        "remaining": 5.0
      }
    ]
  }
}
```

**Error responses**

| HTTP | Body |
|------|------|
| 400 | `{"success": false, "error": "employee_code is required"}` |
| 401 | `{"success": false, "error": "Invalid or missing API Key"}` |
| 404 | `{"success": false, "error": "Employee not found: <code>"}` |

**Field semantics**

- `total_allocated` — sum of `total_leaves_allocated` across submitted Leave Allocations within the current fiscal year
- `used` — sum of `total_leave_days` for Leave Applications with `docstatus=1` and `status="Approved"`
- `pending_approval` — sum of `total_leave_days` for Leave Applications with `docstatus=0` and `status="Open"`
- `remaining` — `total_allocated - used - pending_approval`

**cURL**
```bash
curl -X GET "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance?employee_code=CB236" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd"

curl -X GET "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance?employee_code=CB236&leave_type=Casual%20Leave" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd"
```

---

### 3.2 POST — Receive Leave Application

Creates a new Leave Application in ERPNext with `status=Open` (docstatus 0).
The approver reviews and approves/rejects it through the ERPNext UI — the
application is **not** auto-submitted.

**URL**
```
POST /api/method/lantern360_integration.lantern360_integration.api.v1.receive_leave_application
```

**Request body**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `employeeCode` | string | yes | ERPNext Employee ID |
| `leaveType` | string | yes | Must match an ERPNext Leave Type and appear in `Lantern360 Settings.allowed_leave_types` |
| `fromDate` | string (`YYYY-MM-DD`) | yes | |
| `toDate` | string (`YYYY-MM-DD`) | yes | Must be >= `fromDate` |
| `reason` | string | yes | Saved into `description` on Leave Application |
| `lantern360LeaveId` | string | recommended | Unique id from Lantern360. Used for idempotency and cancellation. |
| `halfDay` | boolean | no | |
| `halfDayDate` | string (`YYYY-MM-DD`) | no | Defaults to `fromDate` when `halfDay=true` |

**Example request**
```json
{
  "employeeCode": "CB236",
  "leaveType": "Sick Leave",
  "fromDate": "2026-05-04",
  "toDate": "2026-05-05",
  "halfDay": false,
  "halfDayDate": null,
  "reason": "Fever",
  "lantern360LeaveId": "LV-TEST-100"
}
```

**Success response** — `HTTP 200`
```json
{
  "message": {
    "success": true,
    "message": "Leave application created successfully",
    "leave_application": "HR-LAP-2026-00170",
    "employee_code": "CB236",
    "status": "Open",
    "total_days": 2.0,
    "lantern360_leave_id": "LV-TEST-100"
  }
}
```

**Idempotent re-submission** (same `lantern360LeaveId`)
```json
{
  "message": {
    "success": true,
    "message": "Leave application already exists (idempotent)",
    "leave_application": "HR-LAP-2026-00170",
    ...
  }
}
```

**Error responses**

| Scenario | Body |
|----------|------|
| Missing required fields | `{"success": false, "error": "Missing required fields: fromDate, reason"}` |
| Unknown employee | `{"success": false, "error": "Employee not found: CB999"}` |
| Unknown leave type | `{"success": false, "error": "Leave Type not found: Paternity"}` |
| Leave type not allowed | `{"success": false, "error": "Leave type 'Compensatory Off' is not allowed"}` |
| Overlapping leave | `{"success": false, "error": "An overlapping leave application already exists (HR-LAP-2026-00170)"}` |
| `toDate < fromDate` | `{"success": false, "error": "toDate cannot be before fromDate"}` |
| ERPNext validation (insufficient balance / outside allocation / wait period) | `{"success": false, "error": "<ERPNext message>"}` |

**cURL**
```bash
curl -X POST "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.receive_leave_application" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB236",
    "leaveType": "Sick Leave",
    "fromDate": "2026-05-04",
    "toDate": "2026-05-05",
    "halfDay": false,
    "reason": "Fever",
    "lantern360LeaveId": "LV-TEST-100"
  }'
```

**Behind the scenes**
- Employee resolved via `_resolve_employee` (handles zero-padded codes like `CB00236`)
- `custom_leave_source_system` set to `Lantern360`
- `custom_lantern360_leave_id` set to the request's `lantern360LeaveId`
- Leave approver auto-resolved from Employee → Department → HR Settings
- Overlap check runs a direct SQL query against `tabLeave Application`
- On success, a `Lantern360 Sync Log` row with `log_type=Leave Apply` is created

---

### 3.3 POST — Cancel Leave Application

Cancels (deletes) a leave application that is still `status=Open`. Approved
or rejected leaves cannot be cancelled via this API.

**URL**
```
POST /api/method/lantern360_integration.lantern360_integration.api.v1.cancel_leave_application
```

**Request body**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `employeeCode` | string | yes | Must match the leave's employee |
| `lantern360LeaveId` | string | yes | The id used when applying |
| `reason` | string | no | Logged for audit trail |

**Example request**
```json
{
  "employeeCode": "CB236",
  "lantern360LeaveId": "LV-TEST-100",
  "reason": "Plans changed"
}
```

**Success response**
```json
{
  "message": {
    "success": true,
    "message": "Leave application cancelled successfully",
    "leave_application": "HR-LAP-2026-00170",
    "employee_code": "CB236",
    "lantern360_leave_id": "LV-TEST-100",
    "reason": "Plans changed"
  }
}
```

**Error responses**

| Scenario | Body |
|----------|------|
| Missing fields | `{"success": false, "error": "Missing required fields: employeeCode, lantern360LeaveId"}` |
| Not found | `{"success": false, "error": "Leave Application not found for lantern360LeaveId LV-XYZ"}` |
| Already approved / submitted | `{"success": false, "error": "Only Open (not yet approved) leave applications can be cancelled"}` |

**cURL**
```bash
curl -X POST "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.cancel_leave_application" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB236",
    "lantern360LeaveId": "LV-TEST-100",
    "reason": "Plans changed"
  }'
```

---

### 3.4 Outbound Callback — Leave Status Update (ERPNext → Lantern360)

Fires automatically (via `frappe.enqueue`, background short queue) when a
Leave Application with `custom_leave_source_system=Lantern360` is submitted,
cancelled, or moves to `status=Rejected`. ERP-initiated leaves (no
`custom_lantern360_leave_id`) are skipped.

**Target URL** — configured in `Lantern360 Settings.leave_status_callback_url`
Default: `https://api.lantern360.in/api/leave/status-update`

**Request headers**
```
Authorization: Bearer <Lantern360 admin access_token>
Content-Type: application/json
```

**Request body**
```json
{
  "employeeCode": "CB236",
  "lantern360LeaveId": "LV-TEST-100",
  "leaveType": "Sick Leave",
  "fromDate": "2026-05-04",
  "toDate": "2026-05-05",
  "totalDays": 2.0,
  "status": "Approved",
  "approverName": "Akash Pandey",
  "processedOn": "2026-04-14T14:30:00.000000",
  "remarks": "Approved"
}
```

**Guarantees**

- **Non-blocking** — wrapped in try/except; any HTTP error or network failure is logged to Lantern360 Sync Log and never raises into the approval workflow.
- **Single-fire** — once a 2xx response is received, `custom_lantern360_callback_sent` is set to 1, preventing duplicate notifications on subsequent doc updates.
- **Async** — runs on the `short` queue, so ERPNext approval UX stays instant.

---

## 4. Configuration

### 4.1 Lantern360 Settings (Single DocType)

| Field | Type | Default | Purpose |
|-------|------|---------|---------|
| `erp_api_key` | Data | — | Shared secret for all inbound leave/attendance APIs. **Must be set.** |
| `enable_leave_sync` | Check | 1 | Master switch for outbound callbacks. When 0, `notify_leave_status` exits early. |
| `leave_status_callback_url` | Data | `https://api.lantern360.in/api/leave/status-update` | Target URL for approval/rejection notifications |
| `allowed_leave_types` | Small Text | `Casual Leave\nSick Leave` | Newline-separated whitelist of leave types the mobile app may submit. If empty, **all** types are allowed. |

### 4.2 Custom Fields on `Leave Application`

| Fieldname | Type | Purpose |
|-----------|------|---------|
| `custom_lantern360_leave_id` | Data | Unique id from Lantern360 — key for idempotency and cancellation |
| `custom_leave_source_system` | Select (ERPNext/Lantern360) | Marks origin. Only `Lantern360` triggers outbound callbacks. Defaults to `ERPNext`. |
| `custom_lantern360_callback_sent` | Check (hidden) | Set to 1 after a successful callback to prevent duplicate sends. |

---

## 5. Logging & Audit

All operations write to the **Lantern360 Sync Log** doctype. Filter by `log_type`:

| log_type | Written by |
|----------|------------|
| `Leave Balance Check` | `get_leave_balance` (success only) |
| `Leave Apply` | `receive_leave_application` (success + failure) |
| `Leave Cancel` | `cancel_leave_application` (success + failure) |
| `Leave Status Callback` | `notify_leave_status` (success + failure) |

Each row stores `status`, `employee_code`, `request_payload`, `response_payload`,
`error_message`, and `synced_at`.

View in ERPNext:
```
Awesome Bar → Lantern360 Sync Log → filter log_type
```

---

## 6. Implementation Files

| File | Purpose |
|------|---------|
| `lantern360_integration/api/v1.py` | Whitelisted endpoints + helpers (`_validate_api_key`, `_resolve_employee`, `_get_leave_approver`, `_current_fiscal_year`, `_log_leave_sync`) |
| `lantern360_integration/services/lantern360_client.py` | `notify_leave_status()` outbound callback |
| `lantern360_integration/events/leave_events.py` | `on_leave_submit`, `on_leave_cancel`, `on_leave_update` hooks |
| `lantern360_integration/hooks.py` | Registers the three `Leave Application` doc_events |
| `doctype/lantern360_settings/lantern360_settings.json` | Adds leave-related single doc fields |
| `doctype/lantern360_sync_log/lantern360_sync_log.json` | Adds 4 new `log_type` options |
| `fixtures/custom_field.json` | Ships the 3 Leave Application custom fields |

---

## 7. Prerequisites

Before a mobile-submitted leave can be created in ERPNext, the following must
exist:

1. **Employee record** with a matching `employee_code` (ERPNext Employee `name`)
2. **Leave Allocation** (submitted) covering the requested date range for the requested leave type
3. If the leave type has `applicable_after` > 0 (e.g. Casual Leave = 90 days), the employee must have completed that many working days since `date_of_joining`
4. **Leave approver** assigned on the Employee (or Department → `leave_approvers` child table, or HR Settings default)
5. Sufficient balance: `total_allocated - used - pending >= requested days`

ERPNext enforces all these natively; any violation is returned as the
`error` field in the API response.

---

## 8. Testing

### 8.1 Smoke test (all four auth/input paths)

```bash
TOKEN="3e66cdecfd62266:5b4d158c24b30dd"
BASE="https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1"

# Valid balance
curl -s -H "X-API-Key: $TOKEN" "$BASE.get_leave_balance?employee_code=CB236" | jq

# Wrong key → 401
curl -s -H "X-API-Key: WRONG" "$BASE.get_leave_balance?employee_code=CB236" | jq

# Missing employee_code → 400
curl -s -H "X-API-Key: $TOKEN" "$BASE.get_leave_balance" | jq

# Unknown employee → 404
curl -s -H "X-API-Key: $TOKEN" "$BASE.get_leave_balance?employee_code=NOPE-999" | jq
```

### 8.2 Full lifecycle test

```bash
TOKEN="3e66cdecfd62266:5b4d158c24b30dd"
BASE="https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1"
HDR_JSON='-H Content-Type: application/json'
HDR_AUTH="-H X-API-Key: $TOKEN"

# 1. Read balance
curl -s $HDR_AUTH "$BASE.get_leave_balance?employee_code=CB236" | jq

# 2. Apply leave
curl -s -X POST "$BASE.receive_leave_application" $HDR_AUTH $HDR_JSON \
  -d '{"employeeCode":"CB236","leaveType":"Sick Leave","fromDate":"2026-05-04","toDate":"2026-05-05","reason":"Fever","lantern360LeaveId":"LV-TEST-100"}' | jq

# 3. Same id again → idempotent
curl -s -X POST "$BASE.receive_leave_application" $HDR_AUTH $HDR_JSON \
  -d '{"employeeCode":"CB236","leaveType":"Sick Leave","fromDate":"2026-05-04","toDate":"2026-05-05","reason":"Fever","lantern360LeaveId":"LV-TEST-100"}' | jq

# 4. Overlapping dates → rejected
curl -s -X POST "$BASE.receive_leave_application" $HDR_AUTH $HDR_JSON \
  -d '{"employeeCode":"CB236","leaveType":"Sick Leave","fromDate":"2026-05-05","toDate":"2026-05-06","reason":"overlap","lantern360LeaveId":"LV-TEST-101"}' | jq

# 5. Balance reflects pending
curl -s $HDR_AUTH "$BASE.get_leave_balance?employee_code=CB236&leave_type=Sick%20Leave" | jq

# 6. Cancel
curl -s -X POST "$BASE.cancel_leave_application" $HDR_AUTH $HDR_JSON \
  -d '{"employeeCode":"CB236","lantern360LeaveId":"LV-TEST-100","reason":"Plans changed"}' | jq

# 7. Balance back to full
curl -s $HDR_AUTH "$BASE.get_leave_balance?employee_code=CB236&leave_type=Sick%20Leave" | jq
```

### 8.3 Verified test run (2026-04-14)

| # | Test | Status |
|---|------|--------|
| 1 | GET balance returns CL=12, SL=7 | ✅ |
| 2 | Wrong X-API-Key → 401 | ✅ |
| 3 | Missing `employee_code` → 400 | ✅ |
| 4 | POST apply Sick Leave → creates `HR-LAP-2026-00170` | ✅ |
| 5 | POST same `lantern360LeaveId` → idempotent | ✅ |
| 6 | POST overlapping range → overlap error | ✅ |
| 7 | GET balance after apply → pending=2, remaining=5 | ✅ |
| 8 | POST cancel → deletes HR-LAP-2026-00170 | ✅ |
| 9 | GET balance after cancel → pending=0, remaining=7 | ✅ |

---

## 9. Deployment Checklist

After pulling Phase 2 code onto a new site:

```bash
bench --site <site> install-app lantern360_integration   # if not installed
bench --site <site> migrate                               # syncs DocType JSON + fixtures
bench --site <site> clear-cache                           # reload hooks.py
bench restart                                              # reload Python workers
```

Post-deploy configuration in the ERPNext UI:

1. Open **Lantern360 Settings** (single doctype)
2. Set **ERP Attendance API Key** (`erp_api_key`) — share this with the Lantern360 team
3. Confirm **Enable Leave Sync** is checked
4. Set **Leave Status Callback URL** to the Lantern360 endpoint
5. Edit **Allowed Leave Types** if you need to restrict/expand the whitelist
6. Create Leave Allocations for each employee that will use the mobile app
7. Ensure each employee has a `leave_approver` (or Department approver)

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `Invalid or missing API Key` on every request | `erp_api_key` empty in Lantern360 Settings | Set it via UI or `frappe.db.set_value` |
| `Application period cannot be outside leave allocation period` | No Leave Allocation for employee/type covering requested dates | Create Leave Allocation |
| `Casual Leave applicable after 90 working days` | Leave Type has `applicable_after > 0` and employee hired recently | Wait, use a different leave type, or set `applicable_after=0` on the Leave Type |
| Leave applied but callback never sent | `custom_leave_source_system` is `ERPNext` (not `Lantern360`), or `enable_leave_sync` is unchecked, or callback URL is empty | Check those three; check Lantern360 Sync Log for `Leave Status Callback` entries |
| Duplicate callbacks | `custom_lantern360_callback_sent` not being set | Confirm the outbound request returned HTTP 2xx; only then is the flag set |
| `fiscal_year: null` in balance response | ERPNext `Fiscal Year` not configured or no record covers today | Create the current Fiscal Year in ERPNext |
| Sync log shows "Leave Apply" failed with Python traceback | Check `frappe.log_error` entries in Error Log for full traceback | |

---

## 11. Endpoint Cheat Sheet

| Method | Endpoint (short form) | Auth |
|--------|----------------------|------|
| GET  | `…v1.get_leave_balance?employee_code=<code>[&leave_type=<type>]` | `X-API-Key` |
| POST | `…v1.receive_leave_application` | `X-API-Key` |
| POST | `…v1.cancel_leave_application` | `X-API-Key` |
| (auto) POST outbound | `<leave_status_callback_url>` | `Bearer <Lantern360 token>` |

Full method path prefix:
`lantern360_integration.lantern360_integration.api.v1.<method>`

---

**Document version**: 1.0 · **Last updated**: 2026-04-14 · **App**: `lantern360_integration`
