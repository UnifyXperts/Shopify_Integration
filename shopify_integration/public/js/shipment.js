frappe.ui.form.on("Shipment", {
	refresh(frm) {
		if (
			frm.doc.docstatus === 1 &&
			frm.doc.awb_number &&
			frm.doc.shopify_fulfillment_status !== "Sent"
		) {
			frm.add_custom_button(
				__("Send Tracking to Shopify"),
				() => frm.events.send_tracking_to_shopify(frm),
				__("Tools")
			);
		}
	},

	send_tracking_to_shopify(frm) {
		frappe.call({
			method: "shopify_integration.shopify_selling.fulfillment.shipments.send_shipment_tracking",
			args: { shipment: frm.doc.name },
			freeze: true,
			freeze_message: __("Sending tracking to Shopify..."),
			callback(r) {
				const messages = {
					Sent: __("Shopify has the tracking."),
					Skipped: __("No Shopify order on this Shipment sends tracking."),
					Failed: __("Shopify did not take the tracking. See the comment below."),
				};
				frappe.show_alert({
					message: messages[r.message],
					indicator: { Sent: "green", Skipped: "orange", Failed: "red" }[r.message],
				});
				frm.reload_doc();
			},
		});
	},
});
