"""Tests for the CO1-I47 leave endpoints in api/v1.py.

Run:
  bench --site cowberry.com run-tests \
    --module lantern360_integration.lantern360_integration.api.test_v1_leave

The endpoints read frappe.form_dict (GET) or kwargs (POST) and gate on
X-API-Key. Tests patch _validate_api_key so they don't need the header, and
set frappe.form_dict for the GET endpoints.
"""
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from lantern360_integration.lantern360_integration.api import v1


def _bypass_api_key():
	return patch.object(v1, "_validate_api_key", return_value=True)


def _employee_with_leaves():
	row = frappe.db.sql(
		"SELECT employee FROM `tabLeave Application` GROUP BY employee "
		"ORDER BY COUNT(*) DESC LIMIT 1",
		as_dict=True,
	)
	return row[0].employee if row else None


def _manager_with_reports():
	row = frappe.db.sql(
		"SELECT reports_to FROM `tabEmployee` WHERE ifnull(reports_to,'')!='' "
		"GROUP BY reports_to ORDER BY COUNT(*) DESC LIMIT 1",
		as_dict=True,
	)
	return row[0].reports_to if row else None


class TestLeaveHelpers(IntegrationTestCase):

	def test_normalize_status_maps_pending_to_open(self):
		self.assertEqual(v1._normalize_status("Pending"), "Open")
		self.assertEqual(v1._normalize_status("pending"), "Open")
		self.assertEqual(v1._normalize_status("Approved"), "Approved")
		self.assertEqual(v1._normalize_status("Cancelled"), "Cancelled")
		self.assertIsNone(v1._normalize_status(None))
		self.assertIsNone(v1._normalize_status(""))

	def test_effective_status_from_docstatus(self):
		self.assertEqual(v1._effective_status({"docstatus": 2, "status": "Approved"}), "Cancelled")
		self.assertEqual(v1._effective_status({"docstatus": 1, "status": "Approved"}), "Approved")
		self.assertEqual(v1._effective_status({"docstatus": 0, "status": "Open"}), "Open")
		self.assertEqual(v1._effective_status({"docstatus": 0, "status": None}), "Open")

	def test_leave_row_shape(self):
		row = {
			"name": "HR-LAP-TEST", "custom_lantern360_leave_id": "LV-1",
			"employee": "CB1", "employee_name": "Test", "leave_type": "Sick Leave",
			"from_date": "2026-05-04", "to_date": "2026-05-05",
			"total_leave_days": 2.0, "half_day": 0, "half_day_date": None,
			"status": "Open", "docstatus": 0, "description": "Fever",
			"leave_approver": None, "creation": None, "modified": None,
		}
		out = v1._leave_row(row)
		for key in ("leave_application", "lantern360_leave_id", "employee_code",
		            "leave_type", "from_date", "to_date", "total_days", "half_day",
		            "status", "reason", "approver_name", "approved_on"):
			self.assertIn(key, out)
		self.assertEqual(out["status"], "Open")
		self.assertEqual(out["total_days"], 2.0)
		self.assertFalse(out["half_day"])

	def test_hr_scope_via_settings_list(self):
		emp = _employee_with_leaves()
		self.assertIsNotNone(emp)
		settings = frappe.get_single("Lantern360 Settings")
		original = settings.hr_employee_codes
		try:
			frappe.db.set_value("Lantern360 Settings", "Lantern360 Settings",
			                    "hr_employee_codes", emp, update_modified=False)
			frappe.clear_cache(doctype="Lantern360 Settings")
			self.assertTrue(v1._is_hr_scope(emp))
			self.assertFalse(v1._is_hr_scope("CB-NONEXISTENT-XYZ"))
		finally:
			frappe.db.set_value("Lantern360 Settings", "Lantern360 Settings",
			                    "hr_employee_codes", original, update_modified=False)
			frappe.clear_cache(doctype="Lantern360 Settings")

	def test_direct_report_ids_uses_reports_to(self):
		mgr = _manager_with_reports()
		self.assertIsNotNone(mgr)
		reports = v1._direct_report_ids(mgr)
		self.assertGreater(len(reports), 0)
		self.assertNotIn(mgr, reports)  # manager excluded from own reports


