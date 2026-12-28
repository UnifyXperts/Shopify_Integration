// The account fields of the payout Journal Entry, in the Payouts tab
const PAYOUT_ACCOUNTS = [
	"payout_bank_account",
	"payout_clearing_account",
	"payout_fee_account",
	"payout_refund_account",
	"payout_adjustment_account",
	"payout_tax_account",
	"payout_other_account",
];

frappe.ui.form.on("Shopify Integration Settings", {
	setup(frm) {
		const by_company = () => ({ filters: { company: frm.doc.company, is_group: 0 } });
		frm.set_query("default_tax_account", by_company);
		frm.set_query("shipping_account", by_company);
		frm.set_query("backlog_warehouse", by_company);
		frm.set_query("default_payment_account", by_company);
		frm.set_query("shopify_expense_parent_account", () => ({
			filters: { company: frm.doc.company, is_group: 1 },
		}));
		frm.set_query("account", "gateway_accounts", by_company);
		frm.set_query("warehouse", "warehouse_locations", by_company);
		frm.set_query("payout_cost_center", by_company);
		PAYOUT_ACCOUNTS.forEach((field) => frm.set_query(field, by_company));
	},

	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Run Setup"), () => frappe.set_route("shopify-setup", frm.doc.name));
			frm.add_custom_button(__("Shipping Methods"), () =>
				frappe.set_route("List", "Shopify Shipping Method")
			);
			if (frm.doc.sync_payouts) {
				frm.add_custom_button(__("Payouts"), () =>
					frappe.set_route("List", "Shopify Payout", { shop: frm.doc.name })
				);
			}
		}
	},

	generate_access_token(frm) {
		const is_permanent = frm.doc.access_token && !frm.doc.access_token_expires_on;
		frm.events.call_when_saved(frm, {
			confirm:
				is_permanent &&
				__("Replace the saved Access Token? It has no expiry time, and Shopify may not show it again."),
			method: "shopify_integration.shopify_selling.setup.generate_token",
			freeze_message: __("Getting an access token from Shopify..."),
			message: __("The access token is saved."),
			reload: true,
		});
	},

	test_connection(frm) {
		if (frm.is_dirty()) {
			frappe.msgprint(__("Save the changes first."));
			return;
		}
		const features = ["sync_stock", "move_fulfillment_orders", "sync_payouts", "send_shipment_tracking"];
		const values = Object.fromEntries(features.map((field) => [field, frm.doc[field]]));
		frappe
			.call({
				method: "shopify_integration.shopify_selling.setup.test_connection",
				args: { values, name: frm.doc.name },
				freeze: true,
				freeze_message: __("Asking Shopify..."),
			})
			.then(({ message: r }) => {
				const missing = r.missing_scopes.length;
				const scopes = missing
					? __("The access token misses these scopes: {0}. Add them in the Shopify app and approve them in the store. Then test again.", [r.missing_scopes.join(", ")])
					: __("The access token has the scopes that the selected features need.");
				frappe.msgprint({
					title: __("Connected to Shopify"),
					indicator: missing ? "orange" : "green",
					message: `<p>${__("Connected to {0} ({1}).", [frappe.utils.escape_html(r.shop), r.currency])}</p><p>${scopes}</p>`,
				});
				frm.reload_doc(); // the test can renew the token
			});
	},

	sync_orders(frm) {
		frm.events.call_when_saved(frm, {
			confirm: __("Import all Shopify orders since {0} as Sales Orders?", [
				frappe.datetime.str_to_user(frm.doc.order_syncing_start_date) || __("the start date"),
			]),
			method: "shopify_integration.shopify_selling.sync.sync_orders_from_start_date",
			freeze_message: __("Queuing the order sync..."),
			message: __("The sync is queued. See the Sales Order list and the Error Log."),
		});
	},

	sync_stock_now(frm) {
		frm.events.call_when_saved(frm, {
			confirm: __("Set the stock quantities in Shopify to the stock of ERPNext now?"),
			method: "shopify_integration.shopify_selling.stock.sync_stock_now",
			freeze_message: __("Queuing the stock sync..."),
			message: __("The stock sync is queued. Reload to see the Stock Sync Result. See the Error Log."),
		});
	},

	sync_payouts_now(frm) {
		frm.events.call_when_saved(frm, {
			method: "shopify_integration.shopify_selling.payouts.sync_payouts_now",
			freeze_message: __("Queuing the payout sync..."),
			message: __("The payout sync is queued. See the Shopify Payout list and the Error Log."),
		});
	},

	get_shopify_locations(frm) {
		if (frm.is_new()) {
			frappe.msgprint(__("Save the settings first."));
			return;
		}
		frappe
			.call({
				method: "shopify_integration.shopify_selling.setup.get_locations",
				args: { values: { api_version: frm.doc.api_version }, name: frm.doc.name },
				freeze: true,
				freeze_message: __("Getting the locations from Shopify..."),
			})
			.then(({ message: locations }) => frm.events.add_locations(frm, locations));
	},

	add_locations(frm, locations) {
		const number = (location_id) => String(location_id || "").trim().split("/").pop();
		const names = Object.fromEntries(locations.map((l) => [l.location_id, l.name]));

		(frm.doc.warehouse_locations || []).forEach((row) => {
			const name = names[number(row.location_id)];
			if (name && name !== row.location_name) {
				frappe.model.set_value(row.doctype, row.name, "location_name", name);
			}
		});

		const known = new Set((frm.doc.warehouse_locations || []).map((row) => number(row.location_id)));
		const added = locations.filter((l) => !known.has(l.location_id));
		added.forEach((l) => {
			frm.add_child("warehouse_locations", { location_id: l.location_id, location_name: l.name });
		});
		frm.refresh_field("warehouse_locations");

		frappe.msgprint({
			title: __("Shopify Locations"),
			indicator: added.length ? "blue" : "green",
			message: added.length
				? __("Added {0} locations. Choose a warehouse for each new row, remove the rows you do not use, then save.", [added.length])
				: __("The table has every active Shopify location. The location names are up to date."),
		});
	},

	register_webhook(frm) {
		frm.events.call_when_saved(frm, {
			method: "shopify_integration.shopify_selling.webhooks.register_webhook",
			freeze_message: __("Adding the webhook to Shopify..."),
			message: __("Shopify has the webhook."),
		});
	},

	call_when_saved(frm, { method, freeze_message, message, confirm, reload }) {
		if (frm.is_dirty()) {
			frappe.msgprint(__("Save the changes first."));
			return;
		}
		if (confirm) {
			frappe.confirm(confirm, () => frm.events.call_method(frm, { method, freeze_message, message, reload }));
			return;
		}
		frm.events.call_method(frm, { method, freeze_message, message, reload });
	},

	call_method(frm, { method, freeze_message, message, reload }) {
		frappe.call({
			method,
			args: { settings_name: frm.doc.name },
			freeze: true,
			freeze_message,
			callback() {
				frappe.show_alert({ message, indicator: "green" });
				if (reload) frm.reload_doc();
			},
		});
	},
});
