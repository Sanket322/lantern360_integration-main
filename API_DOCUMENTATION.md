# Lantern360 Integration - API Documentation

**Last Updated:** 2026-04-08

---

## Prerequisites

| Item                      | Description                                                    |
|---------------------------|----------------------------------------------------------------|
| **Site URL**              | ERPNext site domain (e.g., `https://your-site.frappe.cloud`)   |
| **X-API-Key**             | API key for attendance endpoint (from Lantern360 Settings)     |
| **Frappe API Key:Secret** | API credentials for employee fetch endpoint (user-based auth)  |
| **Employee Codes List**   | List of valid employee IDs from ERPNext (e.g., `CB1`, `CB91`)  |

---

## API 1: Receive Attendance (Check-in / Check-out)

Receives employee check-in and check-out records from Lantern360 and creates attendance entries in ERPNext.

### Endpoint

```
POST {site-url}/api/method/lantern360_integration.lantern360_integration.api.v1.receive_attendance
```

### Authentication

| Header       | Value                                      |
|--------------|--------------------------------------------|
| `X-API-Key`  | API key configured in Lantern360 Settings  |

No login or session required. This endpoint is open to guests and validates only via `X-API-Key`.

### Request Headers

| Header         | Value              |
|----------------|--------------------|
| `X-API-Key`    | Your API key       |
| `Content-Type` | `application/json` |

### Request Body

| Parameter      | Type   | Required | Description                                       |
|----------------|--------|----------|---------------------------------------------------|
| `employeeCode` | string | Yes      | Employee ID (e.g., `"CB91"`, `"CB00021"`)         |
| `action`       | string | Yes      | `"check_in"` or `"check_out"` (exact values only) |
| `timestamp`    | string | Yes      | ISO format: `"YYYY-MM-DDTHH:MM:SS"`               |
| `location`     | string | No       | Location name / description                       |
| `latitude`     | float  | Yes      | GPS latitude (e.g., `21.1702`)                    |
| `longitude`    | float  | Yes      | GPS longitude (e.g., `72.8311`)                   |

> **Note:** `latitude` and `longitude` are required by ERPNext Employee Checkin. Requests without these values will fail.

### Check-in Example

```bash
curl -X POST "https://your-site.com/api/method/lantern360_integration.lantern360_integration.api.v1.receive_attendance" \
  -H "X-API-Key: your-api-key-here" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB91",
    "action": "check_in",
    "timestamp": "2026-04-06T09:00:00",
    "location": "Main Office",
    "latitude": 21.1702,
    "longitude": 72.8311
  }'
```

### Check-out Example

```bash
curl -X POST "https://your-site.com/api/method/lantern360_integration.lantern360_integration.api.v1.receive_attendance" \
  -H "X-API-Key: your-api-key-here" \
  -H "Content-Type: application/json" \
  -d '{
    "employeeCode": "CB91",
    "action": "check_out",
    "timestamp": "2026-04-06T18:00:00",
    "location": "Main Office",
    "latitude": 21.1702,
    "longitude": 72.8311
  }'
```

### Success Response (200)

```json
{
  "message": {
    "status": "success",
    "message": "Attendance recorded successfully",
    "employeeCode": "CB91",
    "action": "check_in",
    "erpnextCheckin": "emp-checkin-2026-04-06-001",
    "timestamp": "2026-04-06T09:00:00"
  }
}
```

### Error Responses

**Missing required fields (200):**
```json
{
  "message": {
    "status": "error",
    "message": "Missing required fields: employeeCode, action, timestamp",
    "employeeCode": null
  }
}
```

**Invalid action (200):**
```json
{
  "message": {
    "status": "error",
    "message": "Invalid action: checkin. Must be check_in or check_out",
    "employeeCode": "CB91"
  }
}
```

**Employee not found (200):**
```json
{
  "message": {
    "status": "error",
    "message": "Employee not found: XY999",
    "employeeCode": "XY999"
  }
}
```

**Invalid / missing API key (401):**
```json
{
  "message": {
    "status": "error",
    "message": "Invalid or missing API Key"
  }
}
```

### Important Rules

| Rule | Details |
|------|---------|
| **action values** | Must be exactly `"check_in"` or `"check_out"` (with underscore) |
| **timestamp format** | ISO format: `YYYY-MM-DDTHH:MM:SS` |
| **latitude & longitude** | Required. ERPNext rejects check-ins without GPS coordinates |
| **Duplicate handling** | Duplicate check-in/check-out for the same employee within **60 seconds** returns the existing record instead of creating a new one |
| **Employee code format** | Zero-padded codes are auto-stripped (e.g., `CB00021` matches `CB21`) |
| **Error HTTP codes** | Business errors return HTTP `200` with `"status": "error"`. Only API key errors return HTTP `401` |

---

## API 2: Get All Employees

Fetches a paginated list of all employees from ERPNext with their details. Use this to bulk-fetch employee data for registration in Lantern360.

