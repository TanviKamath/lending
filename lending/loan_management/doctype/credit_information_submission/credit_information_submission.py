# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import DocType
from frappe.query_builder import functions as fn
from frappe.utils import (
	add_days,
	add_months,
	cint,
	date_diff,
	flt,
	get_first_day,
	get_last_day,
	getdate,
	now_datetime,
	nowdate,
)

from lending.loan_management.doctype.credit_information_submission import ucrf_consumer
from lending.loan_management.report.loan_outstanding_report.loan_outstanding_report import (
	get_data as get_outstanding_rows,
)
from lending.loan_management.report.sma_and_npa_accounts.sma_and_npa_accounts import (
	get_days_past_due,
)

# RBI Credit Information Reporting Directions 2025, as amended 4 Dec 2025: full data on the last
# day of a month, the changes on these days
INCREMENTAL_DAYS = (9, 16, 23)
REPORTED_STATUSES = ("Disbursed", "Partially Disbursed", "Active", "Written Off", "Settled", "Closed")
PAYMENT_TYPES = (
	"Normal Repayment",
	"Write Off Recovery",
	"Advance Payment",
	"Pre Payment",
	"Loan Closure",
	"Partial Settlement",
	"Full Settlement",
	"Write Off Settlement",
	"Charge Payment",
)
SETTLEMENT_TYPES = ("Partial Settlement", "Full Settlement", "Write Off Settlement")
# Uniform Credit Reporting Format (consumer v3.73) codes
FREQUENCY_CODES = {
	"Weekly": "01",
	"Bi-Weekly": "02",
	"Monthly": "03",
	"Quarterly": "04",
	"One Time": "05",
	"Daily": "06",
}
STANDARD, SUBSTANDARD, DOUBTFUL, LOSS, SPECIAL_MENTION = "01", "02", "03", "04", "05"
RESTRUCTURED, WRITTEN_OFF, SETTLED = "00", "02", "03"
# What an incremental cycle compares with the account's last reported row
CHANGE_FIELDS = (
	"current_balance",
	"amount_overdue",
	"days_past_due",
	"asset_classification",
	"credit_facility_status",
	"date_closed",
	"date_of_last_payment",
)


class CreditInformationSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lending.loan_management.doctype.credit_information_account.credit_information_account import (
			CreditInformationAccount,
		)

		accounts: DF.Table[CreditInformationAccount]
		amended_from: DF.Link | None
		closed_accounts: DF.Int
		company: DF.Link | None
		credit_bureau: DF.Data | None
		credit_bureau_membership: DF.Link
		due_by: DF.Date | None
		file: DF.Attach | None
		file_generated_on: DF.Datetime | None
		overdue_accounts: DF.Int
		reference_date: DF.Date
		rows_in_file: DF.Int
		rows_with_problems: DF.Int
		status: DF.Literal["Draft", "Submitted", "Cancelled"]
		submission_type: DF.Literal["Full", "Incremental"]
		total_accounts: DF.Int
	# end: auto-generated types

	def validate(self):
		self.submission_type = get_submission_type(self.reference_date)
		if not self.submission_type:
			frappe.throw(_("Reference Date must be the 9th, 16th, 23rd or the last day of a month"))
		if getdate(self.reference_date) > getdate(nowdate()):
			frappe.throw(_("Reference Date cannot be in the future"))
		if not frappe.db.get_value("Credit Bureau Membership", self.credit_bureau_membership, "enabled"):
			frappe.throw(
				_("Credit Bureau Membership {0} is disabled").format(frappe.bold(self.credit_bureau_membership))
			)

		existing = frappe.db.get_value(
			"Credit Information Submission",
			{
				"credit_bureau_membership": self.credit_bureau_membership,
				"reference_date": self.reference_date,
				"docstatus": ("<", 2),
				"name": ("!=", self.name),
			},
			"name",
		)
		if existing:
			frappe.throw(
				_("Credit Information Submission {0} already covers this bureau and date").format(
					frappe.bold(existing)
				)
			)

		self.due_by = get_due_by(self.reference_date, self.submission_type)
		# After submit only the bureau's rejections are recorded; the snapshot stays as uploaded
		if self.docstatus == 0:
			self.status = "Draft"
			self.check_rows()
			self.total_accounts = len(self.accounts)
			self.overdue_accounts = len([row for row in self.accounts if cint(row.days_past_due) > 0])
			self.closed_accounts = len([row for row in self.accounts if row.date_closed])

	def check_rows(self):
		for row in self.accounts:
			problems, warnings = ucrf_consumer.check_row(row, self.reference_date)
			row.problems = "\n".join(problems) or None
			row.warnings = "\n".join(warnings) or None
		self.rows_with_problems = len([row for row in self.accounts if row.problems])

	@frappe.whitelist()
	def make_file(self):
		self.check_permission("write")
		if self.docstatus == 2:
			frappe.throw(_("A cancelled submission has no file"))
		membership = frappe.get_doc("Credit Bureau Membership", self.credit_bureau_membership)
		password = membership.get_password("reporting_password", raise_exception=False)
		if not membership.reporting_user_id or not password:
			frappe.throw(
				_("Set the Reporting User ID and Password on Credit Bureau Membership {0}").format(
					frappe.bold(membership.name)
				)
			)

		# A row the bureau would reject is left out rather than sent to fail
		rows = [row for row in self.accounts if not row.problems]
		content = ucrf_consumer.write_file(
			frappe._dict(
				user_id=membership.reporting_user_id,
				password=password,
				member_code=membership.member_id,
				short_name=membership.member_short_name,
			),
			self.reference_date,
			rows,
		)
		# Each file holds the reporting password, so a regenerated file replaces the last one
		if self.file:
			previous_url = self.file
			self.db_set("file", None)
			for previous in frappe.get_all(
				"File",
				filters={
					"file_url": previous_url,
					"attached_to_doctype": self.doctype,
					"attached_to_name": self.name,
				},
				pluck="name",
			):
				frappe.delete_doc("File", previous, ignore_permissions=True)

		created = now_datetime()
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{membership.member_id}-{created.strftime('%d%m%Y')}-{created.strftime('%H%M%S')}.txt",
				"content": content.encode("ascii", "replace"),
				"is_private": 1,
				"attached_to_doctype": self.doctype,
				"attached_to_name": self.name,
			}
		).insert(ignore_permissions=True)
		self.db_set({"file": file.file_url, "file_generated_on": created, "rows_in_file": len(rows)})
		return file.file_url

	def on_submit(self):
		self.db_set("status", "Submitted")
		# RBI (para 34): the borrower is told when their overdue is reported
		frappe.enqueue(
			send_overdue_alerts,
			submission=self.name,
			queue="long",
			enqueue_after_commit=True,
			now=frappe.flags.in_test,
		)

	def on_cancel(self):
		self.db_set("status", "Cancelled")

	@frappe.whitelist()
	def get_accounts(self):
		self.check_permission("write")
		if self.docstatus != 0:
			frappe.throw(_("Only a draft submission can be filled again"))
		# Every loan of the company is read, so a large book is rebuilt in the background
		frappe.enqueue_doc(self.doctype, self.name, "rebuild_accounts", queue="long", timeout=3600)

	def rebuild_accounts(self):
		self.set_accounts()
		self.save()

	def set_accounts(self):
		self.submission_type = get_submission_type(self.reference_date)
		company = frappe.db.get_value("Credit Bureau Membership", self.credit_bureau_membership, "company")
		since = get_previous_reference_date(self.credit_bureau_membership, self.reference_date)
		rows = get_account_rows(company, getdate(self.reference_date), since)
		if self.submission_type == "Incremental":
			rows = keep_changed(rows, self.credit_bureau_membership, self.reference_date)
		self.set("accounts", rows)


def get_submission_type(reference_date):
	if not reference_date:
		return None
	reference_date = getdate(reference_date)
	if reference_date == getdate(get_last_day(reference_date)):
		return "Full"
	if reference_date.day in INCREMENTAL_DAYS:
		return "Incremental"
	return None


def get_due_by(reference_date, submission_type):
	if submission_type == "Full":
		return add_days(get_first_day(add_months(reference_date, 1)), 4)
	return add_days(reference_date, 4)


