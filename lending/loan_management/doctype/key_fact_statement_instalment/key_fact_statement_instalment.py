# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class KeyFactStatementInstalment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		closing_principal: DF.Currency
		instalment: DF.Int
		instalment_amount: DF.Currency
		interest: DF.Currency
		opening_principal: DF.Currency
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		principal: DF.Currency
	# end: auto-generated types

	pass