class TestListEndpoints(IntegrationTestCase):

	def test_list_for_employee_envelope(self):
		emp = _employee_with_leaves()
		frappe.form_dict = frappe._dict({"employee_code": emp})
		with _bypass_api_key():
			res = v1.list_leaves_for_employee()
		self.assertTrue(res["success"])
		self.assertEqual(res["employee_code"], emp)
		self.assertGreater(res["total"], 0)
		# every row belongs to this employee
		for r in res["leaves"]:
			self.assertEqual(r["employee_code"], emp)

	def test_list_for_employee_missing_code(self):
		frappe.form_dict = frappe._dict({})
		with _bypass_api_key():
			res = v1.list_leaves_for_employee()
		self.assertFalse(res["success"])
		self.assertIn("employee_code", res["error"])

	def test_list_for_employee_status_filter(self):
		emp = _employee_with_leaves()
		frappe.form_dict = frappe._dict({"employee_code": emp, "status": "Approved"})
		with _bypass_api_key():
			res = v1.list_leaves_for_employee()
		self.assertTrue(res["success"])
		for r in res["leaves"]:
			self.assertEqual(r["status"], "Approved")

	def test_list_for_reportee_envelope(self):
		mgr = _manager_with_reports()
		frappe.form_dict = frappe._dict({"manager_employee_code": mgr})
		with _bypass_api_key():
			res = v1.list_leaves_for_reportee()
		self.assertTrue(res["success"])
		self.assertEqual(res["manager_employee_code"], mgr)
		# leaves (if any) must belong to a direct report, never the manager
		direct = v1._direct_report_ids(mgr)
		for r in res["leaves"]:
			self.assertIn(r["employee_code"], direct)

	def test_list_hr_requires_hr_scope(self):
		# A random employee who is NOT in the HR list must be rejected.
		emp = _employee_with_leaves()
		frappe.form_dict = frappe._dict({"caller_employee_code": emp})
		with _bypass_api_key():
			res = v1.list_leaves_hr()
		self.assertFalse(res["success"])
		self.assertIn("HR-scope", res["error"])

	def test_list_hr_allows_listed_caller(self):
		emp = _employee_with_leaves()
		original = frappe.db.get_single_value("Lantern360 Settings", "hr_employee_codes")
		try:
			frappe.db.set_value("Lantern360 Settings", "Lantern360 Settings",
			                    "hr_employee_codes", emp, update_modified=False)
			frappe.clear_cache(doctype="Lantern360 Settings")
			frappe.form_dict = frappe._dict({"caller_employee_code": emp})
			with _bypass_api_key():
				res = v1.list_leaves_hr()
			self.assertTrue(res["success"])
			self.assertEqual(res["caller_employee_code"], emp)
		finally:
			frappe.db.set_value("Lantern360 Settings", "Lantern360 Settings",
			                    "hr_employee_codes", original, update_modified=False)
			frappe.clear_cache(doctype="Lantern360 Settings")


class TestApproveRejectGuards(IntegrationTestCase):

	def test_approve_missing_fields(self):
		with _bypass_api_key():
			res = v1.approve_leave_application(approver_employee_code="CB1")
		self.assertFalse(res["success"])
		self.assertIn("lantern360_leave_id", res["error"])

	def test_approve_unknown_leave(self):
		emp = _employee_with_leaves()
		with _bypass_api_key():
			res = v1.approve_leave_application(
				approver_employee_code=emp,
				lantern360_leave_id="LV-DOES-NOT-EXIST-9999",
			)
		self.assertFalse(res["success"])
		self.assertIn("not found", res["error"].lower())

	def test_reject_requires_reason(self):
		emp = _employee_with_leaves()
		with _bypass_api_key():
			res = v1.reject_leave_application(
				approver_employee_code=emp,
				lantern360_leave_id="LV-WHATEVER",
			)
		self.assertFalse(res["success"])
		self.assertIn("reason", res["error"].lower())