def get_previous_reference_date(membership, reference_date):
	# Accounts closed since the last submitted cycle are reported once more, as closed
	previous = frappe.db.get_value(
		"Credit Information Submission",
		{"credit_bureau_membership": membership, "docstatus": 1, "reference_date": ("<", reference_date)},
		"reference_date",
		order_by="reference_date desc",
	)
	return getdate(previous) if previous else getdate(add_months(reference_date, -1))


def get_account_rows(company, reference_date, since):
	loans = get_reportable_loans(company, reference_date, since)
	if not loans:
		return []
	names = [loan.name for loan in loans]

	days_past_due = get_days_past_due(names, reference_date)
	amounts = get_amounts(company, names, reference_date)
	payments = get_last_payments(names, reference_date)
	categories = get_categories(names, reference_date)
	written_off = get_totals("Loan Write Off", "loan", "write_off_amount", "value_date", names, reference_date)
	settled = get_settlement_amounts(names, reference_date)
	restructured = get_restructured(names, reference_date)
	collateral = get_collateral(names)
	products = get_product_codes({loan.loan_product for loan in loans})
	borrowers = get_borrowers(loans)

	rows = []
	for loan in loans:
		dpd = cint(days_past_due.get(loan.name))
		amount = amounts.get(loan.name, {})
		payment = payments.get(loan.name, {})
		category, category_since = categories.get(loan.name, (None, None))
		product = products.get(loan.loan_product, {})
		borrower = borrowers.get(loan.name, {})
		date_closed = loan.closed_on if loan.closed_on and loan.closed_on <= reference_date else None

		if date_closed:
			reason = "Closed"
		elif dpd:
			reason = "Overdue"
		elif loan.opened_on > since:
			reason = "New"
		else:
			reason = "Active"

		rows.append(
			{
				"loan": loan.name,
				"reason": reason,
				**borrower,
				"account_type": product.get("account_type"),
				"ownership_indicator": "1",
				"date_opened": loan.opened_on,
				"date_of_last_payment": payment.get("date"),
				"last_payment_amount": payment.get("amount"),
				"date_closed": date_closed,
				"sanctioned_amount": loan.loan_amount,
				# UCRF: the balance of a loan is reported without interest; overdue interest is in Amount Overdue
				"current_balance": flt(amount.get("pending_principal_amount")),
				"amount_overdue": flt(amount.get("principal_overdue")) + flt(amount.get("interest_overdue")),
				"days_past_due": dpd,
				"asset_classification": get_asset_classification(
					loan, category, category_since, dpd, reference_date
				),
				"credit_facility_status": get_credit_facility_status(loan, restructured),
				"written_off_amount": written_off.get(loan.name, 0),
				"settlement_amount": settled.get(loan.name, 0),
				"rate_of_interest": loan.rate_of_interest,
				"repayment_tenure": loan.repayment_periods,
				"emi_amount": loan.monthly_repayment_amount,
				"payment_frequency": FREQUENCY_CODES.get(loan.repayment_frequency or "Monthly"),
				"collateral_value": collateral.get(loan.name, 0) if loan.is_secured_loan else 0,
				"collateral_type": product.get("collateral_type") if loan.is_secured_loan else "00",
			}
		)
	return rows


def get_reportable_loans(company, reference_date, since):
	# Every customer loan disbursed by the reference date and still open on it, and those closed
	# since the last cycle, which are reported once more as closed
	loan = DocType("Loan")
	disbursement = DocType("Loan Disbursement")
	opened = dict(
		(
			frappe.qb.from_(disbursement)
			.inner_join(loan)
			.on(loan.name == disbursement.against_loan)
			.select(disbursement.against_loan, fn.Min(disbursement.disbursement_date))
			.where(loan.company == company)
			.where(disbursement.docstatus == 1)
			.where(disbursement.disbursement_date <= reference_date)
			.groupby(disbursement.against_loan)
		).run()
	)
	if not opened:
		return []

	loans = frappe.get_all(
		"Loan",
		filters={
			"name": ("in", list(opened)),
			"docstatus": 1,
			"applicant_type": "Customer",
			"status": ("in", REPORTED_STATUSES),
		},
		fields=[
			"name",
			"applicant",
			"loan_application",
			"loan_product",
			"loan_amount",
			"status",
			"rate_of_interest",
			"repayment_periods",
			"monthly_repayment_amount",
			"repayment_frequency",
			"is_secured_loan",
			"is_npa",
			"closure_date",
			"settlement_date",
		],
		order_by="name",
	)
	reportable = []
	for row in loans:
		row.opened_on = getdate(opened[row.name])
		closed_on = row.closure_date if row.status == "Closed" else row.settlement_date if row.status == "Settled" else None
		row.closed_on = getdate(closed_on) if closed_on else None
		if row.closed_on and row.closed_on <= since:
			continue
		reportable.append(row)
	return reportable


