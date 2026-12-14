frappe.ui.form.on("Shopify Payout", {
	async refresh(frm) {
		if (frm.doc.shopify_url) {
			frm.add_web_link(frm.doc.shopify_url, __("Open in Shopify"));
		}
		if (frm.doc.status === "Deposited" && (await needs_journal_entry(frm))) {
			frm.add_custom_button(__("Make Journal Entry"), () => make_journal_entry(frm));
		}
	},
});

async function needs_journal_entry(frm) {
	if (!frm.doc.journal_entry) return true;
	const { message } = await frappe.db.get_value("Journal Entry", frm.doc.journal_entry, "docstatus");
	return message?.docstatus === 2; // cancelled
}

function make_journal_entry(frm) {
	frappe.call({
		method: "shopify_integration.shopify_selling.payout_journal.make_journal_entry_now",
		args: { payout: frm.doc.name },
		freeze: true,
		freeze_message: __("Making the Journal Entry..."),
		callback({ message }) {
			frm.reload_doc();
			frappe.show_alert({ message: __("Made Journal Entry {0}", [message]), indicator: "green" });
		},
	});
}
