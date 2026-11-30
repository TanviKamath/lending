// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.query_reports["CRILC Large Borrowers"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "as_on_date",
			label: __("As on Date"),
			fieldtype: "Date",
			reqd: 1,
			// The last day of last month; month_end() takes no date, so it cannot be shifted back
			default: frappe.datetime.add_days(frappe.datetime.month_start(), -1),
		},
	],
};