### Endpoint

```
GET {site-url}/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_employees
```

### Authentication

| Header          | Value                                |
|-----------------|--------------------------------------|
| `Authorization` | `token {api_key}:{api_secret}`       |

Requires Frappe API key and secret (provided by admin).

### Query Parameters

| Parameter    | Type | Required | Default | Description                |
|--------------|------|----------|---------|----------------------------|
| `page`       | int  | No       | 1       | Page number                |
| `page_size`  | int  | No       | 100     | Records per page           |
| `active_only`| int  | No       | 1       | 1 = active only, 0 = all  |

### Example Request

```bash
curl -X GET "https://your-site.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_employees?page=1&page_size=50&active_only=1" \
  -H "Authorization: token api_key:api_secret"
```

### Success Response (200)

```json
{
  "message": {
    "status": "success",
    "total": 250,
    "page": 1,
    "page_size": 50,
    "employees": [
      {
        "employeeCode": "CB91",
        "username": "cb91",
        "firstName": "Prejal",
        "lastName": "Vaghani",
        "email": "prejal.vaghani@cowberry.com",
        "mobileNo": "9876543210",
        "designation": "Graphic Designer",
        "joiningDate": "2025-10-01",
        "employmentType": "Permanent",
        "role": "fieldemployee",
        "departmentId": 1,
        "zoneId": 1,
        "reporteeId": 1,
        "hrManagerId": 1,
        "allocatedArea": "General",
        "birthDate": "2004-09-15",
        "address": "123 Main St, Surat",
        "lantern360UserId": "456",
        "lantern360SyncStatus": "Synced"
      }
    ]
  }
}
```

### Employee Object Fields

| Field                 | Type        | Description                                        |
|-----------------------|-------------|----------------------------------------------------|
| `employeeCode`        | string      | Employee ID — primary identifier (e.g., `"CB91"`)  |
| `username`            | string      | Lowercased employee code (e.g., `"cb91"`)          |
| `firstName`           | string      | First name                                         |
| `lastName`            | string      | Last name (empty string if not set)                |
| `email`               | string/null | Preferred or company or personal email             |
| `mobileNo`            | string      | Mobile number (`"0000000000"` if not available)    |
| `designation`         | string      | Job designation (default: `"Field Employee"`)      |
| `joiningDate`         | string/null | Date of joining (`YYYY-MM-DD`) or `null`           |
| `employmentType`      | string      | Always `"Permanent"`                               |
| `role`                | string      | Lantern360 role (e.g., `"fieldemployee"`, `"hr"`, `"manager"`) |
| `departmentId`        | int/null    | Department ID (e.g., `1` = Sales, `2` = Procurement) |
| `zoneId`              | int/null    | Zone ID (e.g., `1` = North Zone, `7` = Surat Zone)  |
| `reporteeId`          | int         | Reportee user ID in Lantern360 (default: `1`)      |
| `hrManagerId`         | int         | HR Manager user ID in Lantern360 (default: `1`)    |
| `allocatedArea`       | string      | Always `"General"`                                 |
| `birthDate`           | string/null | Date of birth (`YYYY-MM-DD`) or `null`             |
| `address`             | string/null | Permanent address or `null`                        |
| `lantern360UserId`    | string/null | Lantern360 user ID (if synced) or `null`           |
| `lantern360SyncStatus`| string      | `"Synced"`, `"Not Synced"`, or `"Failed"`          |

### Department ID Mapping

| ID | Department              |
|----|-------------------------|
| 1  | Sales                   |
| 2  | Procurement             |
| 3  | HR                      |
| 4  | Other                   |
| 5  | I.C.S & Certification   |
| 8  | QC                      |

### Zone ID Mapping

| ID | Zone              |
|----|-------------------|
| 1  | North Zone        |
| 2  | South Zone        |
| 3  | East Zone         |
| 4  | West Zone         |
| 5  | Central Zone      |
| 6  | Vadodara Zone     |
| 7  | Surat Zone        |
| 8  | Rajkot Zone       |
| 9  | Bhavnagar Zone    |
| 10 | Gandhinagar Zone  |
| 11 | Kamrej Surat      |

### Role Mapping

| Role             | Description          |
|------------------|----------------------|
| `hr`             | HR role              |
| `zonalmanager`   | Zonal Manager role   |
| `admin`          | Admin                |
| `manager`        | Manager role         |
| `fieldemployee`  | Field Employee role  |
| `moderator`      | Moderator            |
| `plant employee` | Plant Employee role  |

### Error Response (403 - Not Authenticated)

If no valid credentials are provided, Frappe returns a standard authentication error:
```json
{
  "exc_type": "AuthenticationError"
}
```

### Important Rules

| Rule | Details |
|------|---------|
| **Pagination** | Starts at page `1` |
| **Default page size** | `100` records |
| **Sort order** | Results sorted by creation date (newest first) |
| **Active filter** | `active_only=1` returns only active employees, `0` returns all |

