# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import flt, getdate

from erpnext.selling.doctype.customer.test_customer import get_customer_dict

from lending.loan_management.doctype.credit_information_submission import (
	credit_information_submission as cis,
)
from lending.loan_management.doctype.process_loan_classification.process_loan_classification import (
	create_process_loan_classification,
)
from lending.loan_management.doctype.process_loan_demand.process_loan_demand import (
	process_daily_loan_demands,
)
from lending.tests.test_utils import (
	create_loan,
	loan_classification_ranges,
	make_loan_disbursement_entry,
)
from lending.tests.utils import LendingTestSuite

PRODUCT = "Term Loan Product 4"


class TestCreditInformationSubmission(LendingTestSuite):
	@classmethod
	def make_class_data(cls):
		loan_classification_ranges()

	def setUp(self):
		frappe.db.set_value(
			"Loan Product",
			PRODUCT,
			{"days_past_due_threshold_for_npa": 90, "bureau_account_type": "05 - Personal Loan"},
		)
		customer = frappe.get_doc(get_customer_dict("_Test CIC Borrower"))
		customer.customer_type = "Individual"
		customer.insert()
		frappe.db.set_value(
			"Customer", customer.name, {"email_id": "borrower@example.com", "mobile_no": "9876543210"}
		)
		self.customer = customer.name
		self.membership = frappe.get_doc(
			{
				"doctype": "Credit Bureau Membership",
				"company": "_Test Company",
				"credit_bureau": "TransUnion CIBIL",
				"member_id": "NB00000001",
				"member_short_name": "TESTFIN",
				"reporting_user_id": "NB00000001USR",
				"reporting_password": "secret",
			}
		).insert()

	def make_loan(self, disbursement_date, repayment_start_date):
		loan = create_loan(
			self.customer,
			PRODUCT,
			100000,
			"Repay Over Number of Periods",
			22,
			repayment_start_date=repayment_start_date,
			posting_date=disbursement_date,
			rate_of_interest=8.5,
			applicant_type="Customer",
		)
		loan.submit()
		make_loan_disbursement_entry(
			loan.name, loan.loan_amount, disbursement_date=disbursement_date, repayment_start_date=repayment_start_date
		)
		return loan.name

	def make_overdue_loan(self):
		# First EMI due 5 Apr 2024 and never paid
		loan = self.make_loan("2024-03-05", "2024-04-05")
		process_daily_loan_demands(posting_date="2024-04-05", loan=loan)
		for date in ("2024-04-05", "2024-04-30"):
			create_process_loan_classification(posting_date=date, loan=loan, force_update_dpd_in_loan=1)
		return loan

	def submission(self, reference_date, submit=True):
		doc = frappe.new_doc("Credit Information Submission")
		doc.credit_bureau_membership = self.membership.name
		doc.reference_date = reference_date
		doc.set_accounts()
		doc.insert()
		if submit:
			# The test site has no outgoing email account
			with patch("frappe.sendmail"):
				doc.submit()
		return doc

	def rows(self, doc):
		return {row.loan: row for row in doc.accounts}

	def test_a_full_cycle_reports_each_open_account_with_its_codes(self):
		loan = self.make_overdue_loan()

		with self.assertRaisesRegex(frappe.ValidationError, "must be the 9th, 16th, 23rd"):
			self.submission("2024-04-10")

		doc = self.submission("2024-04-30", submit=False)
		self.assertEqual((doc.submission_type, str(doc.due_by)), ("Full", "2024-05-05"))
		row = self.rows(doc)[loan]
		self.assertEqual(
			(row.reason, row.record_format, row.account_type, row.payment_frequency, str(row.date_opened)),
			("Overdue", "Consumer", "05", "03", "2024-03-05"),
		)
		self.assertEqual((row.days_past_due, row.asset_classification), (26, "05"))
		self.assertGreater(flt(row.amount_overdue), 0)
		self.assertEqual((flt(row.sanctioned_amount), row.email_id), (100000, "borrower@example.com"))

		with self.assertRaisesRegex(frappe.ValidationError, "already covers"):
			self.submission("2024-04-30")

		# Submitting it tells the borrower their overdue was reported
		with patch("frappe.sendmail") as sendmail:
			doc.submit()
		self.assertEqual(sendmail.call_args.kwargs["recipients"], ["borrower@example.com"])
		self.assertIn("26 days past due", sendmail.call_args.kwargs["message"])
		self.assertEqual(frappe.db.get_value("Credit Information Account", row.name, "alert_sent"), 1)

	def test_an_alert_that_cannot_be_sent_leaves_the_row_unsent(self):
		loan = self.make_overdue_loan()
		doc = self.submission("2024-04-30", submit=False)
		with patch("frappe.sendmail", side_effect=frappe.OutgoingEmailError("No email account")):
			doc.submit()
		self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, "status"), "Submitted")
		self.assertEqual(frappe.db.get_value("Credit Information Account", self.rows(doc)[loan].name, "alert_sent"), 0)

	def test_an_incremental_cycle_sends_only_new_overdue_changed_and_closed_accounts(self):
		overdue = self.make_overdue_loan()
		current = self.make_loan("2024-04-01", "2024-05-05")
		# The current loan must reach the bureau once, so its borrower's details are complete
		full = self.submission("2024-04-30", submit=False)
		self.complete_borrower(self.rows(full)[current])
		full.save()
		with patch("frappe.sendmail"):
			full.submit()
		self.assertEqual(set(self.rows(full)) & {overdue, current}, {overdue, current})

		# Nothing changed on the current loan; a third loan opens; the current one then closes
		new = self.make_loan("2024-05-02", "2024-06-05")
		first = self.submission("2024-05-09")
		rows = self.rows(first)
		self.assertEqual((rows[overdue].reason, rows[new].reason), ("Overdue", "New"))
		self.assertNotIn(current, rows)

		frappe.db.set_value("Loan", current, {"status": "Closed", "closure_date": "2024-05-12"})
		second = self.submission("2024-05-16")
		self.assertEqual(
			(self.rows(second)[current].reason, str(self.rows(second)[current].date_closed)),
			("Closed", "2024-05-12"),
		)

		# A closed account is reported once
		self.assertNotIn(current, self.rows(self.submission("2024-05-23")))

	def complete_borrower(self, row):
		# What a lead and an address would give; this borrower has neither
		row.update(
			{
				"borrower_name": "Haren Patel",
				"date_of_birth": "1985-08-15",
				"gender": "Male",
				"pan": "ABCPD1234E",
				"address_line": "Flat 4, MG Road",
				"city": "Pune",
				"state": "Maharashtra",
				"pincode": "411001",
			}
		)

	def test_the_file_holds_only_the_accounts_the_bureau_would_accept(self):
		overdue = self.make_overdue_loan()
		current = self.make_loan("2024-04-01", "2024-05-05")
		doc = self.submission("2024-04-30", submit=False)

		# The balance is the principal outstanding; overdue interest is only in the overdue amount
		outstanding = sum(
			flt(row["pending_principal_amount"])
			for row in cis.get_outstanding_rows({"company": "_Test Company", "as_on_date": "2024-04-30", "loans": [overdue]})
		)
		self.assertEqual(flt(self.rows(doc)[overdue].current_balance), flt(outstanding))

		# Neither borrower has a date of birth or an address yet
		self.assertIn("Date of Birth is missing", self.rows(doc)[overdue].problems)
		self.assertEqual(doc.rows_with_problems, doc.total_accounts)

		# Staff complete the overdue borrower's details on the snapshot
		self.complete_borrower(self.rows(doc)[overdue])
		doc.save()
		self.assertFalse(self.rows(doc)[overdue].problems)
		self.assertEqual(doc.rows_with_problems, doc.total_accounts - 1)

		file_url = doc.make_file()
		file = frappe.get_doc("File", {"file_url": file_url})
		content = file.get_content()
		content = content.decode() if isinstance(content, bytes) else content
		self.assertTrue(file.is_private)
		self.assertTrue(file.file_name.startswith("NB00000001-"))
		self.assertTrue(content.startswith("TUDF12NB00000001USR"))
		self.assertIn(f"03{len(overdue):02d}{overdue}", content)
		self.assertNotIn(current, content)
		self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, "rows_in_file"), 1)

		# Regenerating replaces the file, so only one copy of the password stays
		doc.reload()
		doc.make_file()
		self.assertEqual(
			frappe.db.count("File", {"attached_to_doctype": doc.doctype, "attached_to_name": doc.name}), 1
		)

	def test_an_account_left_out_or_rejected_is_sent_again(self):
		overdue = self.make_overdue_loan()
		current = self.make_loan("2024-04-01", "2024-05-05")
		full = self.submission("2024-04-30", submit=False)
		self.complete_borrower(self.rows(full)[current])
		full.save()
		with patch("frappe.sendmail"):
			full.submit()

		# The bureau rejected the current loan's record after the upload
		full.reload()
		self.rows(full)[current].bureau_rejection = "Account number shorter than the minimum"
		full.save()
		self.assertEqual(frappe.db.get_value(full.doctype, full.name, "status"), "Submitted")

		# Unchanged, it would be left out of the next cycle; rejected, it is sent again
		rows = self.rows(self.submission("2024-05-09", submit=False))
		self.assertEqual(rows[current].reason, "Resent")
		self.assertEqual(rows[overdue].reason, "Overdue")

	def test_the_daily_job_drafts_each_cycle_once(self):
		self.make_overdue_loan()
		with patch.object(cis, "nowdate", return_value="2024-05-02"):
			cis.create_due_submissions()
			cis.create_due_submissions()

		drafts = frappe.get_all(
			"Credit Information Submission",
			filters={"credit_bureau_membership": self.membership.name},
			fields=["reference_date", "submission_type", "docstatus", "total_accounts"],
		)
		self.assertEqual(len(drafts), 1)
		self.assertEqual(
			(getdate(drafts[0].reference_date), drafts[0].submission_type, drafts[0].docstatus),
			(getdate("2024-04-30"), "Full", 0),
		)
		self.assertGreater(drafts[0].total_accounts, 0)
