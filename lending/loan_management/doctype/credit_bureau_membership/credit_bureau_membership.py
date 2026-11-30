# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document


class CreditBureauMembership(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link
		credit_bureau: DF.Literal["TransUnion CIBIL", "Experian", "Equifax", "CRIF High Mark"]
		enabled: DF.Check
		member_id: DF.Data
		member_short_name: DF.Data
		reporting_password: DF.Password | None
		reporting_user_id: DF.Data | None
	# end: auto-generated types

	def validate(self):
		# The bureaus' file format fixes these sizes (UCRF consumer v3.73: header and Tag 01, 02)
		if not re.match(r"^[A-Za-z0-9]{10}$", self.member_id or ""):
			frappe.throw(_("Member Code must be the 10 letters and digits the bureau assigned"))
		if not re.match(r"^[A-Za-z0-9 ]{1,16}$", self.member_short_name or ""):
			frappe.throw(_("Member Short Name must be up to 16 letters, digits and spaces"))
