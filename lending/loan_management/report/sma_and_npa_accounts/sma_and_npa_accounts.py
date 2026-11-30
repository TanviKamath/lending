# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder import functions as fn
from frappe.utils import date_diff, flt, getdate, nowdate

from lending.loan_management.report.loan_outstanding_report.loan_outstanding_report import (
	get_data as get_outstanding_rows,
)

CATEGORY_ORDER = {"NPA": 0, "SMA-2": 1, "SMA-1": 2, "SMA-0": 3}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_data(filters):
	as_on_date = getdate(filters.as_on_date or nowdate())
	accounts = get_accounts(filters, as_on_date)
	if not accounts:
		return []

	loans = [account.loan for account in accounts]
	days_past_due = get_days_past_due(loans, as_on_date)
	amounts = get_amounts(filters.company, loans, as_on_date)

	data = []
	for account in accounts:
		amount = amounts.get(account.loan, {})
		data.append(
			{
				**account,
				"days_in_category": date_diff(as_on_date, account.since),
				"days_past_due": days_past_due.get(account.loan, 0),
				"pending_principal_amount": amount.get("pending_principal_amount", 0),
				"principal_overdue": amount.get("principal_overdue", 0),
				"interest_overdue": amount.get("interest_overdue", 0),
			}
		)

	return sorted(data, key=lambda row: (CATEGORY_ORDER[row["category"]], -row["days_past_due"]))


def get_accounts(filters, as_on_date):
	# The category each loan was in at the end of the day, from the intervals the day-end run keeps
	movement = DocType("Loan SMA Movement")
	loan = DocType("Loan")
	query = (
		frappe.qb.from_(movement)
		.inner_join(loan)
		.on(loan.name == movement.loan)
		.select(
			movement.loan,
			movement.category,
			movement.from_date.as_("since"),
			loan.applicant_type,
			loan.applicant,
			loan.applicant_name,
			loan.loan_product,
		)
		.where(movement.company == filters.company)
		.where(movement.from_date <= as_on_date)
		.where(movement.to_date.isnull() | (movement.to_date > as_on_date))
	)
	if filters.category:
		query = query.where(movement.category == filters.category)
	if filters.loan_product:
		query = query.where(loan.loan_product == filters.loan_product)

	return query.run(as_dict=True)


def get_days_past_due(loans, as_on_date):
	# The loan's DPD on its last classified day up to the date, the highest across its disbursements
	log = DocType("Days Past Due Log")
	last_dates = dict(
		(
			frappe.qb.from_(log)
			.select(log.loan, fn.Max(log.posting_date))
			.where(log.loan.isin(loans))
			.where(log.posting_date <= as_on_date)
			.groupby(log.loan)
		).run()
	)
	if not last_dates:
		return {}

	rows = (
		frappe.qb.from_(log)
		.select(log.loan, log.posting_date, fn.Max(log.days_past_due).as_("days_past_due"))
		.where(log.loan.isin(list(last_dates)))
		.where(log.posting_date.isin(list(set(last_dates.values()))))
		.groupby(log.loan, log.posting_date)
	).run(as_dict=True)

	return {
		row.loan: row.days_past_due for row in rows if getdate(row.posting_date) == getdate(last_dates[row.loan])
	}


def get_amounts(company, loans, as_on_date):
	# Outstanding and overdue as on the date, summed over each loan's disbursements
	amounts = {}
	for row in get_outstanding_rows({"company": company, "as_on_date": as_on_date, "loans": loans}):
		total = amounts.setdefault(row["loan"], {})
		for fieldname in ("pending_principal_amount", "principal_overdue", "interest_overdue"):
			total[fieldname] = flt(total.get(fieldname)) + flt(row.get(fieldname))
	return amounts


def get_columns():
	return [
		{"label": _("Loan"), "fieldname": "loan", "fieldtype": "Link", "options": "Loan", "width": 160},
		{
			"label": _("Applicant Type"),
			"fieldname": "applicant_type",
			"fieldtype": "Link",
			"options": "DocType",
			"width": 110,
			"hidden": 1,
		},
		{
			"label": _("Applicant"),
			"fieldname": "applicant",
			"fieldtype": "Dynamic Link",
			"options": "applicant_type",
			"width": 160,
		},
		{"label": _("Applicant Name"), "fieldname": "applicant_name", "fieldtype": "Data", "width": 160},
		{
			"label": _("Loan Product"),
			"fieldname": "loan_product",
			"fieldtype": "Link",
			"options": "Loan Product",
			"width": 140,
		},
		{"label": _("Category"), "fieldname": "category", "fieldtype": "Data", "width": 90},
		{"label": _("Since"), "fieldname": "since", "fieldtype": "Date", "width": 100},
		{"label": _("Days in Category"), "fieldname": "days_in_category", "fieldtype": "Int", "width": 110},
		{"label": _("Days Past Due"), "fieldname": "days_past_due", "fieldtype": "Int", "width": 110},
		{
			"label": _("Principal Outstanding"),
			"fieldname": "pending_principal_amount",
			"fieldtype": "Currency",
			"width": 140,
		},
		{"label": _("Principal Overdue"), "fieldname": "principal_overdue", "fieldtype": "Currency", "width": 130},
		{"label": _("Interest Overdue"), "fieldname": "interest_overdue", "fieldtype": "Currency", "width": 130},
	]
