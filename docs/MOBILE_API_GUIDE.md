# ERPNext Leave API — Integration Guide for Lantern360 Mobile App

This document describes the REST APIs exposed by ERPNext for the Lantern360
mobile application to read employee leave balances, submit leave requests,
and cancel pending leaves.

**Audience**: Lantern360 mobile app development team
**Last updated**: 2026-04-14
**Version**: 1.0

---

## 1. Base URL

```
https://cowberry_.com
```

All endpoints are rooted at `/api/method/` followed by the dotted method path.

---

## 2. Authentication

Every request must include the following header:

| Header | Value |
|--------|-------|
| `X-API-Key` | `3e66cdecfd62266:5b4d158c24b30dd` |

> **Note**: Treat this key as a secret. Do not commit it to version control or
> expose it in the mobile app binary as plain text. Store it in a secure
> config / secrets service.

POST requests must also send:

| Header | Value |
|--------|-------|
| `Content-Type` | `application/json` |

If the header is missing or the key is wrong, the API returns HTTP **401**:

```json
{
  "message": {
    "success": false,
    "error": "Invalid or missing API Key"
  }
}
```

---

## 3. Response Envelope

Frappe wraps every API response in a `message` object:

```json
{ "message": { ... } }
```

The inner object always contains a boolean `success` field:

- `"success": true` — operation succeeded
- `"success": false` — operation failed; an `error` field describes why

**Mobile apps should always read `response.message` first, then check `success`.**

---

## 4. Endpoints

### 4.1 Get Leave Balance

Returns the total allocated, used, pending, and remaining leave days for an
employee, grouped by leave type.

**Request**

```http
GET /api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance
    ?employee_code={employeeCode}
    [&leave_type={leaveType}]
```

**Query parameters**

| Parameter | Required | Example | Description |
|-----------|----------|---------|-------------|
| `employee_code` | yes | `CB236` | ERPNext employee ID |
| `leave_type` | no | `Casual%20Leave` | URL-encoded leave type filter |

**Example request**

```bash
curl -X GET \
  "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance?employee_code=CB236" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd"
```

**Success response** (HTTP 200)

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
        "used": 1.0,
        "pending_approval": 2.0,
        "remaining": 4.0
      }
    ]
  }
}
```

**Field meanings**

| Field | Meaning |
|-------|---------|
| `total_allocated` | Total leaves granted for the fiscal year |
| `used` | Approved leaves already consumed |
| `pending_approval` | Leaves submitted but not yet approved |
| `remaining` | `total_allocated - used - pending_approval` (show this to the user as "Available") |

**Error responses**

| HTTP | Body |
|------|------|
| 400 | `{"success": false, "error": "employee_code is required"}` |
| 401 | `{"success": false, "error": "Invalid or missing API Key"}` |
| 404 | `{"success": false, "error": "Employee not found: CB999"}` |

---

### 4.2 Apply for Leave

Creates a new leave application in ERPNext with status `Open`. The approver
will review and approve/reject it through the ERPNext HR module. Your app
should treat it as "submitted, waiting for approval" until our callback fires
(see §4.4).

**Request**

```http
POST /api/method/lantern360_integration.lantern360_integration.api.v1.receive_leave_application
```

**Request body**

| Field | Type | Required | Example | Notes |
|-------|------|----------|---------|-------|
| `employeeCode` | string | yes | `"CB236"` | |
| `leaveType` | string | yes | `"Sick Leave"` | Must be one of the types in `/get_leave_balance` |
| `fromDate` | string | yes | `"2026-05-04"` | Format `YYYY-MM-DD` |
| `toDate` | string | yes | `"2026-05-05"` | Must be >= `fromDate` |
| `reason` | string | yes | `"Fever"` | Shown to approver |
| `lantern360LeaveId` | string | **strongly recommended** | `"LV-00456"` | Your own unique id. Used for idempotency and cancellation. |
| `halfDay` | boolean | no | `false` | |
| `halfDayDate` | string | no | `"2026-05-04"` | Only when `halfDay=true`. Defaults to `fromDate`. |

**Example request**

```bash
curl -X POST \
  "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.receive_leave_application" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB236",
    "leaveType": "Sick Leave",
    "fromDate": "2026-05-04",
    "toDate": "2026-05-05",
    "halfDay": false,
    "halfDayDate": null,
    "reason": "Fever",
    "lantern360LeaveId": "LV-00456"
  }'
