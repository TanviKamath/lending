# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_days, getdate, nowdate

from lending.loan_management.doctype.credit_information_submission.credit_information_submission import (
	get_borrowers,
)
from lending.loan_management.report.crilc_large_borrowers.crilc_large_borrowers import (
	crilc_off_message,
	get_crilc_threshold,
	get_large_borrower_loans,
)
from lending.loan_management.report.sma_and_npa_accounts.sma_and_npa_accounts import (
	get_days_past_due,
)


def execute(filters=None):
	# RBI Resolution of Stressed Assets Directions 2025, para 21: every Friday, the large borrowers'
	# accounts that went into default (SMA-0 or worse) or came out of it during the week
	filters = frappe._dict(filters or {})
	threshold = get_crilc_threshold(filters.company)
	if not threshold:
		return get_columns(), [], crilc_off_message(filters.company)
	week_ending = getdate(filters.week_ending or nowdate())
	return get_columns(), get_data(filters.company, week_ending, threshold)


def get_data(company, week_ending, threshold):
	loans = {loan.name: loan for loan in get_large_borrower_loans(company, week_ending, threshold)}
	if not loans:
		return []

	week_starting = add_days(week_ending, -6)
	movement = DocType("Loan SMA Movement")
	movements = (
		frappe.qb.from_(movement)
		.select(movement.loan, movement.category, movement.from_date, movement.to_date)
		.where(movement.loan.isin(list(loans)))
		.where(
			movement.from_date[week_starting:week_ending] | movement.to_date[week_starting:week_ending]
		)
	).run(as_dict=True)
	if not movements:
		return []

	days_past_due = get_days_past_due(list(loans), week_ending)
	borrowers = get_borrowers(list(loans.values()))
	data = []
	for row in movements:
		loan = loans[row.loan]
		borrower = borrowers.get(loan.name, {})
		events = []
		if week_starting <= getdate(row.from_date) <= week_ending:
			events.append((_("Into {0}").format(row.category), row.from_date))
		if row.to_date and week_starting <= getdate(row.to_date) <= week_ending:
			events.append((_("Out of {0}").format(row.category), row.to_date))
		for event, date in events:
			data.append(
				{
					"borrower": loan.applicant,
					"borrower_name": borrower.get("borrower_name"),
					"pan": borrower.get("pan"),
					"borrower_exposure": loan.borrower_exposure,
					"loan": loan.name,
					"event": event,
					"event_date": date,
					"days_past_due": days_past_due.get(loan.name, 0),
					"amount_overdue": loan.amount_overdue,
				}
			)
	return sorted(data, key=lambda row: (row["borrower"], row["loan"], row["event_date"]))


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
		{"label": _("Event"), "fieldname": "event", "fieldtype": "Data", "width": 120},
		{"label": _("Date"), "fieldname": "event_date", "fieldtype": "Date", "width": 100},
		{
			"label": _("Days Past Due at Week End"),
			"fieldname": "days_past_due",
			"fieldtype": "Int",
			"width": 120,
		},
		{"label": _("Amount Overdue"), "fieldname": "amount_overdue", "fieldtype": "Currency", "width": 120},
	]
