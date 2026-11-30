# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class CreditInformationAccount(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		account_type: DF.Data | None
		address_line: DF.SmallText | None
		alert_sent: DF.Check
		amount_overdue: DF.Currency
		asset_classification: DF.Data | None
		borrower_name: DF.Data | None
		bureau_rejection: DF.SmallText | None
		city: DF.Data | None
		ckyc_number: DF.Data | None
		collateral_type: DF.Data | None
		collateral_value: DF.Currency
		credit_facility_status: DF.Data | None
		current_balance: DF.Currency
		date_closed: DF.Date | None
		date_of_birth: DF.Date | None
		date_of_last_payment: DF.Date | None
		date_opened: DF.Date | None
		days_past_due: DF.Int
		email_id: DF.Data | None
		emi_amount: DF.Currency
		gender: DF.Data | None
		last_payment_amount: DF.Currency
		loan: DF.Link | None
		mobile_no: DF.Data | None
		ownership_indicator: DF.Data | None
		pan: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		payment_frequency: DF.Data | None
		pincode: DF.Data | None
		problems: DF.SmallText | None
		rate_of_interest: DF.Percent
		reason: DF.Literal["Active", "New", "Overdue", "Changed", "Closed", "Resent"]
		record_format: DF.Literal["Consumer", "Commercial"]
		repayment_tenure: DF.Int
		sanctioned_amount: DF.Currency
		settlement_amount: DF.Currency
		state: DF.Data | None
		warnings: DF.SmallText | None
		written_off_amount: DF.Currency
	# end: auto-generated types

	pass
