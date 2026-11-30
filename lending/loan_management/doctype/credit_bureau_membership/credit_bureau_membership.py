# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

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
	# end: auto-generated types

	pass
