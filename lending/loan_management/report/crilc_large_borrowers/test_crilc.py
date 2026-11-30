# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import flt

from erpnext.selling.doctype.customer.test_customer import get_customer_dict

from lending.loan_management.doctype.process_loan_classification.process_loan_classification import (
	create_process_loan_classification,
)
from lending.loan_management.doctype.process_loan_demand.process_loan_demand import (
	process_daily_loan_demands,
)
from lending.loan_management.report.crilc_large_borrowers.crilc_large_borrowers import (
	execute as large_borrowers,
)
from lending.loan_management.report.crilc_weekly_defaults.crilc_weekly_defaults import (
	execute as weekly_defaults,
)
from lending.tests.test_utils import (
	create_loan,
	loan_classification_ranges,
	make_loan_disbursement_entry,
)
from lending.tests.utils import LendingTestSuite

PRODUCT = "Term Loan Product 4"
COMPANY = "_Test Company"


class TestCRILC(LendingTestSuite):
	@classmethod
	def make_class_data(cls):
		loan_classification_ranges()

	def setUp(self):
		frappe.db.set_value("Loan Product", PRODUCT, "days_past_due_threshold_for_npa", 90)
		self.large = frappe.get_doc(get_customer_dict("_Test CRILC Fleet Owner")).insert().name
		self.small = frappe.get_doc(get_customer_dict("_Test CRILC Small Borrower")).insert().name

	def make_loan(self, customer, disbursement_date="2024-03-05", repayment_start_date="2024-04-05"):
		loan = create_loan(
			customer,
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

	def switch_on(self, threshold):
		frappe.db.set_value("Company", COMPANY, {"report_crilc": 1, "crilc_exposure_threshold": threshold})

	def test_reports_are_empty_until_the_company_reports_to_crilc(self):
		self.make_loan(self.large)
		frappe.db.set_value("Company", COMPANY, "report_crilc", 0)
		for report, filters in (
			(large_borrowers, {"company": COMPANY, "as_on_date": "2024-04-30"}),
			(weekly_defaults, {"company": COMPANY, "week_ending": "2024-04-05"}),
		):
			_columns, data, message = report(filters)
			self.assertEqual(data, [])
			self.assertIn("CRILC reporting is off", message)

	def test_a_borrower_is_reported_once_their_loans_together_reach_the_threshold(self):
		# Two loans of 1,00,000 make 2,00,000 for the fleet owner; the other borrower has one
		overdue = self.make_loan(self.large)
		second = self.make_loan(self.large, "2024-04-01", "2024-05-05")
		self.make_loan(self.small)
		process_daily_loan_demands(posting_date="2024-04-05", loan=overdue)
		for date in ("2024-04-05", "2024-04-30"):
			create_process_loan_classification(posting_date=date, loan=overdue, force_update_dpd_in_loan=1)
		self.switch_on(150000)

		_columns, data = large_borrowers({"company": COMPANY, "as_on_date": "2024-04-30"})
		rows = {row["loan"]: row for row in data}
		self.assertEqual({row["borrower"] for row in data} & {self.large, self.small}, {self.large})
		self.assertEqual(set(rows) & {overdue, second}, {overdue, second})
		# A loan counts at the higher of sanctioned and outstanding; overdue interest lifts the first
		for loan in (overdue, second):
			self.assertEqual(flt(rows[loan]["exposure"]), max(100000, flt(rows[loan]["outstanding"])))
		self.assertGreater(flt(rows[overdue]["exposure"]), 100000)
		self.assertEqual(
			flt(rows[second]["borrower_exposure"]), flt(rows[overdue]["exposure"]) + flt(rows[second]["exposure"])
		)
		self.assertEqual(
			(rows[overdue]["status"], str(rows[overdue]["status_since"]), rows[overdue]["days_past_due"]),
			("SMA-0", "2024-04-05", 26),
		)
		self.assertEqual(rows[second]["status"], "Standard")

		# Above the fleet owner's total, nobody is reported
		self.switch_on(250000)
		_columns, data = large_borrowers({"company": COMPANY, "as_on_date": "2024-04-30"})
		self.assertNotIn(self.large, {row["borrower"] for row in data})

	def test_the_weekly_return_lists_moves_into_and_out_of_default(self):
		overdue = self.make_loan(self.large)
		self.make_loan(self.large, "2024-04-01", "2024-05-05")
		process_daily_loan_demands(posting_date="2024-04-05", loan=overdue)
		for date in ("2024-04-05", "2024-05-05"):
			create_process_loan_classification(posting_date=date, loan=overdue, force_update_dpd_in_loan=1)
		self.switch_on(150000)

		# The week to Friday 5 Apr 2024: the first EMI went unpaid
		_columns, data = weekly_defaults({"company": COMPANY, "week_ending": "2024-04-05"})
		events = [(row["event"], str(row["event_date"])) for row in data if row["loan"] == overdue]
		self.assertEqual(events, [("Into SMA-0", "2024-04-05")])

		# The week to Friday 10 May: 31 days overdue on 5 May
		_columns, data = weekly_defaults({"company": COMPANY, "week_ending": "2024-05-10"})
		events = sorted((row["event"], str(row["event_date"])) for row in data if row["loan"] == overdue)
		self.assertEqual(events, [("Into SMA-1", "2024-05-05"), ("Out of SMA-0", "2024-05-05")])

		# A quiet week has nothing for the loan
		_columns, data = weekly_defaults({"company": COMPANY, "week_ending": "2024-04-19"})
		self.assertNotIn(overdue, {row["loan"] for row in data})
