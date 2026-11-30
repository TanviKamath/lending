# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, nowdate


class LoanChargeConsent(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		applicant: DF.DynamicLink | None
		applicant_name: DF.Data | None
		applicant_type: DF.Literal["Employee", "Member", "Customer"]
		charge: DF.Link
		consent_mode: DF.Literal["Signed in Person", "E-Sign", "OTP", "Portal"]
		consent_proof: DF.Attach
		consented_on: DF.Date
		loan: DF.Link
		maximum_amount: DF.Currency
		remarks: DF.SmallText | None
	# end: auto-generated types

	def validate(self):
		loan = frappe.db.get_value("Loan", self.loan, ["docstatus", "status"], as_dict=True) or {}
		if loan.get("docstatus") == 2 or loan.get("status") in ("Closed", "Settled"):
			frappe.throw(
				_("Loan {0} is cancelled, closed or settled. A charge consent is for a running loan.").format(
					frappe.bold(self.loan)
				)
			)
		if flt(self.maximum_amount) <= 0:
			frappe.throw(_("Enter the most the borrower agreed to pay"))
		if getdate(self.consented_on) > getdate(nowdate()):
			frappe.throw(_("Consented On cannot be in the future"))
		# The consent is the evidence; a link to a file that was never uploaded proves nothing
		if not frappe.db.exists("File", {"file_url": self.consent_proof}):
			frappe.throw(_("Attach the borrower's consent as a file"))
