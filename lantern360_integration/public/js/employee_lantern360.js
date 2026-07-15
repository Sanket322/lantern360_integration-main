frappe.ui.form.on('Employee', {
    refresh(frm) {
        // Show sync button if not already synced
        if (frm.doc.custom_lantern360_sync_status !== 'Synced') {
            frm.add_custom_button(__('Sync to Lantern360'), function () {
                frappe.call({
                    method: 'lantern360_integration.lantern360_integration.api.v1.sync_employee_to_lantern360',
                    args: { employee_name: frm.doc.name },
                    freeze: true,
                    freeze_message: __('Syncing employee to Lantern360...'),
                    callback: function (r) {
                        if (r.message && r.message.status === 'success') {
                            frappe.msgprint({
                                title: __('Sync Successful'),
                                indicator: 'green',
                                message: __('Employee synced to Lantern360. User ID: {0}', [r.message.lantern360_user_id])
                            });
                        } else {
                            frappe.msgprint({
                                title: __('Sync Failed'),
                                indicator: 'red',
                                message: r.message ? r.message.message : __('Unknown error')
                            });
                        }
                        frm.reload_doc();
                    }
                });
            }, __('Lantern360'));
        }

        // Show dashboard headline based on sync status
        if (frm.doc.custom_lantern360_sync_status === 'Synced') {
            frm.dashboard.set_headline(
                __('<span style="color:green;">&#10004; Synced to Lantern360 (User ID: {0})</span>', [frm.doc.custom_lantern360_user_id])
            );
        } else if (frm.doc.custom_lantern360_sync_status === 'Failed') {
            frm.dashboard.set_headline(
                __('<span style="color:red;">&#10008; Lantern360 sync failed</span>')
            );
        }
    }
});
