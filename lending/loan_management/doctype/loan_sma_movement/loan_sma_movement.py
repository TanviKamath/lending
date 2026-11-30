# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder import DocType
from frappe.utils import cint, getdate

# RBI fixes these bands for term loans (Resolution of Stressed Assets Directions 2025, para 18),
# so they are not configurable: days past due up to each limit fall in that category
SMA_BANDS = ((30, "SMA-0"), (60, "SMA-1"))


class LoanSMAMovement(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		applicant: DF.DynamicLink | None
		applicant_type: DF.Literal["Employee", "Member", "Customer"]
		category: DF.Literal["SMA-0", "SMA-1", "SMA-2", "NPA"]
		company: DF.Link | None
		from_date: DF.Date | None
		loan: DF.Link | None
		to_date: DF.Date | None
	# end: auto-generated types

	pass


def on_doctype_update():
	frappe.db.add_index("Loan SMA Movement", ["loan", "from_date"])


def close_sma_of_ended_loans(posting_date):
	# The day-end run skips closed loans, so a loan closed while overdue would stay open here
	movement = DocType("Loan SMA Movement")
	loan = DocType("Loan")
	ended = (
		frappe.qb.from_(movement)
		.inner_join(loan)
		.on(loan.name == movement.loan)
		.select(movement.name, movement.loan)
		.where(movement.to_date.isnull())
		.where((loan.status == "Closed") | (loan.docstatus == 2))
	).run(as_dict=True)

	for row in ended:
		frappe.db.set_value("Loan SMA Movement", row.name, "to_date", posting_date)
		frappe.db.set_value("Loan", row.loan, {"sma_category": None, "sma_since": None}, update_modified=False)


def get_sma_category(days_past_due, is_npa):
	if cint(is_npa):
		return "NPA"
	if cint(days_past_due) <= 0:
		return None
	for limit, category in SMA_BANDS:
		if cint(days_past_due) <= limit:
			return category
	# Past 60 days and not NPA; above 90 only where a product's NPA threshold is set higher
	return "SMA-2"


def update_sma_category(loan, posting_date):
	# Runs in the day-end classification after DPD and NPA are set, so the SMA date is the day-end date.
	# Locked, so a repayment's run and the daily batch for the same loan cannot both open an interval
	details = frappe.db.get_value(
		"Loan",
		loan,
		["days_past_due", "is_npa", "applicant_type", "applicant", "company", "sma_category", "sma_since"],
		as_dict=True,
		for_update=True,
	)
	category = get_sma_category(details.days_past_due, details.is_npa)
	since = record_movement(loan, category, getdate(posting_date), details)

	is_sma = category and category != "NPA"
	values = {"sma_category": category if is_sma else None, "sma_since": since if is_sma else None}
	# The run touches every loan every day; most days nothing changes
	if (details.sma_category or None, getdate(details.sma_since) if details.sma_since else None) != (
		values["sma_category"],
		values["sma_since"],
	):
		frappe.db.set_value("Loan", loan, values, update_modified=False)


def record_movement(loan, category, posting_date, details):
	# Keeps one open interval per loan; returns the date the loan entered its current category
	movement = DocType("Loan SMA Movement")
	latest = (
		frappe.qb.from_(movement)
		.select(movement.name, movement.category, movement.from_date, movement.to_date)
		.where(movement.loan == loan)
		.orderby(movement.from_date, order=frappe.qb.desc)
		.limit(1)
	).run(as_dict=True)
	latest = latest[0] if latest else None

	# A run for a day already recorded, or an earlier one (a backdated repost), replaces the
	# history from that day on, so each day ends with exactly one category
	if latest and (
		getdate(latest.from_date) >= posting_date or (latest.to_date and getdate(latest.to_date) >= posting_date)
	):
		frappe.qb.from_(movement).delete().where(movement.loan == loan).where(
			movement.from_date >= posting_date
		).run()
		frappe.qb.update(movement).set(movement.to_date, None).where(movement.loan == loan).where(
			movement.to_date >= posting_date
		).run()
		open_row = frappe.db.get_value(
			"Loan SMA Movement",
			{"loan": loan, "to_date": ("is", "not set")},
			["name", "category", "from_date"],
			as_dict=True,
		)
	else:
		# Intervals never overlap, so only the latest one can still be open
		open_row = latest if latest and not latest.to_date else None
	if open_row and open_row.category == category:
		return getdate(open_row.from_date)
	if open_row:
		frappe.db.set_value("Loan SMA Movement", open_row.name, "to_date", posting_date)
	if not category:
		return None

	frappe.get_doc(
		{
			"doctype": "Loan SMA Movement",
			"loan": loan,
			"category": category,
			"from_date": posting_date,
			"applicant_type": details.applicant_type,
			"applicant": details.applicant,
			"company": details.company,
		}
	).insert(ignore_permissions=True)
	return posting_date
