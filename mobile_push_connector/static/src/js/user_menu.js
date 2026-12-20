/** @odoo-module **/
// "Connect your phone" in the user menu (docs/DESIGN.md §14.1). Same shape on Odoo 17-20.
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

function odooGoConnectItem() {
    return {
        type: "item",
        id: "odoo_go_connect",
        description: _t("Connect your phone"),
        href: "/odoo_go/connect",
        callback: () => {
            browser.open("/odoo_go/connect", "_blank");
        },
        sequence: 45,
    };
}

registry.category("user_menuitems").add("odoo_go_connect", odooGoConnectItem);
