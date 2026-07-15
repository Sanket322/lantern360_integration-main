frappe.ui.form.on('Lantern360 Settings', {
    refresh(frm) {
        frm.add_custom_button(__('Test Connection'), function () {
            frappe.call({
                method: 'lantern360_integration.lantern360_integration.api.v1.test_connection',
                freeze: true,
                freeze_message: __('Testing connection to Lantern360...'),
                callback: function (r) {
                    if (r.message && r.message.status === 'success') {
                        frappe.msgprint({
                            title: __('Connection Successful'),
                            indicator: 'green',
                            message: __('Successfully connected to Lantern360.<br>Token: {0}', [r.message.token_preview])
                        });
                        frm.reload_doc();
                    } else {
                        frappe.msgprint({
                            title: __('Connection Failed'),
                            indicator: 'red',
                            message: r.message ? r.message.message : __('Unknown error')
                        });
                    }
                }
            });
        }, __('Actions'));

        frm.add_custom_button(__('Trigger Bulk Sync'), function () {
            frappe.confirm(
                __('This will sync all unsynced employees to Lantern360 in the background. Continue?'),
                function () {
                    frappe.call({
                        method: 'lantern360_integration.lantern360_integration.api.v1.trigger_bulk_sync',
                        freeze: true,
                        freeze_message: __('Starting bulk sync...'),
                        callback: function (r) {
                            if (r.message) {
                                frappe.msgprint({
                                    title: __('Bulk Sync Started'),
                                    indicator: 'blue',
                                    message: r.message.message
                                });
                            }
                        }
                    });
                }
            );
        }, __('Actions'));
    }
});
