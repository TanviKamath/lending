// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Credit Information Submission", {
	setup(frm) {
		frm.set_query("credit_bureau_membership", () => ({ filters: { enabled: 1 } }));
		// The rows are a snapshot built by Get Accounts; a correction goes on the borrower or loan
		frm.set_df_property("accounts", "cannot_add_rows", true);
		frm.set_df_property("accounts", "cannot_delete_rows", true);
	},

	refresh(frm) {
		if (frm.doc.docstatus < 2 && !frm.is_new() && frm.doc.accounts?.length) {
			frm.add_custom_button(__("Generate File"), () =>
				frm.call({ doc: frm.doc, method: "make_file", freeze: true }).then(() => frm.reload_doc())
			);
		}
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Get Accounts"), () =>
				frm
					.call({ doc: frm.doc, method: "get_accounts" })
					.then(() =>
						frappe.show_alert(
							{ message: __("Collecting the accounts in the background. Reload in a while."), indicator: "blue" },
							7
						)
					)
			);
		}
	},
});
