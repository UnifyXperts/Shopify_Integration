frappe.ui.form.on("Shopify Shipping Method", {
	setup(frm) {
		frm.set_query("shipping_service", () => ({ filters: { enabled: 1 } }));
	},
});
