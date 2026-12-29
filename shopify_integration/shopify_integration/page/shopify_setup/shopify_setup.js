// The Shopify Setup page. It edits the same Shopify Integration Settings as the form: one document for each store.
// Labels, descriptions and dependencies come from the doctype, so they are kept in one place.
// The styles are in shopify_setup.css.

const SETTINGS = "Shopify Integration Settings";
const LOCATION_ROW = "Shopify Location Mapping";
const API = "shopify_integration.shopify_selling.setup";

const STEPS = [
	{
		key: "connect",
		title: __("Connect"),
		intro: __("The shop and its Shopify app. Enter the Client ID and the Client Secret, or a permanent Access Token."),
		fields: ["shop_name", "api_version", "access_token", "client_id", "client_secret"],
	},
	{
		key: "orders",
		title: __("Orders"),
		intro: __("Where the Sales Orders of this store go."),
		fields: [
			"company",
			"marketplace",
			"price_list",
			"backlog_warehouse",
			"default_tax_account",
			"shipping_account",
			"order_syncing_start_date",
			"error_alert_email",
		],
	},
	{
		key: "features",
		title: __("Features"),
		intro: __("Turn on only what this store needs. You can come back and turn on more later."),
		// Sales Tax shows only on a site with the TaxJar Integration app. Without it, the setting does nothing.
		sections: [
			[__("Sales Tax (TaxJar)"), ["tax_handling"], () => frappe.boot.versions?.taxjar_integration],
			[__("Payments and Invoices"), ["sync_payments", "pos_document", "invoice_delivery_notes", "default_payment_account", "default_cost_center", "invoice_old_orders", "old_orders_until"]],
			[__("Payouts"), ["sync_payouts"]],
			[__("Stock Sync"), ["sync_stock", "stock_sync_minutes", "stock_zero_empty"]],
			[__("Fulfillment"), ["move_fulfillment_orders", "send_shipment_tracking", "notify_customer"]],
			[__("Order Edit Webhook"), ["order_edit_webhook"]],
			[__("Missing Records"), ["auto_create_items", "auto_create_address", "auto_create_accounts", "default_item_group", "default_uom", "shopify_expense_parent_account"]],
			[__("Order Options"), ["map_extra_details", "support_prices_with_tax", "split_discounts_by_item", "skip_orders_on_hold", "skip_3pl_orders"]],
		],
	},
	{
		key: "locations",
		title: __("Locations"),
		intro: __("The warehouse of each Shopify location. Stock Sync and Move Fulfillment Orders use this table."),
		when: (values) => values.sync_stock || values.move_fulfillment_orders,
	},
	{
		key: "payouts",
		title: __("Payouts"),
		intro: __("The Shopify Payments payouts, and the Journal Entry of each Deposited payout."),
		when: (values) => values.sync_payouts,
	},
	{
		key: "review",
		title: __("Review"),
		intro: __("Check the store, then save. You can run this setup again from the list or from the settings form."),
	},
];

frappe.pages["shopify-setup"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Shopify Setup"), single_column: true });
	wrapper.shopify_setup = new ShopifySetup(page);
};

frappe.pages["shopify-setup"].on_page_show = function (wrapper) {
	const store = frappe.get_route()[1];
	const doctypes = [SETTINGS, LOCATION_ROW];
	Promise.all(doctypes.map((doctype) => new Promise((resolve) => frappe.model.with_doctype(doctype, resolve)))).then(() => {
		if (store) wrapper.shopify_setup.open_wizard(store === "new" ? null : store);
		else wrapper.shopify_setup.show_list();
	});
};

// Two even columns: the first half of the fields on the left, the rest on the right.
function in_columns(fields) {
	if (fields.length < 2) return fields;
	const half = Math.ceil(fields.length / 2);
	return [...fields.slice(0, half), { fieldtype: "Column Break" }, ...fields.slice(half)];
}

class ShopifySetup {
	constructor(page) {
		this.page = page;
		this.$body = $('<div class="ss-page"></div>').appendTo(page.main);
	}

	show_list() {
		this.reset_actions(__("Connect a Store"), () => this.open_wizard(null));
		this.page.set_title(__("Shopify Setup"));
		frappe.call(`${API}.get_stores`).then(({ message: stores }) => this.render_list(stores || []));
	}

	async open_wizard(name) {
		const values = name ? (await frappe.call(`${API}.get_store`, { name })).message : { enabled: 1, api_version: "2026-10" };
		this.wizard = new SetupWizard(this, name, values);
	}

