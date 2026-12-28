import { describe, expect, test } from "@odoo/hoot";
import { SelfOrderRouter } from "@pos_self_order/app/services/self_order_router_service";
import {
    REPEATED_SCAN_MS,
    isRepeatedScan,
} from "@l10n_ve_pos_self_order/overrides/self_order_service";
import "@l10n_ve_pos_self_order/overrides/self_order_router_service";

describe("l10n_ve_pos_self_order barcode scans in the kiosk", () => {
    test("two reads of the same barcode in a row are one product", () => {
        const lastScan = { barcode: null, time: 0 };
        expect(isRepeatedScan(lastScan, "7591001000123", 10000)).toBe(false);
        expect(isRepeatedScan(lastScan, "7591001000123", 10150)).toBe(true);
    });

    test("the same product scanned again after the window is another unit", () => {
        const lastScan = { barcode: null, time: 0 };
        isRepeatedScan(lastScan, "7591001000123", 10000);
        expect(isRepeatedScan(lastScan, "7591001000123", 10000 + REPEATED_SCAN_MS)).toBe(false);
    });

    test("another product right after is not a repeated read", () => {
        const lastScan = { barcode: null, time: 0 };
        isRepeatedScan(lastScan, "7591001000123", 10000);
        expect(isRepeatedScan(lastScan, "7591001000456", 10100)).toBe(false);
    });

    test("a scan on the product list does not open the cart", () => {
        const router = { suppressScanCartNav: true, _allowScanCartNav: false };
        expect(SelfOrderRouter.prototype.navigate.call(router, "cart")).toBe(undefined);
        expect(router._allowScanCartNav).toBe(false);
    });
});