---

## API 3: Get All Roles (Designations)

Returns all designations (used as roles) from ERPNext. Use this to populate role dropdowns or map employees to designations in Lantern360.

### Endpoint

```
GET {site-url}/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_roles
```

### Authentication

| Header          | Value                                |
|-----------------|--------------------------------------|
| `Authorization` | `token {api_key}:{api_secret}`       |

Requires Frappe API key and secret (provided by admin).

### Query Parameters

None.

### Example Request

```bash
curl -X GET "https://your-site.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_roles" \
  -H "Authorization: token api_key:api_secret"
```

### Success Response (200)

```json
{
  "message": {
    "status": "success",
    "total": 100,
    "roles": [
      "Account Executive",
      "Accountant",
      "CEO",
      "Developer",
      "HR Manager",
      "Managing Director",
      "Software Developer"
    ]
  }
}
```

### Response Fields

| Field   | Type     | Description                                    |
|---------|----------|------------------------------------------------|
| `status`| string   | `"success"` on success                         |
| `total` | int      | Total number of designations returned          |
| `roles` | string[] | Sorted list of all designation names (A-Z)     |

### Error Response (403 - Not Authenticated)

If no valid credentials are provided, Frappe returns a standard authentication error:
```json
{
  "exc_type": "AuthenticationError"
}
```

### Important Rules

| Rule | Details |
|------|---------|
| **Sort order** | Alphabetical (A-Z) |
| **No pagination** | Returns all designations in a single response |
| **Source doctype** | Frappe `Designation` |

---

## API 4: Get All Departments

Returns all non-group departments from ERPNext with their company mapping. Use this to populate department dropdowns or map employees to departments in Lantern360.

### Endpoint

```
GET {site-url}/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_departments
```

### Authentication

| Header          | Value                                |
|-----------------|--------------------------------------|
| `Authorization` | `token {api_key}:{api_secret}`       |

Requires Frappe API key and secret (provided by admin).

### Query Parameters

None.

### Example Request

```bash
curl -X GET "https://your-site.com/api/method/lantern360_integration.lantern360_integration.api.v1.get_all_departments" \
  -H "Authorization: token api_key:api_secret"
```

### Success Response (200)

```json
{
  "message": {
    "status": "success",
    "total": 53,
    "departments": [
      {
        "name": "Accounts - CIPL",
        "departmentName": "Accounts",
        "company": "Cowberry Industries Private Limited"
      },
      {
        "name": "Human Resources - CIPL",
        "departmentName": "Human Resources",
        "company": "Cowberry Industries Private Limited"
      },
      {
        "name": "Sales - OGCPL",
        "departmentName": "Sales",
        "company": "Oxcert Global Corporation Private Limited"
      }
    ]
  }
}
```

### Response Fields

| Field         | Type     | Description                                       |
|---------------|----------|---------------------------------------------------|
| `status`      | string   | `"success"` on success                            |
| `total`       | int      | Total number of departments returned              |
| `departments` | object[] | List of department objects                        |

### Department Object Fields

| Field            | Type   | Description                                                  |
|------------------|--------|--------------------------------------------------------------|
| `name`           | string | Department ID — unique identifier (e.g., `"Sales - CIPL"`)  |
| `departmentName` | string | Department display name (e.g., `"Sales"`)                    |
| `company`        | string | Company the department belongs to                            |

### Error Response (403 - Not Authenticated)

If no valid credentials are provided, Frappe returns a standard authentication error:
```json
{
  "exc_type": "AuthenticationError"
}
```

### Important Rules

| Rule | Details |
|------|---------|
| **Sort order** | Alphabetical by `name` (A-Z) |
| **No pagination** | Returns all departments in a single response |
| **Filter** | Only leaf departments are returned (`is_group = 0`); group/parent departments are excluded |
| **Source doctype** | ERPNext `Department` |
| **Multi-company** | Departments from all companies are returned. Use the `company` field to filter client-side if needed |

---

## Quick Reference

| Item              | API 1: Attendance                     | API 2: Employees                      | API 3: Roles            | API 4: Departments      |
|-------------------|---------------------------------------|---------------------------------------|-------------------------|-------------------------|
| **Method**        | `POST`                                | `GET`                                 | `GET`                   | `GET`                   |
| **Auth**          | `X-API-Key` header                    | `Authorization: token key:secret`     | `Authorization: token`  | `Authorization: token`  |
| **Login required**| No                                    | Yes (API key/secret)                  | Yes (API key/secret)    | Yes (API key/secret)    |
| **Required fields**| `employeeCode`, `action`, `timestamp`, `latitude`, `longitude` | None (all params optional) | None | None |
| **Optional fields**| `location`                           | `page`, `page_size`, `active_only`    | None                    | None                    |
| **Returns**       | Checkin confirmation                  | Paginated employee list               | All designations        | All leaf departments    |

---

## Contact

For API access credentials or questions, contact the ERPNext admin team.