	render_list(stores) {
		if (!stores.length) {
			this.$body.html(`<div class="ss-list ss-empty">${__("No Shopify store is linked yet. Click Connect a Store to start.")}</div>`);
			return;
		}

		const rows = stores.map((store) => {
			const features = [
				[store.sync_payments, __("Payments")],
				[store.sync_payouts, __("Payouts")],
				[store.sync_stock, __("Stock Sync")],
				[store.move_fulfillment_orders, __("Move Fulfillment")],
				[store.send_shipment_tracking, __("Tracking")],
				[store.order_edit_webhook, __("Order Edit Webhook")],
			].filter(([on]) => on).map(([, label]) => label);
			const status = store.enabled
				? `<span class="indicator-pill green">${__("Enabled")}</span>`
				: `<span class="indicator-pill gray">${__("Disabled")}</span>`;
			const name = frappe.utils.escape_html(store.name);
			const meta = [store.company, store.marketplace].filter(Boolean).map(frappe.utils.escape_html).join(" · ");
			return `<div class="ss-store">
				<div>${status}</div>
				<div><div class="ss-store-name">${name}</div><div class="ss-store-meta">${meta}</div></div>
				<div class="ss-store-features">${features.join(", ") || __("Orders only")}</div>
				<div class="ss-store-actions">
					<button class="btn btn-sm btn-default" data-action="form" data-name="${name}">${__("Open Form")}</button>
					<button class="btn btn-sm btn-primary-light" data-action="configure" data-name="${name}">${__("Configure")}</button>
				</div>
			</div>`;
		});
		this.$body.html(`<div class="ss-list">${rows.join("")}</div>`);
		this.$body.find("button[data-action]").on("click", (e) => {
			const { action, name } = e.currentTarget.dataset;
			if (action === "configure") this.open_wizard(name);
			else frappe.set_route("Form", SETTINGS, name);
		});
	}

	reset_actions(primary_label, primary_action) {
		this.page.clear_actions();
		this.page.clear_inner_toolbar();
		this.page.set_primary_action(primary_label, primary_action);
	}
}

class SetupWizard {
	constructor(setup, name, values) {
		this.setup = setup;
		this.page = setup.page;
		this.name = name;
		this.values = values;
		this.groups = {};
		this.index = 0;

		this.page.set_title(name ? __("Configure {0}", [name]) : __("Connect a Store"));
		this.make_layout();
		this.show_step(0);
		this.saved = JSON.stringify(this.get_values()); // to tell if the user changed something
	}

	make_layout() {
		this.setup.$body.html(`
			<div class="ss-wizard">
				<nav class="ss-rail"></nav>
				<section class="ss-step">
					<header class="ss-head">
						<div class="ss-count"></div>
						<h3 class="ss-title"></h3>
						<p class="ss-intro"></p>
					</header>
					<div class="ss-body"></div>
					<footer class="ss-footer">
						<button class="btn btn-default ss-back">${__("Back")}</button>
						<button class="btn btn-primary ss-next"></button>
					</footer>
				</section>
			</div>`);
		this.$rail = this.setup.$body.find(".ss-rail");
		this.$body = this.setup.$body.find(".ss-body");
		this.setup.$body.find(".ss-back").on("click", () => this.show_step(this.index - 1));
		this.setup.$body.find(".ss-next").on("click", () => this.next());
	}

	// The steps that apply to the values entered so far. Locations and Payouts are left out when they are not used.
	get steps() {
		const values = this.get_values();
		return STEPS.filter((step) => !step.when || step.when(values));
	}

	show_step(index) {
		const steps = this.steps;
		this.index = Math.max(0, Math.min(index, steps.length - 1));
		const step = steps[this.index];
		const last = this.index === steps.length - 1;

		Object.values(this.groups).forEach((group) => group.wrapper.hide());
		if (!this.groups[step.key]) this.groups[step.key] = this.make_group(step);
		if (step.key === "review") this.render_review();
		this.groups[step.key].wrapper.show();

		const $step = this.setup.$body;
		$step.find(".ss-count").text(__("Step {0} of {1}", [this.index + 1, steps.length]));
		$step.find(".ss-title").text(step.title);
		$step.find(".ss-intro").text(step.intro);
		$step.find(".ss-back").toggle(this.index > 0);
		$step.find(".ss-next").text(last ? __("Save") : __("Next: {0}", [steps[this.index + 1].title]));
		this.render_rail(steps);
		this.set_actions();
		window.scrollTo(0, 0);
	}

