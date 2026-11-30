# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class KeyFactStatementCharge(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		ceiling_amount: DF.Currency
		charge: DF.Link | None
		charge_based_on: DF.Literal["Percentage", "Fixed Amount"]
		charge_event: DF.Literal["Upfront", "Recurring", "Contingent"]
		description: DF.Data | None
		in_apr: DF.Check
		is_statutory: DF.Check
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		payable_to: DF.Literal["Lender", "Third Party"]
		percentage: DF.Percent
	# end: auto-generated types

	pass
