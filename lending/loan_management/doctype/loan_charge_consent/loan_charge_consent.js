// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Loan Charge Consent", {
	setup(frm) {
		frm.set_query("loan", () => ({
			filters: { docstatus: ["<", 2], status: ["not in", ["Closed", "Settled"]] },
		}));
		frm.set_query("charge", () => ({ filters: { is_stock_item: 0, disabled: 0 } }));
	},
});
