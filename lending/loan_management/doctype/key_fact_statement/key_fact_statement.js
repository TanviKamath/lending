// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Key Fact Statement", {
	setup(frm) {
		frm.set_query("loan_application", () => ({
			filters: { docstatus: 1, status: "Approved", is_term_loan: 1 },
		}));
	},

	refresh(frm) {
		if (frm.doc.status === "Issued") {
			frm.add_custom_button(__("Record Acknowledgement"), () => record_acknowledgement(frm));
		}
	},
});

function record_acknowledgement(frm) {
	frappe.prompt(
		[
			{
				fieldname: "acknowledged_on",
				fieldtype: "Date",
				label: __("Acknowledged On"),
				default: frappe.datetime.get_today(),
				reqd: 1,
			},
			{
				fieldname: "acknowledgement_mode",
				fieldtype: "Select",
				label: __("Acknowledged By"),
				options: ["Signed in Person", "E-Sign", "OTP", "Portal"],
				reqd: 1,
			},
			{
				fieldname: "acknowledgement_proof",
				fieldtype: "Attach",
				label: __("Proof"),
			},
		],
		(values) =>
			frappe
				.call({
					method: "lending.loan_management.doctype.key_fact_statement.key_fact_statement.acknowledge",
					args: { key_fact_statement: frm.doc.name, ...values },
					freeze: true,
				})
				.then(() => frm.reload_doc()),
		__("Borrower's Acknowledgement"),
		__("Record")
	);
}