def get_amounts(company, loans, reference_date):
	amounts = {}
	for row in get_outstanding_rows({"company": company, "as_on_date": reference_date, "loans": loans}):
		total = amounts.setdefault(row["loan"], {})
		for fieldname in ("pending_principal_amount", "principal_overdue", "interest_overdue"):
			total[fieldname] = flt(total.get(fieldname)) + flt(row.get(fieldname))
	return amounts


def get_last_payments(loans, reference_date):
	repayment = DocType("Loan Repayment")
	last_dates = dict(
		(
			frappe.qb.from_(repayment)
			.select(repayment.against_loan, fn.Max(repayment.value_date))
			.where(repayment.against_loan.isin(loans))
			.where(repayment.docstatus == 1)
			.where(repayment.repayment_type.isin(PAYMENT_TYPES))
			.where(repayment.value_date <= reference_date)
			.groupby(repayment.against_loan)
		).run()
	)
	if not last_dates:
		return {}

	payments = {}
	for row in (
		frappe.qb.from_(repayment)
		.select(repayment.against_loan, repayment.value_date, fn.Sum(repayment.amount_paid).as_("amount"))
		.where(repayment.against_loan.isin(list(last_dates)))
		.where(repayment.docstatus == 1)
		.where(repayment.repayment_type.isin(PAYMENT_TYPES))
		.where(repayment.value_date.isin(list(set(last_dates.values()))))
		.groupby(repayment.against_loan, repayment.value_date)
	).run(as_dict=True):
		if getdate(row.value_date) == getdate(last_dates[row.against_loan]):
			payments[row.against_loan] = {"date": getdate(row.value_date), "amount": flt(row.amount)}
	return payments


def get_categories(loans, reference_date):
	# The SMA or NPA stay the day-end run recorded for the reference date (Loan SMA Movement)
	movement = DocType("Loan SMA Movement")
	return {
		row.loan: (row.category, getdate(row.from_date))
		for row in (
			frappe.qb.from_(movement)
			.select(movement.loan, movement.category, movement.from_date)
			.where(movement.loan.isin(loans))
			.where(movement.from_date <= reference_date)
			.where(movement.to_date.isnull() | (movement.to_date > reference_date))
		).run(as_dict=True)
	}


def get_totals(doctype, loan_field, amount_field, date_field, loans, reference_date):
	table = DocType(doctype)
	return dict(
		(
			frappe.qb.from_(table)
			.select(table[loan_field], fn.Sum(table[amount_field]))
			.where(table[loan_field].isin(loans))
			.where(table.docstatus == 1)
			.where(table[date_field] <= reference_date)
			.groupby(table[loan_field])
		).run()
	)


def get_settlement_amounts(loans, reference_date):
	repayment = DocType("Loan Repayment")
	return dict(
		(
			frappe.qb.from_(repayment)
			.select(repayment.against_loan, fn.Sum(repayment.amount_paid))
			.where(repayment.against_loan.isin(loans))
			.where(repayment.docstatus == 1)
			.where(repayment.repayment_type.isin(SETTLEMENT_TYPES))
			.where(repayment.value_date <= reference_date)
			.groupby(repayment.against_loan)
		).run()
	)


def get_restructured(loans, reference_date):
	return set(
		frappe.get_all(
			"Loan Restructure",
			filters={
				"loan": ("in", loans),
				"docstatus": 1,
				"status": "Approved",
				"restructure_type": "Normal Restructure",
				"restructure_date": ("<=", reference_date),
			},
			pluck="loan",
		)
	)


