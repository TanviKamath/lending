# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, cint, flt, getdate, nowdate

from erpnext.setup.doctype.holiday_list.holiday_list import is_holiday

from lending.loan_management.doctype.lending_settings.lending_settings import get_kfs_validity_days
from lending.loan_management.doctype.loan_application.loan_application import get_instalment_count
from lending.loan_management.doctype.loan_repayment_schedule.utils import get_frequency

APR_METHOD = "IRR on net disbursed amount, equal periods, periodic rate × periods per year"
PART_2_FIELDS = {
	"engages_recovery_agents": "kfs_engages_recovery_agents",
	"recovery_policy_url": "kfs_recovery_policy_url",
	"may_transfer_loan": "kfs_may_transfer_loans",
	"grievance_officer_name": "grievance_officer_name",
	"grievance_officer_email": "grievance_officer_email",
	"grievance_officer_phone": "grievance_officer_phone",
	"grievance_escalation": "grievance_escalation",
}


class KeyFactStatement(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lending.loan_management.doctype.key_fact_statement_charge.key_fact_statement_charge import (
			KeyFactStatementCharge,
		)
		from lending.loan_management.doctype.key_fact_statement_instalment.key_fact_statement_instalment import (
			KeyFactStatementInstalment,
		)

		acknowledged_on: DF.Date | None
		acknowledgement_mode: DF.Literal["", "Signed in Person", "E-Sign", "OTP", "Portal"]
		acknowledgement_proof: DF.Attach | None
		amended_from: DF.Link | None
		applicant: DF.DynamicLink | None
		applicant_name: DF.Data | None
		applicant_type: DF.Literal["Employee", "Member", "Customer"]
		apr: DF.Percent
		apr_method: DF.Data | None
		charges: DF.Table[KeyFactStatementCharge]
		company: DF.Link | None
		engages_recovery_agents: DF.Check
		grievance_escalation: DF.SmallText | None
		grievance_officer_email: DF.Data | None
		grievance_officer_name: DF.Data | None
		grievance_officer_phone: DF.Data | None
		instalment_amount: DF.Currency
		interest_rate_type: DF.Literal["Fixed", "Floating"]
		language: DF.Link | None
		loan_amount: DF.Currency
		loan_application: DF.Link
		loan_product: DF.Link | None
		may_transfer_loan: DF.Check
		net_disbursed_amount: DF.Currency
		number_of_instalments: DF.Int
		penalty_interest_rate: DF.Percent
		posting_date: DF.Date
		rate_of_interest: DF.Percent
		recovery_policy_url: DF.Data | None
		repayment_frequency: DF.Data | None
		repayment_method: DF.Data | None
		schedule: DF.Table[KeyFactStatementInstalment]
		status: DF.Literal["Draft", "Issued", "Acknowledged", "Cancelled"]
		total_amount_payable: DF.Currency
		total_interest: DF.Currency
		total_recurring_charges: DF.Currency
		total_upfront_charges: DF.Currency
		valid_until: DF.Date | None
	# end: auto-generated types

	def validate(self):
		application = frappe.get_doc("Loan Application", self.loan_application)
		if application.docstatus != 1 or application.status != "Approved":
			frappe.throw(
				_("Loan Application {0} must be approved before its Key Fact Statement is issued").format(
					frappe.bold(self.loan_application)
				)
			)
		if not application.is_term_loan:
			frappe.throw(_("A Key Fact Statement is for term loans"))
		# A later issue date would stretch the window the borrower has to accept
		if getdate(self.posting_date) > getdate(nowdate()):
			frappe.throw(_("Issue Date cannot be in the future"))

		self.status = "Draft"
		self.set_terms(application)
		self.set_charges()
		self.set_schedule()
		self.set_amounts()
		self.set_part_2()
		self.valid_until = add_working_days(self.posting_date, get_kfs_validity_days(), self.company)

	def before_submit(self):
		# RBI requires Part 2 to name the grievance officer and how to reach them
		if not self.grievance_officer_name or not (self.grievance_officer_email or self.grievance_officer_phone):
			frappe.throw(
				_(
					"Set the grievance officer's name and email or phone in Lending Settings before issuing a Key Fact Statement"
				),
				title=_("Grievance Officer Missing"),
			)

		# Locked, so two statements issued at the same moment cannot both pass the check below
		frappe.db.get_value("Loan Application", self.loan_application, "name", for_update=True)
		issued = frappe.db.get_value(
			"Key Fact Statement",
			{"loan_application": self.loan_application, "docstatus": 1, "name": ("!=", self.name)},
			"name",
		)
		if issued:
			frappe.throw(
				_("Key Fact Statement {0} is already issued for this application. Cancel it to issue a new one.").format(
					frappe.bold(issued)
				)
			)
		self.status = "Issued"

	def on_cancel(self):
		self.db_set("status", "Cancelled")

	def set_terms(self, application):
		self.loan_amount = application.loan_amount
		self.rate_of_interest = application.rate_of_interest
		self.repayment_method = application.repayment_method
		self.repayment_frequency = application.repayment_frequency or "Monthly"
		self.instalment_amount = application.repayment_amount
		self.penalty_interest_rate = frappe.db.get_value(
			"Loan Product", application.loan_product, "penalty_interest_rate"
		)

	def set_charges(self):
		self.set("charges", [])
		for charge in frappe.get_all(
			"Loan Charges",
			filters={"parent": self.loan_product, "parenttype": "Loan Product"},
			fields=[
				"charge_type",
				"charge_based_on",
				"percentage",
				"amount",
				"charge_event",
				"payable_to",
				"is_statutory",
				"ceiling_amount",
				"kfs_description",
			],
			order_by="idx",
		):
			event = charge.charge_event or "Upfront"
			# A contingent percentage applies to an amount not known yet (the outstanding at foreclosure),
			# so only its rate is stated; a fixed contingent charge states its amount, outside the APR
			if charge.charge_based_on == "Percentage":
				amount = 0 if event == "Contingent" else flt(self.loan_amount) * flt(charge.percentage) / 100
			else:
				amount = flt(charge.amount)
			self.append(
				"charges",
				{
					"charge": charge.charge_type,
					"description": charge.kfs_description,
					"charge_event": event,
					"payable_to": charge.payable_to or "Lender",
					"is_statutory": charge.is_statutory,
					"charge_based_on": charge.charge_based_on,
					"percentage": charge.percentage,
					"amount": flt(amount, self.precision("loan_amount")),
					"ceiling_amount": charge.ceiling_amount,
					"in_apr": event != "Contingent" and not cint(charge.is_statutory),
				},
			)

	def set_schedule(self):
		self.set("schedule", [])
		periods = (
			get_instalment_count(
				frappe.db.get_value("Loan Application", self.loan_application, "repayment_periods"),
				self.repayment_frequency,
			)
			if self.repayment_method == "Repay Over Number of Periods"
			else None
		)
		for row in build_schedule(
			self.loan_amount, self.rate_of_interest, self.instalment_amount, self.repayment_frequency, periods
		):
			self.append("schedule", row)
		self.number_of_instalments = len(self.schedule)

	def set_amounts(self):
		upfront = [row for row in self.charges if row.charge_event == "Upfront"]
		recurring = [row for row in self.charges if row.charge_event == "Recurring"]
		instalments = len(self.schedule)

		self.total_upfront_charges = sum(flt(row.amount) for row in upfront)
		self.total_recurring_charges = sum(flt(row.amount) for row in recurring) * instalments
		self.net_disbursed_amount = flt(self.loan_amount) - self.total_upfront_charges
		self.total_interest = sum(flt(row.interest) for row in self.schedule)
		self.total_amount_payable = (
			sum(flt(row.instalment_amount) for row in self.schedule) + self.total_recurring_charges
		)

		# Statutory levies and contingent charges stay out of the APR; the borrower still pays a
		# statutory levy at disbursal, so it is added back to what they are taken to receive
		apr_upfront = sum(flt(row.amount) for row in upfront if row.in_apr)
		apr_recurring = sum(flt(row.amount) for row in recurring if row.in_apr)
		self.apr = get_apr(
			flt(self.loan_amount) - apr_upfront,
			[flt(row.instalment_amount) + apr_recurring for row in self.schedule],
			get_frequency(self.repayment_frequency),
		)
		self.apr_method = APR_METHOD

	def set_part_2(self):
		settings = frappe.get_cached_doc("Lending Settings")
		for fieldname, setting in PART_2_FIELDS.items():
			self.set(fieldname, settings.get(setting))


def build_schedule(loan_amount, rate_of_interest, instalment_amount, frequency, periods=None):
	# Reducing balance with equal periods, as the application prices the loan; the last instalment
	# takes whatever principal is left
	precision = cint(frappe.db.get_default("currency_precision")) or 2
	periodic_rate = flt(rate_of_interest) / (get_frequency(frequency or "Monthly") * 100)
	balance = flt(loan_amount, precision)
	rows = []
	while balance > 0:
		interest = flt(balance * periodic_rate, precision)
		instalment = flt(instalment_amount)
		is_last = (periods and len(rows) + 1 >= periods) or balance + interest <= instalment
		if is_last:
			instalment = flt(balance + interest, precision)
		elif instalment <= interest:
			frappe.throw(_("The instalment does not cover the interest of each period"))
		principal = flt(instalment - interest, precision)
		rows.append(
			{
				"instalment": len(rows) + 1,
				"opening_principal": balance,
				"principal": principal,
				"interest": interest,
				"instalment_amount": instalment,
				"closing_principal": flt(balance - principal, precision),
			}
		)
		balance = flt(balance - principal, precision)
	return rows


def get_apr(net_amount, payments, periods_per_year):
	# RBI (Responsible Business Conduct Directions 2025, para 29): IRR on the net disbursed amount on a
	# reducing balance, as an annual rate. The periodic IRR is found by bisection.
	net_amount = flt(net_amount)
	if net_amount <= 0 or not payments or sum(payments) <= net_amount:
		return 0.0

	def present_value(rate):
		return sum(payment / (1 + rate) ** period for period, payment in enumerate(payments, start=1))

	low, high = 0.0, 1.0
	for _iteration in range(200):
		rate = (low + high) / 2
		if present_value(rate) > net_amount:
			low = rate
		else:
			high = rate
	return flt(rate * periods_per_year * 100, 2)


def add_working_days(start_date, days, company):
	# Sundays, and the company's holidays when it has a holiday list, are not working days
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list")
	current = getdate(start_date)
	added = 0
	while added < days:
		current = add_days(current, 1)
		if current.weekday() == 6 or (holiday_list and is_holiday(holiday_list, current)):
			continue
		added += 1
	return current


@frappe.whitelist()
def make_key_fact_statement(loan_application: str):
	frappe.has_permission("Key Fact Statement", "create", throw=True)
	frappe.has_permission("Loan Application", "read", loan_application, throw=True)
	# One statement per application: open the draft or issued one rather than add another
	existing = frappe.db.get_value(
		"Key Fact Statement",
		{"loan_application": loan_application, "docstatus": ("<", 2)},
		"name",
		order_by="creation desc",
	)
	if existing:
		return existing

	kfs = frappe.new_doc("Key Fact Statement")
	kfs.loan_application = loan_application
	kfs.posting_date = nowdate()
	kfs.insert()
	return kfs.name


@frappe.whitelist()
def acknowledge(
	key_fact_statement: str,
	acknowledged_on: str,
	acknowledgement_mode: str,
	acknowledgement_proof: str | None = None,
):
	kfs = frappe.get_doc("Key Fact Statement", key_fact_statement, for_update=True)
	kfs.check_permission("submit")
	if kfs.status != "Issued":
		frappe.throw(
			_("Key Fact Statement {0} is {1}. Only an issued statement can be acknowledged.").format(
				frappe.bold(kfs.name), kfs.status
			)
		)

	acknowledged_on = getdate(acknowledged_on)
	if acknowledged_on > getdate(nowdate()):
		frappe.throw(_("Acknowledged On cannot be in the future"))
	if acknowledged_on < getdate(kfs.posting_date):
		frappe.throw(_("Acknowledged On cannot be before the Issue Date"))
	if acknowledged_on > getdate(kfs.valid_until):
		frappe.throw(
			_("Key Fact Statement {0} was valid until {1}. Cancel it and issue a new one.").format(
				frappe.bold(kfs.name), frappe.format_value(kfs.valid_until, {"fieldtype": "Date"})
			),
			title=_("Key Fact Statement Expired"),
		)
	if acknowledgement_mode not in kfs.meta.get_options("acknowledgement_mode").split("\n")[1:]:
		frappe.throw(_("Choose how the borrower acknowledged the statement"))
	if acknowledgement_proof and not frappe.db.exists("File", {"file_url": acknowledgement_proof}):
		frappe.throw(_("Attach the proof of acknowledgement as a file"))

	kfs.db_set(
		{
			"status": "Acknowledged",
			"acknowledged_on": acknowledged_on,
			"acknowledgement_mode": acknowledgement_mode,
			"acknowledgement_proof": acknowledgement_proof,
		}
	)


def validate_loan_kfs(loan):
	# RBI: no loan is executed on terms other than those in the Key Fact Statement the borrower accepted
	if not frappe.get_cached_value("Loan Product", loan.loan_product, "requires_kfs"):
		return

	if not loan.loan_application:
		frappe.throw(
			_(
				"Loan Product {0} requires a Key Fact Statement. Create the loan from its Loan Application once the borrower has acknowledged the statement."
			).format(frappe.bold(loan.loan_product)),
			title=_("Key Fact Statement Required"),
		)

	kfs = frappe.db.get_value(
		"Key Fact Statement",
		{"loan_application": loan.loan_application, "docstatus": 1},
		[
			"name",
			"status",
			"loan_amount",
			"rate_of_interest",
			"repayment_method",
			"repayment_frequency",
			"penalty_interest_rate",
		],
		as_dict=True,
	)
	if not kfs or kfs.status != "Acknowledged":
		frappe.throw(
			_("The borrower has not acknowledged a Key Fact Statement for Loan Application {0}").format(
				frappe.bold(loan.loan_application)
			),
			title=_("Key Fact Statement Required"),
		)

	differences = []
	if flt(loan.loan_amount) != flt(kfs.loan_amount):
		differences.append(_("Loan Amount {0} → {1}").format(kfs.loan_amount, loan.loan_amount))
	if flt(loan.rate_of_interest) != flt(kfs.rate_of_interest):
		differences.append(_("Rate of Interest {0} → {1}").format(kfs.rate_of_interest, loan.rate_of_interest))
	if loan.repayment_method != kfs.repayment_method:
		differences.append(_("Repayment Method {0} → {1}").format(kfs.repayment_method, loan.repayment_method))
	if (loan.repayment_frequency or "Monthly") != kfs.repayment_frequency:
		differences.append(
			_("Repayment Frequency {0} → {1}").format(kfs.repayment_frequency, loan.repayment_frequency)
		)
	if kfs.repayment_method == "Repay Over Number of Periods":
		# The contracted count, as the loan is created with it; a rounded-up EMI can end the schedule sooner
		periods = get_instalment_count(
			frappe.db.get_value("Loan Application", loan.loan_application, "repayment_periods"),
			kfs.repayment_frequency,
		)
		if cint(loan.repayment_periods) != periods:
			differences.append(_("Repayment Periods {0} → {1}").format(periods, loan.repayment_periods))
	if flt(loan.penalty_charges_rate) > flt(kfs.penalty_interest_rate):
		differences.append(
			_("Penal Interest Rate {0} → {1}").format(kfs.penalty_interest_rate, loan.penalty_charges_rate)
		)
	if differences:
		frappe.throw(
			_("The loan differs from Key Fact Statement {0}: {1}. Issue a new statement for these terms.").format(
				frappe.bold(kfs.name), "; ".join(differences)
			),
			title=_("Terms Differ from the Key Fact Statement"),
		)

	# A new loan cannot carry a consent yet, so its charges must all be in the statement
	for row in loan.get("loan_charges"):
		validate_charge_in_kfs(kfs.name, row.charge, row.amount)


def get_loan_kfs(loan):
	# The statement a loan was created on; None for a loan that needs none, or was migrated in, or
	# was created before its product started to require one
	details = frappe.db.get_value("Loan", loan, ["loan_product", "loan_application", "is_imported"], as_dict=True)
	if (
		not details
		or cint(details.is_imported)
		or not details.loan_application
		or not frappe.get_cached_value("Loan Product", details.loan_product, "requires_kfs")
	):
		return None
	return frappe.db.get_value(
		"Key Fact Statement",
		{"loan_application": details.loan_application, "docstatus": 1, "status": "Acknowledged"},
		"name",
	)


def validate_charge_in_kfs(kfs, charge, amount, loan=None, on_date=None, prepayment=False):
	# RBI (Responsible Business Conduct Directions 2025, para 29): a charge not in the statement needs
	# the borrower's explicit consent, and a prepayment charge not in it cannot be levied at all
	stated = frappe.db.get_value(
		"Key Fact Statement Charge",
		{"parent": kfs, "parenttype": "Key Fact Statement", "charge": charge},
		["charge_event", "charge_based_on", "amount", "ceiling_amount"],
		as_dict=True,
	)
	if stated:
		# A contingent percentage, such as foreclosure on the outstanding, has no fixed limit to check
		if (
			stated.charge_event == "Contingent"
			and stated.charge_based_on == "Percentage"
			and not flt(stated.ceiling_amount)
		):
			return
		limit = max(flt(stated.amount), flt(stated.ceiling_amount))
		if flt(amount, 2) <= flt(limit, 2):
			return
		problem = _("{0} of {1} is more than the {2} stated in Key Fact Statement {3}.").format(
			frappe.bold(charge), format_money(amount), format_money(limit), frappe.bold(kfs)
		)
	else:
		problem = _("{0} is not in Key Fact Statement {1}.").format(frappe.bold(charge), frappe.bold(kfs))

	if prepayment:
		frappe.throw(
			problem + " " + _("A prepayment charge the statement does not state cannot be charged."),
			title=_("Charge Not in the Key Fact Statement"),
		)
	if loan and has_charge_consent(loan, charge, amount, on_date):
		return
	frappe.throw(
		problem + " " + _("Record the borrower's consent in a Loan Charge Consent before charging it."),
		title=_("Charge Not in the Key Fact Statement"),
	)


def has_charge_consent(loan, charge, amount, on_date=None):
	return bool(
		frappe.db.exists(
			"Loan Charge Consent",
			{
				"loan": loan,
				"charge": charge,
				"docstatus": 1,
				"maximum_amount": (">=", flt(amount, 2)),
				"consented_on": ("<=", getdate(on_date or nowdate())),
			},
		)
	)


def validate_disbursement_charges(disbursement):
	kfs = get_loan_kfs(disbursement.against_loan)
	if not kfs:
		return
	for row in disbursement.get("loan_disbursement_charges"):
		validate_charge_in_kfs(
			kfs, row.charge, row.amount, loan=disbursement.against_loan, on_date=disbursement.disbursement_date
		)


def validate_prepayment_charges(repayment):
	if not repayment.get("prepayment_charges"):
		return
	kfs = get_loan_kfs(repayment.against_loan)
	if not kfs:
		return
	for row in repayment.prepayment_charges:
		validate_charge_in_kfs(kfs, row.charge, row.amount, prepayment=True)


def validate_charge_demand(demand):
	if demand.demand_type != "Charges" or cint(demand.get("is_imported")):
		return
	kfs = get_loan_kfs(demand.loan)
	if not kfs:
		return

	# An invoiced charge's demand includes its tax; the statement states charges before tax
	amount = flt(demand.demand_amount)
	prepayment = False
	if demand.sales_invoice:
		prepayment = bool(frappe.db.get_value("Sales Invoice", demand.sales_invoice, "loan_repayment"))
		amount = sum(
			flt(row.base_net_amount)
			for row in frappe.get_all(
				"Sales Invoice Item",
				filters={"parent": demand.sales_invoice, "item_code": demand.demand_subtype},
				fields=["base_net_amount"],
			)
		)
	validate_charge_in_kfs(
		kfs, demand.demand_subtype, amount, loan=demand.loan, on_date=demand.demand_date, prepayment=prepayment
	)


def format_money(value):
	return frappe.format_value(value, {"fieldtype": "Currency"})
