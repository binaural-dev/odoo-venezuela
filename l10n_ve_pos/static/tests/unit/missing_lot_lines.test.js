import { test, expect, describe } from "@odoo/hoot";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import "@l10n_ve_pos/overrides/services/pos_store";

const TRACKING = { use_create_lots: true, use_existing_lots: true };

function makeLine({ tracking = "serial", valid = false, refunded = undefined } = {}) {
    return {
        getProduct: () => ({ tracking }),
        hasValidProductLot: () => valid,
        refunded_orderline_id: refunded,
    };
}

function missing(lines, pickingType = TRACKING) {
    return PosStore.prototype._getMissingLotLines.call({ pickingType }, { lines });
}

describe("l10n_ve_pos PosStore._getMissingLotLines", () => {
    test("a serial or lot product without its number stops the payment", () => {
        const serial = makeLine();
        const lot = makeLine({ tracking: "lot" });
        expect(missing([serial, lot])).toEqual([serial, lot]);
    });

    test("complete lines and untracked products do not stop it", () => {
        expect(missing([makeLine({ valid: true }), makeLine({ tracking: "none" })])).toEqual([]);
    });

    test("a refund line is left out", () => {
        expect(missing([makeLine({ refunded: { id: 1 } })])).toEqual([]);
    });

    test("an operation type without lots does not ask for them", () => {
        expect(missing([makeLine()], { use_create_lots: false, use_existing_lots: false })).toEqual([]);
    });
});