	next() {
		if (!this.check_step()) return;
		if (this.index === this.steps.length - 1) this.save();
		else this.show_step(this.index + 1);
	}

	// Done steps show a tick and the current step is filled. Any step up to the current one can be opened.
	render_rail(steps) {
		this.$rail.html(
			steps.map((step, i) => {
				const state = i < this.index ? "done" : i === this.index ? "current" : "todo";
				const badge = state === "done" ? frappe.utils.icon("tick", "xs") : i + 1;
				return `<button class="ss-rail-item ${state}" data-index="${i}">
					<span class="ss-badge">${badge}</span><span>${step.title}</span></button>`;
			})
		);
		this.$rail.find("[data-index]").on("click", (e) => {
			const target = cint(e.currentTarget.dataset.index);
			if (target <= this.index || this.check_step()) this.show_step(target);
		});
	}

	// The header keeps the way out and, for a saved store, a save at any step.
	set_actions() {
		this.page.clear_actions();
		this.page.clear_inner_toolbar();
		this.page.set_secondary_action(__("All Stores"), () => this.leave());
		if (this.name) this.page.set_primary_action(__("Save"), () => this.check_step() && this.save());
	}

	// Changes that are not saved are lost on the list, so ask first.
	leave() {
		if (!this.is_changed()) {
			this.setup.show_list();
			return;
		}
		frappe.confirm(__("Leave the setup? The changes are not saved."), () => this.setup.show_list());
	}

	is_changed() {
		return JSON.stringify(this.get_values()) !== this.saved;
	}

	// Mandatory fields of the shown step. get_values shows the missing ones.
	check_step() {
		const step = this.steps[this.index];
		if (!this.groups[step.key].get_values()) return false;
		if (step.key === "connect") return this.check_credentials();
		return step.key === "locations" ? this.check_locations() : true;
	}

	// The store needs a Client ID with its Client Secret, or an Access Token. Say it on this step, not at the save.
	check_credentials() {
		const { client_id, client_secret, access_token } = this.get_values();
		if (client_id ? client_secret : access_token) return true;
		frappe.msgprint(
			client_id
				? __("Enter the Client Secret of the Shopify app.")
				: __("Enter the Client ID and the Client Secret, or an Access Token.")
		);
		return false;
	}

	// The settings refuse Sync Stock Levels without a location to sync. Say it on this step, not at the save.
	check_locations() {
		const values = this.get_values();
		const rows = values.warehouse_locations || [];
		if (!values.sync_stock || rows.some((row) => row.sync_stock && row.warehouse && row.location_id)) return true;
		frappe.msgprint(__("Sync Stock Levels needs a warehouse with Sync Stock and its Shopify location in the Locations table."));
		return false;
	}

	make_group(step) {
		const builders = {
			connect: () => this.connect_fields(),
			features: () => this.feature_fields(step),
			locations: () => this.location_fields(),
			payouts: () => this.payout_fields(),
			review: () => this.review_fields(),
		};
		const fields = (builders[step.key] || (() => in_columns(step.fields.map((f) => this.field(f)))))();
		const group = new frappe.ui.FieldGroup({ fields, body: $("<div>").appendTo(this.$body) });
		group.make();
		group.set_values(this.values);
		group.wrapper = $(group.body);
		return group;
	}

	// A field of the settings doctype, as the form has it. Accounts and warehouses are those of the company.
	field(fieldname, doctype = SETTINGS) {
		const df = { ...frappe.meta.get_docfield(doctype, fieldname) };
		if (fieldname === "shop_name" && this.name) df.read_only = 1; // the shop name is the document name
		// The form asks for these only when the store is enabled. Enabled is on the last step, so each step
		// asks for its own, and the save does not fail at the end.
		if (df.mandatory_depends_on === "enabled") df.reqd = 1;
		if (["Account", "Warehouse", "Cost Center"].includes(df.options) && df.fieldtype === "Link") {
			const is_group = fieldname === "shopify_expense_parent_account" ? 1 : 0;
			df.get_query = () => ({ filters: { company: this.get_values().company, is_group } });
		}
		return df;
	}

