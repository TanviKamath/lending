# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from lending.loan_management.doctype.credit_information_submission.credit_information_submission import (
	get_amounts,
	get_borrowers,
	get_categories,
	get_reportable_loans,
)
from lending.loan_management.report.sma_and_npa_accounts.sma_and_npa_accounts import (
	get_days_past_due,
)

# RBI Resolution of Stressed Assets Directions 2025, para 20: borrowers with an aggregate exposure
# of 5 crore or more
DEFAULT_THRESHOLD = 50000000


def execute(filters=None):
	filters = frappe._dict(filters or {})
	threshold = get_crilc_threshold(filters.company)
	if not threshold:
		return get_columns(), [], crilc_off_message(filters.company)
	return get_columns(), get_data(filters.company, getdate(filters.as_on_date or nowdate()), threshold)


def get_crilc_threshold(company):
	# None when the company does not report to CRILC, which is the default
	report_crilc, threshold = frappe.db.get_value(
		"Company", company, ["report_crilc", "crilc_exposure_threshold"]
	) or (0, 0)
	if not cint(report_crilc):
		return None
	return flt(threshold) or DEFAULT_THRESHOLD


def crilc_off_message(company):
	return _("CRILC reporting is off for {0}. Tick Report to CRILC on the company to use this report.").format(
		company
	)


def get_large_borrower_loans(company, as_on_date, threshold):
	# The loans of every borrower whose exposure, summed over their loans open on the date, meets
	# the threshold. A loan's exposure is the higher of its sanctioned amount and its outstanding.
	loans = get_reportable_loans(company, as_on_date, since=as_on_date)
	if not loans:
		return []

	amounts = get_amounts(company, [loan.name for loan in loans], as_on_date)
	borrower_exposure = {}
	for loan in loans:
		amount = amounts.get(loan.name, {})
		loan.outstanding = flt(amount.get("pending_principal_amount")) + flt(amount.get("interest_overdue"))
		loan.amount_overdue = flt(amount.get("principal_overdue")) + flt(amount.get("interest_overdue"))
		loan.exposure = max(flt(loan.loan_amount), loan.outstanding)
		borrower_exposure[loan.applicant] = borrower_exposure.get(loan.applicant, 0) + loan.exposure

	large = []
	for loan in loans:
		loan.borrower_exposure = borrower_exposure[loan.applicant]
		if loan.borrower_exposure >= threshold:
			large.append(loan)
	return large


def get_data(company, as_on_date, threshold):
	loans = get_large_borrower_loans(company, as_on_date, threshold)
	if not loans:
		return []

	names = [loan.name for loan in loans]
	days_past_due = get_days_past_due(names, as_on_date)
	categories = get_categories(names, as_on_date)
	borrowers = get_borrowers(loans)

	data = []
	for loan in loans:
		category, since = categories.get(loan.name, (None, None))
		borrower = borrowers.get(loan.name, {})
		data.append(
			{
				"borrower": loan.applicant,
				"borrower_name": borrower.get("borrower_name"),
				"pan": borrower.get("pan"),
				"borrower_exposure": loan.borrower_exposure,
				"loan": loan.name,
				"loan_product": loan.loan_product,
				"sanctioned_amount": loan.loan_amount,
				"outstanding": loan.outstanding,
				"exposure": loan.exposure,
				"amount_overdue": loan.amount_overdue,
				"days_past_due": days_past_due.get(loan.name, 0),
				"status": category or _("Standard"),
				"status_since": since,
			}
		)
	return sorted(data, key=lambda row: (-row["borrower_exposure"], row["borrower"], row["loan"]))


def get_columns():
	return [
		{"label": _("Borrower"), "fieldname": "borrower", "fieldtype": "Link", "options": "Customer", "width": 150},
		{"label": _("Borrower Name"), "fieldname": "borrower_name", "fieldtype": "Data", "width": 160},
		{"label": _("PAN"), "fieldname": "pan", "fieldtype": "Data", "width": 110},
		{
			"label": _("Borrower Exposure"),
			"fieldname": "borrower_exposure",
			"fieldtype": "Currency",
			"width": 140,
		},
		{"label": _("Loan"), "fieldname": "loan", "fieldtype": "Link", "options": "Loan", "width": 160},
		{
			"label": _("Loan Product"),
			"fieldname": "loan_product",
			"fieldtype": "Link",
			"options": "Loan Product",
			"width": 130,
		},
		{"label": _("Sanctioned"), "fieldname": "sanctioned_amount", "fieldtype": "Currency", "width": 120},
		{"label": _("Outstanding"), "fieldname": "outstanding", "fieldtype": "Currency", "width": 120},
		{"label": _("Exposure"), "fieldname": "exposure", "fieldtype": "Currency", "width": 120},
		{"label": _("Amount Overdue"), "fieldname": "amount_overdue", "fieldtype": "Currency", "width": 120},
		{"label": _("Days Past Due"), "fieldname": "days_past_due", "fieldtype": "Int", "width": 100},
		{"label": _("SMA or NPA"), "fieldname": "status", "fieldtype": "Data", "width": 100},
		{"label": _("Since"), "fieldname": "status_since", "fieldtype": "Date", "width": 100},
	]