```

**Success response** (HTTP 200) — newly created

```json
{
  "message": {
    "success": true,
    "message": "Leave application created successfully",
    "leave_application": "HR-LAP-2026-00170",
    "employee_code": "CB236",
    "status": "Open",
    "total_days": 2.0,
    "lantern360_leave_id": "LV-00456"
  }
}
```

**Idempotent re-submission** — same `lantern360LeaveId` resent

Safe to retry on network errors. You will receive the same `leave_application`
id and a slightly different message:

```json
{
  "message": {
    "success": true,
    "message": "Leave application already exists (idempotent)",
    "leave_application": "HR-LAP-2026-00170",
    "employee_code": "CB236",
    "status": "Open",
    "total_days": 2.0,
    "lantern360_leave_id": "LV-00456"
  }
}
```

**Error responses**

| Scenario | Body |
|----------|------|
| Missing required field | `{"success": false, "error": "Missing required fields: fromDate, reason"}` |
| Unknown employee | `{"success": false, "error": "Employee not found: CB999"}` |
| Unknown leave type | `{"success": false, "error": "Leave Type not found: Paternity"}` |
| Leave type not whitelisted | `{"success": false, "error": "Leave type 'Compensatory Off' is not allowed"}` |
| Date range invalid | `{"success": false, "error": "toDate cannot be before fromDate"}` |
| Overlapping leave exists | `{"success": false, "error": "An overlapping leave application already exists (HR-LAP-2026-00170)"}` |
| Outside allocation period | `{"success": false, "error": "Application period cannot be outside leave allocation period"}` |
| Insufficient balance | `{"success": false, "error": "<ERPNext message>"}` |
| Leave type has a wait period | `{"success": false, "error": "Casual Leave applicable after 90 working days"}` |

**Mobile UX recommendations**

1. Call `get_leave_balance` first and display `remaining` before letting the user submit.
2. If `remaining < requestedDays`, show a client-side error before POSTing.
3. Send your own `lantern360LeaveId` so you can safely retry on network failures.
4. After a successful POST, show the leave as "Pending approval" using the returned `leave_application` id.

---

### 4.3 Cancel Leave Application

Cancels a leave application that is **still pending approval** (`status=Open`).
Approved or rejected leaves cannot be cancelled through this API.

**Request**

```http
POST /api/method/lantern360_integration.lantern360_integration.api.v1.cancel_leave_application
```

**Request body**

| Field | Type | Required | Example |
|-------|------|----------|---------|
| `employeeCode` | string | yes | `"CB236"` |
| `lantern360LeaveId` | string | yes | `"LV-00456"` |
| `reason` | string | no | `"Plans changed"` |

**Example request**

```bash
curl -X POST \
  "https://cowberry_.com/api/method/lantern360_integration.lantern360_integration.api.v1.cancel_leave_application" \
  -H "X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB236",
    "lantern360LeaveId": "LV-00456",
    "reason": "Plans changed"
  }'