	connect_fields() {
		return [
			...in_columns(STEPS[0].fields.map((f) => this.field(f))),
			{ fieldtype: "Section Break" },
			{ fieldtype: "Button", fieldname: "test_connection", label: __("Test Connection"), click: () => this.test_connection() },
			{ fieldtype: "HTML", fieldname: "connection_result" },
		];
	}

	// Two features side by side in each row, each with its heading, so a row stays even when a feature is off.
	feature_fields(step) {
		const fields = [];
		const sections = step.sections.filter(([, , shown]) => !shown || shown());
		for (let i = 0; i < sections.length; i += 2) {
			fields.push({ fieldtype: "Section Break" });
			sections.slice(i, i + 2).forEach(([label, names], column) => {
				if (column) fields.push({ fieldtype: "Column Break" });
				fields.push({ fieldtype: "HTML", fieldname: `heading_${i + column}`, options: `<div class="ss-feature">${label}</div>` });
				fields.push(...names.map((f) => this.field(f)));
			});
		}
		return fields;
	}

	location_fields() {
		const row_fields = ["warehouse", "location_name", "location_id", "sync_stock", "stock_buffer"].map((f) => ({
			...this.field(f, LOCATION_ROW),
			in_list_view: 1,
		}));
		return [
			{ fieldtype: "Button", fieldname: "get_locations", label: __("Get Shopify Locations"), click: () => this.load_locations() },
			{ fieldtype: "HTML", fieldname: "location_names" },
			this.table("warehouse_locations", __("Locations"), row_fields),
		];
	}

	payout_fields() {
		// The step shows only when Sync Payouts is on, and that field is on the Features step, so the
		// conditions on it are left out here.
		const payouts_from = { ...this.field("payouts_from"), depends_on: "", mandatory_depends_on: "", reqd: 1 };
		const accounts = (fields) => fields.map((f) => this.field(f));
		return [
			...in_columns([
				payouts_from,
				this.field("payout_cost_center"),
				this.field("make_payout_journal_entries"),
				this.field("submit_payout_journal_entries"),
			]),
			{ ...this.field("payout_accounts_section"), depends_on: "make_payout_journal_entries", collapsible: 0 },
			...accounts(["payout_bank_account", "payout_clearing_account", "payout_fee_account"]),
			{ fieldtype: "Column Break" },
			...accounts(["payout_refund_account", "payout_adjustment_account", "payout_tax_account", "payout_other_account"]),
		];
	}

	// A child table whose rows the page keeps in this.values, so the grid and the page share one array.
	table(fieldname, label, fields) {
		this.values[fieldname] = this.values[fieldname] || [];
		const rows = this.values[fieldname];
		return { fieldtype: "Table", fieldname, label, fields, data: rows, get_data: () => rows };
	}

	review_fields() {
		return [
			{ fieldtype: "HTML", fieldname: "summary" },
			{ fieldtype: "Section Break" },
			this.field("enabled"),
			{
				fieldtype: "Check",
				fieldname: "queue_order_sync",
				label: __("Sync the orders since the start date after saving"),
				default: this.name ? 0 : 1,
				depends_on: () => this.get_values().order_syncing_start_date,
			},
			{ fieldtype: "Check", fieldname: "add_webhook", label: __("Add the order edit webhook to Shopify after saving"), depends_on: () => this.get_values().order_edit_webhook },
		];
	}

	// The values of every step made so far, over the values the page loaded.
	get_values() {
		const values = { ...this.values };
		Object.values(this.groups).forEach((group) => Object.assign(values, group.get_values(true)));
		return values;
	}

	test_connection() {
		const $result = this.groups.connect.get_field("connection_result").$wrapper;
		frappe.call({
			method: `${API}.test_connection`,
			args: { values: this.get_values(), name: this.name },
			freeze: true,
			freeze_message: __("Asking Shopify..."),
		}).then(({ message: r }) => {
			const scopes = r.missing_scopes.length
				? `<div class="text-warning">${__("The access token misses these scopes: {0}. Add them in the Shopify app, and approve them in the store. Then test again.", [r.missing_scopes.join(", ")])}</div>`
				: `<div class="text-muted">${__("The access token has the scopes that the selected features need.")}</div>`;
			$result.html(`<div class="ss-result">
				<div class="text-success">${__("Connected to {0} ({1}).", [frappe.utils.escape_html(r.shop), r.currency])}</div>${scopes}</div>`);
		});
	}