class TestModifyGuards(IntegrationTestCase):

	def test_modify_requires_hr(self):
		emp = _employee_with_leaves()  # not HR
		with _bypass_api_key():
			res = v1.modify_leave_application(
				caller_employee_code=emp,
				lantern360_leave_id="LV-1",
				reason="x",
			)
		self.assertFalse(res["success"])
		self.assertIn("HR-scope", res["error"])

	def test_modify_missing_fields(self):
		with _bypass_api_key():
			res = v1.modify_leave_application(caller_employee_code="CB1")
		self.assertFalse(res["success"])
		self.assertIn("lantern360_leave_id", res["error"])


class TestCancelExtended(IntegrationTestCase):
	"""Exercise the extended cancel against a freshly-created Open leave."""

	def setUp(self):
		self.emp = _employee_with_leaves()
		self.lid = "LV-TEST-CANCEL-001"
		# Leave Application delete / workflow paths read frappe.request; bind a
		# minimal stub so the test mirrors the real HTTP context.
		import types
		self._orig_request = getattr(frappe.local, "request", None)
		frappe.local.request = types.SimpleNamespace(
			data=b"", headers={}, method="POST", args={}, form={})
		# Clean any leftover
		existing = frappe.db.get_value(
			"Leave Application", {"custom_lantern360_leave_id": self.lid}, "name")
		if existing:
			frappe.delete_doc("Leave Application", existing, ignore_permissions=True, force=True)
		frappe.db.commit()

	def tearDown(self):
		existing = frappe.db.get_value(
			"Leave Application", {"custom_lantern360_leave_id": self.lid}, "name")
		if existing:
			try:
				doc = frappe.get_doc("Leave Application", existing)
				if doc.docstatus == 1:
					doc.cancel()
				frappe.delete_doc("Leave Application", existing, ignore_permissions=True, force=True)
			except Exception:
				pass
		frappe.db.commit()
		frappe.local.request = self._orig_request

	def _make_open_leave(self):
		"""Create an Open Lantern360 leave for self.emp directly (no HTTP layer)."""
		from frappe.utils import add_days, today
		fd = add_days(today(), 200)  # far future to avoid overlap with real data
		try:
			doc = frappe.new_doc("Leave Application")
			doc.employee = self.emp
			doc.leave_type = "Leave Without Pay"
			doc.from_date = fd
			doc.to_date = fd
			doc.description = "test cancel"
			doc.status = "Open"
			doc.follow_via_email = 0
			doc.custom_leave_source_system = "Lantern360"
			doc.custom_lantern360_leave_id = self.lid
			doc.flags.ignore_permissions = True
			doc.insert(ignore_permissions=True)
			frappe.db.commit()
			return {"success": True, "leave_application": doc.name}
		except Exception as e:
			return {"success": False, "error": str(e)}

	def test_cancel_open_then_idempotent_notfound(self):
		created = self._make_open_leave()
		if not created.get("success"):
			self.skipTest(f"could not create test leave: {created.get('error')}")
		# Cancel the Open leave (owner cancels own)
		with _bypass_api_key():
			res = v1.cancel_leave_application(
				employeeCode=self.emp, lantern360LeaveId=self.lid, reason="changed mind")
		self.assertTrue(res["success"], res.get("error"))
		# Now it's deleted — second cancel returns not-found
		with _bypass_api_key():
			res2 = v1.cancel_leave_application(
				employeeCode=self.emp, lantern360LeaveId=self.lid)
		self.assertFalse(res2["success"])
		self.assertIn("not found", res2["error"].lower())

	def test_cancel_unauthorized_caller(self):
		created = self._make_open_leave()
		if not created.get("success"):
			self.skipTest(f"could not create test leave: {created.get('error')}")
		# A different, non-HR employee tries to cancel — must be forbidden.
		other = frappe.db.sql(
			"SELECT name FROM `tabEmployee` WHERE name != %s AND status='Active' LIMIT 1",
			self.emp,
		)
		other_emp = other[0][0] if other else None
		if not other_emp:
			self.skipTest("no second employee")
		with _bypass_api_key():
			res = v1.cancel_leave_application(
				employeeCode=other_emp, lantern360LeaveId=self.lid)
		self.assertFalse(res["success"])
		self.assertIn("authorised", res["error"].lower())