```

**Success response**

```json
{
  "message": {
    "success": true,
    "message": "Leave application cancelled successfully",
    "leave_application": "HR-LAP-2026-00170",
    "employee_code": "CB236",
    "lantern360_leave_id": "LV-00456",
    "reason": "Plans changed"
  }
}
```

**Error responses**

| Scenario | Body |
|----------|------|
| Missing fields | `{"success": false, "error": "Missing required fields: employeeCode, lantern360LeaveId"}` |
| Not found | `{"success": false, "error": "Leave Application not found for lantern360LeaveId LV-00456"}` |
| Already approved/rejected | `{"success": false, "error": "Only Open (not yet approved) leave applications can be cancelled"}` |

---

### 4.4 Receive Leave Status Updates (Lantern360 hosts this endpoint)

When an approver approves or rejects a Lantern360-submitted leave in ERPNext,
our server calls **your** endpoint asynchronously. You own this endpoint;
we consume it.

**Expected endpoint on your side**

```
POST https://api.lantern360.in/api/leave/status-update
```

The URL is configurable on our side, so tell us the final path if it changes.

**Headers we send**

```
Authorization: Bearer <Lantern360 admin access token>
Content-Type: application/json
```

The Bearer token is obtained from your existing `/api/auth/login` endpoint
(same flow as Phase 1 employee/attendance sync).

**Payload we send**

```json
{
  "employeeCode": "CB236",
  "lantern360LeaveId": "LV-00456",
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

**`status` values you can expect**

| Value | Meaning |
|-------|---------|
| `Approved` | Approver approved the leave (leave is final) |
| `Rejected` | Approver rejected the leave |
| `Cancelled` | Leave was cancelled post-approval by HR |

**Guarantees from our side**

- We respond to the approval within ERP instantly; the callback runs on a
  background worker, so there may be a small delay (usually <5 seconds).
- We send the callback **exactly once** per final state. Once your server
  returns HTTP 2xx, we mark the leave as "callback sent" and will not
  re-fire, even if the ERP doc is saved again.
- If your endpoint is down or returns non-2xx, the failure is logged on our
  side but **we will not automatically retry**. You can request retry from
  our support contact. (Let us know if you want automatic retry with
  exponential backoff — we can add it.)

**What your endpoint should do**

1. Validate the Bearer token
2. Look up the leave by `lantern360LeaveId`
3. Update its status to `Approved` / `Rejected` / `Cancelled`
4. Notify the employee in-app or via push notification
5. Return HTTP 200 with any JSON body (we only check the status code)

---

## 5. Data Formats

### Dates
All dates use the ISO format `YYYY-MM-DD`. No time zones on date fields.

### Timestamps
Timestamps in the outbound callback use `YYYY-MM-DDTHH:MM:SS.ffffff` (ISO 8601,
server local time, India IST).

### Employee codes
- Case-sensitive
- Zero-padded variants are auto-resolved on our side (e.g. `CB00236` → `CB236`), so either form works in requests
- Always use the raw ERPNext employee id in responses

### Leave types
Leave types are dynamic — always fetch them from `/get_leave_balance` rather
than hardcoding in the app. Common ones today: `Casual Leave`, `Sick Leave`.

---

## 6. Error Handling Checklist for Mobile

| Situation | Suggested UX |
|-----------|--------------|
| HTTP 401 | Log user out of the leave feature; alert integration team |
| HTTP 400 + `employee_code is required` | Client bug — log to Sentry/Crashlytics |
| HTTP 404 + `Employee not found` | Show "Employee record not synced yet" |
| `success=false` + `Leave type ... is not allowed` | Show "This leave type is not available via mobile. Please contact HR." |
| `success=false` + `An overlapping leave application already exists` | Refresh balance, show existing pending leaves |
| `success=false` + `Application period cannot be outside leave allocation period` | Show "No leave allocation for these dates. Contact HR." |
| `success=false` + `... applicable after N working days` | Show "Not yet eligible for this leave type" |
| Network timeout on POST apply | Safe to retry with same `lantern360LeaveId` — response will be idempotent |
| Network timeout on POST cancel | Safe to retry — cancel is also idempotent (second call returns "not found" which you can treat as success) |

---

## 7. Typical User Flows

### Flow A — Apply for leave

```
1. Mobile: GET /get_leave_balance?employee_code=CB236
2. Mobile: show balance, user picks leave type + dates
3. Mobile: client-side validate (dates, enough balance)
4. Mobile: POST /receive_leave_application   { lantern360LeaveId: "LV-00456", ... }
5. Mobile: show "Pending approval" status from response
6. [ERPNext approver approves the leave in ERPNext UI]
7. Our server: POST https://api.lantern360.in/api/leave/status-update
8. Your server: update leave status to Approved, push notify employee
9. Mobile: next time user opens Leaves, show updated status
```

### Flow B — Cancel pending leave

```
1. Mobile: user taps Cancel on a leave with status=Open
2. Mobile: POST /cancel_leave_application  { lantern360LeaveId: "LV-00456", reason: ... }
3. Mobile: remove leave from list, refresh balance
```

### Flow C — Re-check balance after approval

```
1. Push notification arrives from your backend
2. Mobile: GET /get_leave_balance to refresh "used" and "remaining"
```

---

## 8. Rate Limits & Timeouts

- No hard rate limits are enforced today, but please avoid polling
  `/get_leave_balance` more than once per user action. Cache it in-app.
- Server timeout is 30 seconds. Set mobile client timeout to **60 seconds** to
  be safe on slow networks.
- Callbacks from our side have a 30-second timeout.

---

## 9. Test Accounts & Sample Data

For integration testing on `cowberry_.com`:

| Item | Value |
|------|-------|
| Test employee code | `CB236` |
| Test employee name | Sneha Solanki |
| Allocated leave types | `Casual Leave` (12), `Sick Leave` (7) |
| Fiscal year | 2026-2027 |

We can provision additional test employees on request.

---

## 10. Quick Reference — Endpoint List

| # | Method | Path | Purpose |
|---|--------|------|---------|
| 1 | GET  | `/api/method/lantern360_integration.lantern360_integration.api.v1.get_leave_balance` | Fetch balance |
| 2 | POST | `/api/method/lantern360_integration.lantern360_integration.api.v1.receive_leave_application` | Submit leave |
| 3 | POST | `/api/method/lantern360_integration.lantern360_integration.api.v1.cancel_leave_application` | Cancel pending leave |
| 4 | POST | `https://api.lantern360.in/api/leave/status-update` *(you host)* | Receive approval/rejection |

All #1–#3 use header `X-API-Key: 3e66cdecfd62266:5b4d158c24b30dd`.

---

## 11. Contact

For issues, new leave types, rate-limit changes, or callback retry support,
contact the ERPNext integration team.

- App: `lantern360_integration`
- Site: `cowberry_.com`
- Phase: Phase 2 — Leave Management