	load_locations() {
		const group = this.groups.locations;
		frappe.call({
			method: `${API}.get_locations`,
			args: { values: this.get_values(), name: this.name },
			freeze: true,
			freeze_message: __("Getting the locations from Shopify..."),
		}).then(({ message: locations }) => {
			const table = group.get_field("warehouse_locations");
			const rows = table.df.data;
			const number = (location_id) => String(location_id || "").trim().split("/").pop();
			const shopify_names = Object.fromEntries(locations.map((l) => [l.location_id, l.name]));
			rows.forEach((row) => (row.location_name = shopify_names[number(row.location_id)] || row.location_name));
			const known = new Set(rows.map((row) => number(row.location_id)));
			locations.filter((l) => !known.has(l.location_id)).forEach((l) => rows.push({ location_id: l.location_id, location_name: l.name, sync_stock: 0, stock_buffer: 0 }));
			table.grid.refresh();

			const names = locations.map((l) => `<li>${frappe.utils.escape_html(l.location_id)}: ${frappe.utils.escape_html(l.name)}</li>`).join("");
			group.get_field("location_names").$wrapper.html(`<div class="ss-result text-muted">
				${__("Shopify locations. Choose a warehouse for each row you use, and remove the rest.")}<ul>${names}</ul></div>`);
		});
	}

	render_review() {
		const v = this.get_values();
		const on = (field) => (v[field] ? __("On") : __("Off"));
		const rows = [
			[__("Store"), frappe.utils.escape_html(v.shop_name || "")],
			[__("Company"), frappe.utils.escape_html(v.company || "")],
			[__("Marketplace"), frappe.utils.escape_html(v.marketplace || "")],
			[__("Payment Entries"), on("sync_payments")],
			[__("Payouts"), v.sync_payouts ? __("From {0}", [frappe.datetime.str_to_user(v.payouts_from)]) : __("Off")],
			[__("Payout Journal Entries"), v.sync_payouts ? on("make_payout_journal_entries") : __("Off")],
			[__("Stock Sync"), on("sync_stock")],
			[__("Move Fulfillment Orders"), on("move_fulfillment_orders")],
			[__("Shipment Tracking"), on("send_shipment_tracking")],
			[__("Order Edit Webhook"), on("order_edit_webhook")],
			...(frappe.boot.versions?.taxjar_integration
				? [[__("TaxJar Tax Handling"), frappe.utils.escape_html(v.tax_handling || __("TaxJar calculates the tax"))]]
				: []),
			[__("Locations"), (v.warehouse_locations || []).length],
		];
		const notes = [
			[v.sync_stock, __("Stock Sync sets the on hand quantities in Shopify (the available quantities for Projected Qty) to the stock of ERPNext.")],
			[v.send_shipment_tracking && v.notify_customer, __("Shipment Tracking makes Shopify email the customers.")],
			[v.sync_payouts && v.make_payout_journal_entries, v.submit_payout_journal_entries
				? __("Each Deposited payout gets a submitted Journal Entry.")
				: __("Each Deposited payout gets a draft Journal Entry to review and submit.")],
		].filter(([on]) => on).map(([, text]) => `<li>${text}</li>`).join("");
		this.groups.review.get_field("summary").$wrapper.html(`<table class="ss-summary">
			${rows.map(([label, value]) => `<tr><td>${label}</td><td>${value}</td></tr>`).join("")}</table>
			${notes ? `<div class="ss-notes"><strong>${__("When the store is enabled")}</strong><ul>${notes}</ul></div>` : ""}`);
	}

	async save() {
		const values = this.get_values();
		const { queue_order_sync, add_webhook } = values;
		delete values.queue_order_sync;
		delete values.add_webhook;

		const { message: name } = await frappe.call({
			method: `${API}.save_store`,
			args: { values, name: this.name },
			freeze: true,
			freeze_message: __("Saving the store..."),
		});
		frappe.show_alert({ message: __("Store {0} is saved.", [name]), indicator: "green" });
		try {
			if (queue_order_sync && values.enabled && values.order_syncing_start_date) {
				await frappe.call("shopify_integration.shopify_selling.sync.sync_orders_from_start_date", { settings_name: name });
			}
			if (add_webhook && values.order_edit_webhook) {
				await frappe.call("shopify_integration.shopify_selling.webhooks.register_webhook", { settings_name: name });
			}
		} finally {
			// The store is saved. A failure of these steps shows its own message.
			this.setup.show_list();
		}
	}
}