def get_collateral(loans):
	assignment = DocType("Loan Security Assignment")
	return dict(
		(
			frappe.qb.from_(assignment)
			.select(assignment.loan, fn.Sum(assignment.total_security_value))
			.where(assignment.loan.isin(loans))
			.where(assignment.docstatus == 1)
			.where(assignment.status == "Pledged")
			.groupby(assignment.loan)
		).run()
	)


def get_product_codes(products):
	codes = {}
	for row in frappe.get_all(
		"Loan Product",
		filters={"name": ("in", list(products))},
		fields=["name", "bureau_account_type", "bureau_collateral_type"],
	):
		codes[row.name] = {
			"account_type": (row.bureau_account_type or "")[:2] or None,
			"collateral_type": (row.bureau_collateral_type or "")[:2] or "06",
		}
	return codes


def get_borrowers(loans):
	# Name, contact and address from the Customer; date of birth, gender and PAN from the lead the
	# application came from, which is where origination records them
	customers = {
		row.name: row
		for row in frappe.get_all(
			"Customer",
			filters={"name": ("in", list({loan.applicant for loan in loans}))},
			fields=[
				"name",
				"customer_name",
				"customer_type",
				"gender",
				"tax_id",
				"mobile_no",
				"email_id",
				"customer_primary_address",
			],
		)
	}
	addresses = {
		row.name: row
		for row in frappe.get_all(
			"Address",
			filters={
				"name": ("in", [row.customer_primary_address for row in customers.values() if row.customer_primary_address])
			},
			fields=["name", "address_line1", "address_line2", "city", "state", "pincode"],
		)
	}
	application_leads = dict(
		frappe.get_all(
			"Loan Application",
			filters={"name": ("in", [loan.loan_application for loan in loans if loan.loan_application])},
			fields=["name", "loan_lead"],
			as_list=True,
		)
	)
	leads = {
		row.name: row
		for row in frappe.get_all(
			"Loan Lead",
			filters={"name": ("in", [lead for lead in application_leads.values() if lead])},
			fields=["name", "date_of_birth", "gender", "pan"],
		)
	}

	borrowers = {}
	for loan in loans:
		customer = customers.get(loan.applicant) or frappe._dict()
		address = addresses.get(customer.customer_primary_address) or frappe._dict()
		lead = leads.get(application_leads.get(loan.loan_application)) or frappe._dict()
		# ERPNext's default customer type is Company, and lending's own customers keep it, so a
		# recorded date of birth also marks a person
		is_person = customer.customer_type == "Individual" or bool(lead.date_of_birth)
		borrowers[loan.name] = {
			"record_format": "Consumer" if is_person else "Commercial",
			"borrower_name": customer.customer_name,
			"date_of_birth": lead.date_of_birth,
			"gender": lead.gender or customer.gender,
			"pan": lead.pan or customer.tax_id,
			"mobile_no": customer.mobile_no,
			"email_id": customer.email_id,
			"address_line": ", ".join(filter(None, [address.address_line1, address.address_line2])),
			"city": address.city,
			"state": address.state,
			"pincode": address.pincode,
		}
	return borrowers


def get_asset_classification(loan, category, since, days_past_due, reference_date):
	# IRACP: an NPA is substandard for its first 12 months, doubtful after; written off is a loss
	if loan.status == "Written Off":
		return LOSS
	if category == "NPA" or (not category and cint(loan.is_npa)):
		if since and date_diff(reference_date, since) > 365:
			return DOUBTFUL
		return SUBSTANDARD
	if category or days_past_due:
		return SPECIAL_MENTION
	return STANDARD


def get_credit_facility_status(loan, restructured):
	if loan.status == "Written Off":
		return WRITTEN_OFF
	if loan.status == "Settled":
		return SETTLED
	if loan.name in restructured:
		return RESTRUCTURED
	return None


