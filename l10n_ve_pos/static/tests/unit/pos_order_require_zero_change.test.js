/** @odoo-module */

import { test, expect, describe } from "@odoo/hoot";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import "@l10n_ve_pos/overrides/models/pos_order";
import "@l10n_ve_pos/overrides/utils/order_payment_validation";

function makeCurrency(rounding = 0.01) {
    return {
        isZero: (value) => Math.abs(value) < rounding / 2,
    };
}

function makeOrder({ requireZeroChange = true, change = 0, paid = true } = {}) {
    return {
        config: { require_zero_change: requireZeroChange },
        currency: makeCurrency(),
        change,
        payment_ids: [{ amount: 10 }],
        lines: [{ id: 1 }],
        isPaid: () => paid,
        _isValidEmptyOrder: () => true,
        isCustomerRequired: false,
        hasPendingChange: PosOrder.prototype.hasPendingChange,
    };
}

describe("PosOrder.canBeValidated — setting require_zero_change", () => {
    test("allows validation with change when setting is disabled", () => {
        const order = makeOrder({ requireZeroChange: false, change: -2.0, paid: true });
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(false);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(true);
    });

    test("blocks validation when setting is enabled and change is non-zero", () => {
        const order = makeOrder({ requireZeroChange: true, change: -2.0, paid: true });
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(true);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(false);
    });

    test("allows validation when setting is enabled and exact amount is paid", () => {
        const order = makeOrder({ requireZeroChange: true, change: 0, paid: true });
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(false);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(true);
    });

    test("enables validation once pending change is recorded and squared to zero", () => {
        const order = makeOrder({ requireZeroChange: true, change: -2.0, paid: true });
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(false);

        order.change = 0;
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(false);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(true);
    });

    test("blocks validation on refund orders with pending change when setting is enabled", () => {
        const order = makeOrder({ requireZeroChange: true, change: 2.0, paid: true });
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(true);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(false);
    });

    test("keeps validation disabled when order still has remaining due", () => {
        const order = makeOrder({ requireZeroChange: true, change: 0, paid: false });
        expect(PosOrder.prototype.hasPendingChange.call(order)).toBe(false);
        expect(PosOrder.prototype.canBeValidated.call(order)).toBe(false);
    });
});

describe("OrderPaymentValidation.askBeforeValidation — pending change guard", () => {
    function makeValidation(order) {
        const dialogs = [];
        return {
            validation: {
                order,
                pos: { dialog: { add: (component, props) => dialogs.push({ component, props }) } },
            },
            dialogs,
        };
    }

    test("aborts validation and shows dialog when pending change exists", async () => {
        const { validation, dialogs } = makeValidation(
            makeOrder({ requireZeroChange: true, change: -2.0, paid: true })
        );
        const result = await OrderPaymentValidation.prototype.askBeforeValidation.call(validation);
        expect(result).toBe(false);
        expect(dialogs).toHaveLength(1);
    });

    test("proceeds without dialog when change is zero", async () => {
        const { validation, dialogs } = makeValidation(
            makeOrder({ requireZeroChange: true, change: 0, paid: true })
        );
        const result = await OrderPaymentValidation.prototype.askBeforeValidation.call(validation);
        expect(result).toBe(true);
        expect(dialogs).toHaveLength(0);
    });

    test("proceeds without dialog when setting is disabled even with change", async () => {
        const { validation, dialogs } = makeValidation(
            makeOrder({ requireZeroChange: false, change: -2.0, paid: true })
        );
        const result = await OrderPaymentValidation.prototype.askBeforeValidation.call(validation);
        expect(result).toBe(true);
        expect(dialogs).toHaveLength(0);
    });
});
