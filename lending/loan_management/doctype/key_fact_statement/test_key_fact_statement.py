# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from lending.loan_management.doctype.key_fact_statement.key_fact_statement import (
	acknowledge,
	add_working_days,
	get_apr,
	make_key_fact_statement,
)
from lending.loan_management.doctype.loan_application.loan_application import create_loan
from lending.tests.test_utils import create_charge_master, create_loan_product
from lending.tests.utils import LendingTestSuite

PRODUCT = "_Test KFS Personal Loan"
APPLICANT = "_Test Customer 1"


class TestKeyFactStatement(LendingTestSuite):
	def setUp(self):
		product = create_loan_product("KFS-PL", PRODUCT, 1000000, 15, emi_rounding_method="No Rounding")
		product.requires_kfs = 1
		product.loan_charges = []
		# RBI's Annex B example: ₹240 to the lender and ₹160 to a third party, both taken at disbursal
		self.add_charge(product, "Processing Fee", amount=240)
		self.add_charge(product, "_Test KFS Insurance", amount=160, payable_to="Third Party")
		product.save()
		self.product = product
		frappe.db.set_single_value(
			"Lending Settings",
			{"grievance_officer_name": "Asha Rao", "grievance_officer_email": "grievance@example.com"},
		)

	def add_charge(self, product, charge, **values):
		create_charge_master(charge)
		product.append(
			"loan_charges",
			{
				"charge_type": charge,
				"charge_based_on": "Fixed Amount",
				"income_account": "Processing Fee Income Account - _TC",
				**values,
			},
		)

	def make_application(self, loan_amount=20000, periods=24):
		application = frappe.get_doc(
			{
				"doctype": "Loan Application",
				"applicant_type": "Customer",
				"applicant": APPLICANT,
				"company": "_Test Company",
				"loan_product": self.product.name,
				"posting_date": nowdate(),
				"is_term_loan": 1,
				"loan_amount": loan_amount,
				"rate_of_interest": 15,
				"repayment_method": "Repay Over Number of Periods",
				"repayment_periods": periods,
				"repayment_frequency": "Monthly",
				"applicant_email_address": "borrower@example.com",
				"status": "Approved",
			}
		)
		application.insert()
		application.submit()
		return application.name

	def test_apr_matches_the_rbi_example(self):
		kfs = frappe.get_doc("Key Fact Statement", make_key_fact_statement(self.make_application()))

		self.assertEqual(kfs.number_of_instalments, 24)
		self.assertAlmostEqual(flt(kfs.instalment_amount), 969.73, places=2)
		self.assertEqual((flt(kfs.total_upfront_charges), flt(kfs.net_disbursed_amount)), (400, 19600))
		self.assertEqual(round(flt(kfs.total_interest)), 3274)
		self.assertEqual(flt(kfs.apr), 17.07)
		self.assertEqual([row.in_apr for row in kfs.charges], [1, 1])
		self.assertEqual(kfs.grievance_officer_name, "Asha Rao")

		printed = frappe.get_print("Key Fact Statement", kfs.name, print_format="Key Fact Statement")
		self.assertIn("17.07", printed)
		self.assertIn("A third party, through the lender (8B)", printed)

	def test_statutory_and_contingent_charges_stay_out_of_the_apr(self):
		self.add_charge(self.product, "_Test KFS Stamp Duty", amount=100, is_statutory=1)
		self.add_charge(self.product, "_Test KFS Service Fee", amount=10, charge_event="Recurring")
		self.add_charge(
			self.product, "_Test KFS Bounce Charge", amount=500, charge_event="Contingent", kfs_description="₹500 a bounce"
		)
		self.product.save()

		kfs = frappe.get_doc("Key Fact Statement", make_key_fact_statement(self.make_application()))
		charges = {row.charge: row for row in kfs.charges}

		# The stamp duty is taken at disbursal but is not a cost of credit; the bounce charge may never arise
		self.assertEqual(flt(kfs.net_disbursed_amount), 19500)
		self.assertEqual((charges["_Test KFS Stamp Duty"].in_apr, charges["_Test KFS Bounce Charge"].in_apr), (0, 0))
		self.assertEqual(flt(charges["_Test KFS Bounce Charge"].amount), 0)
		self.assertEqual(flt(kfs.total_recurring_charges), 240)
		self.assertEqual(
			flt(kfs.apr), get_apr(19600, [flt(row.instalment_amount) + 10 for row in kfs.schedule], 12)
		)
		self.assertGreater(flt(kfs.apr), 17.07)

		printed = frappe.get_print("Key Fact Statement", kfs.name, print_format="Key Fact Statement")
		self.assertIn("₹500 a bounce", printed)

	def test_loan_needs_the_acknowledged_statement_on_the_same_terms(self):
		application = self.make_application()

		with self.assertRaisesRegex(frappe.ValidationError, "has not acknowledged"):
			create_loan(application).insert()

		kfs = frappe.get_doc("Key Fact Statement", make_key_fact_statement(application))
		kfs.submit()
		self.assertEqual(kfs.status, "Issued")
		with self.assertRaisesRegex(frappe.ValidationError, "has not acknowledged"):
			create_loan(application).insert()

		with self.assertRaisesRegex(frappe.ValidationError, "cannot be in the future"):
			acknowledge(kfs.name, add_days(nowdate(), 1), "E-Sign")
		with self.assertRaisesRegex(frappe.ValidationError, "Choose how"):
			acknowledge(kfs.name, nowdate(), "Telepathy")
		with self.assertRaisesRegex(frappe.ValidationError, "as a file"):
			acknowledge(kfs.name, nowdate(), "E-Sign", "/files/never-uploaded.pdf")
		proof = frappe.get_doc(
			{"doctype": "File", "file_name": "kfs-signed.txt", "content": b"Signed by the borrower", "is_private": 1}
		).insert()
		acknowledge(kfs.name, nowdate(), "E-Sign", proof.file_url)
		self.assertEqual(frappe.db.get_value("Key Fact Statement", kfs.name, "status"), "Acknowledged")

		# One statement in force per application
		second = frappe.get_doc("Key Fact Statement", make_key_fact_statement(application))
		with self.assertRaisesRegex(frappe.ValidationError, "already issued"):
			second.submit()

		loan = create_loan(application)
		loan.loan_amount = 25000
		with self.assertRaisesRegex(frappe.ValidationError, "Loan Amount 20000.0 → 25000"):
			loan.insert()

		loan = create_loan(application)
		loan.insert()
		self.assertEqual(loan.loan_application, application)

	def test_statement_lapses_after_its_validity(self):
		frappe.db.set_value("Company", "_Test Company", "default_holiday_list", None)
		frappe.clear_cache(doctype="Company")
		# Three working days from a Friday: Saturday, Monday and Tuesday
		self.assertEqual(add_working_days("2026-12-04", 3, "_Test Company"), getdate("2026-12-08"))

		kfs = frappe.new_doc("Key Fact Statement")
		kfs.loan_application = self.make_application()
		kfs.posting_date = add_days(nowdate(), -10)
		kfs.insert()
		kfs.submit()
		with self.assertRaisesRegex(frappe.ValidationError, "was valid until"):
			acknowledge(kfs.name, nowdate(), "Signed in Person")

	def test_a_rounded_up_emi_that_ends_early_still_matches_the_loan(self):
		# ₹1,000 over 360 months: ₹12.64 rounded up to ₹13 repays the loan well before month 360
		self.product.emi_rounding_method = "Round Up"
		self.product.save()
		application = self.make_application(loan_amount=1000, periods=360)
		kfs = frappe.get_doc("Key Fact Statement", make_key_fact_statement(application))
		self.assertLess(kfs.number_of_instalments, 360)
		kfs.submit()
		acknowledge(kfs.name, nowdate(), "OTP")

		loan = create_loan(application)
		loan.insert()
		self.assertEqual(loan.repayment_periods, 360)

	def test_a_product_without_the_requirement_needs_no_statement(self):
		frappe.db.set_value("Loan Product", self.product.name, "requires_kfs", 0)
		frappe.clear_cache(doctype="Loan Product")
		loan = create_loan(self.make_application())
		loan.insert()
		self.assertTrue(loan.name)
