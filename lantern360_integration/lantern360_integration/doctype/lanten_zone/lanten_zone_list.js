frappe.listview_settings["Lanten Zone"] = {
	onload(listview) {
		listview.page.add_inner_button(__("Fetch from Lantern360"), function () {
			frappe.call({
				method: "lantern360_integration.lantern360_integration.api.v1.fetch_lantern360_zones",
				freeze: true,
				freeze_message: __("Fetching zones from Lantern360..."),
				callback(r) {
					if (r.message && r.message.status === "success") {
						frappe.msgprint(r.message.message);
						listview.refresh();
					} else {
						frappe.msgprint(__("Failed to fetch zones"));
					}
				},
			});
		});
	},
};