def keep_changed(rows, membership, reference_date):
	# An incremental cycle sends new, closed and overdue accounts, and those whose reported values
	# changed since the bureau last had them
	if not rows:
		return rows
	account = DocType("Credit Information Account")
	submission = DocType("Credit Information Submission")
	previous = {}
	for row in (
		frappe.qb.from_(account)
		.inner_join(submission)
		.on(submission.name == account.parent)
		.select(
			account.loan,
			submission.reference_date,
			account.problems,
			account.bureau_rejection,
			*[account[field] for field in CHANGE_FIELDS],
		)
		.where(account.parenttype == "Credit Information Submission")
		.where(account.loan.isin([row["loan"] for row in rows]))
		.where(submission.credit_bureau_membership == membership)
		.where(submission.docstatus == 1)
		.where(submission.reference_date < reference_date)
		.orderby(submission.reference_date)
	).run(as_dict=True):
		previous[row.loan] = row

	kept = []
	for row in rows:
		last = previous.get(row["loan"])
		if not last:
			row["reason"] = "Closed" if row["date_closed"] else "New"
		elif row["date_closed"] or row["days_past_due"]:
			pass
		elif last.problems or last.bureau_rejection:
			# Left out of the last file, or rejected by the bureau: it has not been reported yet
			row["reason"] = "Resent"
		elif any(normalise(row.get(field)) != normalise(last.get(field)) for field in CHANGE_FIELDS):
			row["reason"] = "Changed"
		else:
			continue
		kept.append(row)
	return kept


def normalise(value):
	if value is None or value == "":
		return ""
	if hasattr(value, "year"):
		return str(getdate(value))
	if isinstance(value, int | float):
		return flt(value, 2)
	return str(value)


def send_overdue_alerts(submission):
	from frappe.core.doctype.sms_settings.sms_settings import send_sms

	doc = frappe.get_doc("Credit Information Submission", submission)
	sms_enabled = bool(frappe.db.get_single_value("SMS Settings", "sms_gateway_url"))
	for row in doc.accounts:
		if row.alert_sent or (not cint(row.days_past_due) and not flt(row.amount_overdue)):
			continue
		message = _(
			"Your loan {0} was reported to {1} as on {2} with {3} days past due and {4} overdue. Pay the overdue amount to keep your credit record clear."
		).format(
			row.loan,
			doc.credit_bureau,
			frappe.format_value(doc.reference_date, {"fieldtype": "Date"}),
			cint(row.days_past_due),
			frappe.format_value(row.amount_overdue, {"fieldtype": "Currency"}),
		)
		# A failed channel is logged and the row stays unsent, so the gap shows on the submission
		sent = False
		if row.email_id:
			try:
				frappe.sendmail(
					recipients=[row.email_id],
					subject=_("Your loan {0} was reported to {1}").format(row.loan, doc.credit_bureau),
					message=message,
					reference_doctype=doc.doctype,
					reference_name=doc.name,
				)
				sent = True
			except Exception:
				frappe.log_error(title=_("Credit report alert email failed for {0}").format(row.loan))
		if sms_enabled and row.mobile_no:
			try:
				send_sms([row.mobile_no], message, success_msg=False)
				sent = True
			except Exception:
				frappe.log_error(title=_("Credit report alert SMS failed for {0}").format(row.loan))
		if sent:
			frappe.db.set_value("Credit Information Account", row.name, "alert_sent", 1)


def create_due_submissions():
	# Two days after each reference date, so that day's classification run has finished; a missed
	# day is picked up on the next run
	today = getdate(nowdate())
	for offset in range(2, 6):
		reference_date = add_days(today, -offset)
		if not get_submission_type(reference_date):
			continue
		for membership in frappe.get_all("Credit Bureau Membership", filters={"enabled": 1}, pluck="name"):
			if frappe.db.exists(
				"Credit Information Submission",
				{"credit_bureau_membership": membership, "reference_date": reference_date, "docstatus": ("<", 2)},
			):
				continue
			try:
				frappe.db.savepoint("credit_information_submission")
				submission = frappe.new_doc("Credit Information Submission")
				submission.credit_bureau_membership = membership
				submission.reference_date = reference_date
				submission.set_accounts()
				submission.insert(ignore_permissions=True)
			except Exception:
				frappe.db.rollback(save_point="credit_information_submission")
				frappe.log_error(
					title=_("Credit Information Submission for {0} on {1} failed").format(membership, reference_date)
				)
