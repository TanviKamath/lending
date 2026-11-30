# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import getdate

from erpnext.selling.doctype.customer.test_customer import get_customer_dict

from lending.loan_management.doctype.loan_repayment.loan_repayment import calculate_amounts
from lending.loan_management.doctype.loan_sma_movement.loan_sma_movement import (
	close_sma_of_ended_loans,
	get_sma_category,
)
from lending.loan_management.doctype.process_loan_classification.process_loan_classification import (
	create_process_loan_classification,
)
from lending.loan_management.doctype.process_loan_demand.process_loan_demand import (
	process_daily_loan_demands,
)
from lending.loan_management.report.sma_and_npa_accounts.sma_and_npa_accounts import (
	execute as sma_and_npa_accounts,
)
from lending.tests.test_utils import (
	create_loan,
	create_repayment_entry,
	loan_classification_ranges,
	make_loan_disbursement_entry,
)
from lending.tests.utils import LendingTestSuite

PRODUCT = "Term Loan Product 4"


class TestLoanSMAMovement(LendingTestSuite):
	@classmethod
	def make_class_data(cls):
		loan_classification_ranges()

	def setUp(self):
		frappe.db.set_value("Loan Product", PRODUCT, "days_past_due_threshold_for_npa", 90)
		self.customer = frappe.get_doc(get_customer_dict("_Test SMA Borrower")).insert().name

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

	def classify(self, loan, posting_date):
		create_process_loan_classification(posting_date=posting_date, loan=loan, force_update_dpd_in_loan=1)

	def movements(self, loan):
		return [
			(row.category, str(row.from_date), str(row.to_date) if row.to_date else None)
			for row in frappe.get_all(
				"Loan SMA Movement",
				filters={"loan": loan},
				fields=["category", "from_date", "to_date"],
				order_by="from_date",
			)
		]

	def assert_sma(self, loan, category, since):
		# A loan never in SMA keeps the empty Select as ""; one that left SMA holds NULL
		current, current_since = frappe.db.get_value("Loan", loan, ["sma_category", "sma_since"])
		self.assertEqual((current or None, current_since), (category, getdate(since) if since else None))

	def test_rbi_bands(self):
		self.assertEqual(
			[get_sma_category(days, 0) for days in (0, 1, 30, 31, 60, 61, 90, 120)],
			[None, "SMA-0", "SMA-0", "SMA-1", "SMA-1", "SMA-2", "SMA-2", "SMA-2"],
		)
		self.assertEqual(get_sma_category(45, 1), "NPA")

	def test_loan_moves_through_the_bands_to_npa(self):
		# First EMI due on 5 Apr and never paid: the day-end run counts that day as day 1
		loan = self.make_loan("2024-03-05", "2024-04-05")
		process_daily_loan_demands(posting_date="2024-04-05", loan=loan)

		self.classify(loan, "2024-04-05")
		self.assert_sma(loan, "SMA-0", "2024-04-05")
		self.classify(loan, "2024-05-04")
		self.classify(loan, "2024-05-05")
		self.assert_sma(loan, "SMA-1", "2024-05-05")
		self.classify(loan, "2024-06-04")
		self.assert_sma(loan, "SMA-2", "2024-06-04")

		# Run again for 5 May: the history from that day on is replaced, not added to
		self.classify(loan, "2024-05-05")
		self.assertEqual(
			self.movements(loan),
			[("SMA-0", "2024-04-05", "2024-05-05"), ("SMA-1", "2024-05-05", None)],
		)

		self.classify(loan, "2024-06-04")
		self.classify(loan, "2024-07-04")
		self.assert_sma(loan, None, None)
		self.assertEqual(
			self.movements(loan),
			[
				("SMA-0", "2024-04-05", "2024-05-05"),
				("SMA-1", "2024-05-05", "2024-06-04"),
				("SMA-2", "2024-06-04", "2024-07-04"),
				("NPA", "2024-07-04", None),
			],
		)

		# As on 20 May the loan was SMA-1, entered 15 days before, at 31 days past due when last classified
		_columns, data = sma_and_npa_accounts({"company": "_Test Company", "as_on_date": "2024-05-20"})
		row = next(row for row in data if row["loan"] == loan)
		self.assertEqual(
			(row["category"], str(row["since"]), row["days_in_category"], row["days_past_due"]),
			("SMA-1", "2024-05-05", 15, 31),
		)
		self.assertGreater(row["principal_overdue"], 0)

	def test_a_loan_closed_while_in_sma_leaves_it(self):
		loan = self.make_loan("2024-03-05", "2024-04-05")
		process_daily_loan_demands(posting_date="2024-04-05", loan=loan)
		self.classify(loan, "2024-04-05")

		# Closed by a repayment that never reclassified it; the day-end run then skips it
		frappe.db.set_value("Loan", loan, "status", "Closed")
		close_sma_of_ended_loans(getdate("2024-04-20"))
		self.assertEqual(self.movements(loan), [("SMA-0", "2024-04-05", "2024-04-20")])
		self.assert_sma(loan, None, None)

	def test_npa_spreads_to_and_lifts_from_the_borrowers_other_loans(self):
		overdue = self.make_loan("2024-03-05", "2024-04-05")
		current = self.make_loan("2024-06-05", "2024-07-05")
		process_daily_loan_demands(posting_date="2024-04-05", loan=overdue)

		self.classify(overdue, "2024-07-04")
		self.assertEqual(self.movements(current), [("NPA", "2024-07-04", None)])
		_columns, data = sma_and_npa_accounts(
			{"company": "_Test Company", "as_on_date": "2024-07-04", "category": "NPA"}
		)
		self.assertEqual({row["loan"] for row in data} & {overdue, current}, {overdue, current})

		# All arrears paid: both loans leave NPA together, on the day the NPA log lifts it
		dues = calculate_amounts(overdue, "2024-07-04")["payable_amount"]
		create_repayment_entry(overdue, "2024-07-04", dues).submit()
		self.classify(overdue, "2024-07-05")
		self.classify(overdue, "2024-07-06")
		lifted_on = frappe.db.get_value("Loan NPA Log", {"loan": current, "npa": 0}, "npa_date")
		self.assertTrue(lifted_on, "the borrower never left NPA")
		for loan in (overdue, current):
			self.assertEqual(self.movements(loan), [("NPA", "2024-07-04", str(lifted_on))])
			self.assert_sma(loan, None, None)
