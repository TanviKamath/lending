from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from lending.install import LOAN_CUSTOM_FIELDS

CRILC_FIELDS = ("crilc_section", "report_crilc", "crilc_exposure_threshold")


def execute():
	create_custom_fields(
		{"Company": [field for field in LOAN_CUSTOM_FIELDS["Company"] if field["fieldname"] in CRILC_FIELDS]},
		update=True,
	)
