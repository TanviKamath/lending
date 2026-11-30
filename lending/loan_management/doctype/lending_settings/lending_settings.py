# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

# RBI: a Key Fact Statement stays open at least 3 working days for loans of 7 days or more
MIN_KFS_VALIDITY_DAYS = 3


def get_kfs_validity_days():
	# A site that never saved the field reads 0, so the floor also applies when reading
	days = cint(frappe.db.get_single_value("Lending Settings", "kfs_validity_days"))
	return max(days, MIN_KFS_VALIDITY_DAYS)


class LendingSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		auto_create_customer: DF.Check
		grievance_escalation: DF.SmallText | None
		grievance_officer_email: DF.Data | None
		grievance_officer_name: DF.Data | None
		grievance_officer_phone: DF.Data | None
		kfs_engages_recovery_agents: DF.Check
		kfs_may_transfer_loans: DF.Check
		kfs_recovery_policy_url: DF.Data | None
		kfs_validity_days: DF.Int
		portal_logo: DF.AttachImage | None
	# end: auto-generated types

	def validate(self):
		# A site from before this field reads 0; that is unset, not a request for a shorter window
		if not cint(self.kfs_validity_days):
			self.kfs_validity_days = MIN_KFS_VALIDITY_DAYS
		elif cint(self.kfs_validity_days) < MIN_KFS_VALIDITY_DAYS:
			frappe.throw(
				_("KFS Validity cannot be fewer than {0} working days").format(MIN_KFS_VALIDITY_DAYS),
				title=_("KFS Validity Too Short"),
			)
