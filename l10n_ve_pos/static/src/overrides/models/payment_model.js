/** @odoo-module */

import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import { patch } from "@web/core/utils/patch";
import { GT, LT } from "@point_of_sale/app/utils/numbers";
import { roundPrecision } from "@web/core/utils/numbers";

// Live patch for Odoo 20 PosPayment.
//
// `amount` is the amount in the POS main currency; `foreign_amount` is its
// value in the company's foreign currency (the dual-currency accounting
// column), kept in sync using the conversion helpers exposed by pos.order. A
// payment made in a currency other than the order's (Odoo 20 native
// `foreign_currency_id` + `amount_currency`, chosen by the cashier on the
// payment method) keeps what the customer handed over in `amount_currency`.
patch(PosPayment.prototype, {
    setup(vals) {
        super.setup(...arguments);
        this.foreign_amount = vals.foreign_amount || 0;
        this.foreign_rate = vals.foreign_rate || 0;
    },

    serializeForORM(opts = {}) {
        const data = super.serializeForORM(opts);
        data["foreign_amount"] = this.foreign_amount || 0;
        // `foreign_rate` is not set here: the order sync serializes its
        // payments without calling this method, so the rate is stamped on the
        // order's payment commands (PosOrder._setPaymentForeignRates).
        return data;
    },

    _recomputeForeignFromLocal() {
        // Called when the local `amount` is the source of truth (core setAmount).
        // Uses the centralized pos_order._convert (mirror of pos.config._convert).
        //
        // Runs for EVERY payment method, not just is_foreign_currency ones.
        // A payment tendered in local currency (Bs) still needs its USD
        // equivalent for dual-currency accounting — see
        // openspec/migration-lessons.md, "Pendientes por tratar
        // (2026-07-10)". Gating this on is_foreign_currency used to zero
        // foreign_amount for local-method payments, which silently zeroed
        // foreign_debit/foreign_credit on every downstream accounting line
        // (pos_session.py session close, pos_payment.py invoice payment
        // moves) even though the conversion itself has nothing to do with
        // which currency the cashier typed the amount in.
        const order = this.pos_order_id;
        if (!order || typeof order.localToForeign !== "function") {
            this.foreign_amount = 0;
            return;
        }
        // _convertOrderAmount uses the refund's original-sale rate when the
        // order has refund lines, and the live rate otherwise. This keeps a
        // refund paid in local currency (Bs) valued in USD at the SAME rate
        // as the refund total, instead of today's rate.
        this.foreign_amount = order._convertOrderAmount(this.amount || 0);
    },

    get isForeignPayment() {
        return Boolean(this.isDifferentCurrency);
    },

    get currencySettings() {
        // Settings of the payment method for the currency of this payment
        // (pos.payment.method.currency: cross journals, and what the modules
        // that extend it add, like the IGTF flag). Undefined when none.
        return this.payment_method_id?.currency_setting_ids?.find(
            (setting) => setting.currency_id?.id === this.currency?.id
        );
    },

    get usesAlternateEngine() {
        // The payment currency is the company's foreign currency (USD): its
        // conversions use the config rate and the frozen rate of a refund,
        // the same engine as the totals. Any other currency (EUR) uses the
        // rate of the currency itself.
        const order = this.pos_order_id;
        const foreignId = order?._currencyId?.(order._getForeignCurrencyRecord?.());
        return Boolean(foreignId) && this.foreign_currency_id?.id === foreignId;
    },

    _localToPaymentCurrency(localAmount) {
        const order = this.pos_order_id;
        if (this.usesAlternateEngine) {
            return order._convertOrderAmount(localAmount);
        }
        return order.convertAmountToCurrency(localAmount, this.currency);
    },

    _paymentCurrencyToLocal(amount) {
        const order = this.pos_order_id;
        if (this.usesAlternateEngine) {
            return order._convertForeignOrderAmount(amount);
        }
        const inCompanyCurrency = this.currency.convertToDefaultCurrency(amount);
        return order.currency.round(order.currency.convert(inCompanyCurrency));
    },

    setAmount(value, currency = this.pos_order_id.currency) {
        // `currency` is the one `value` is typed in. A foreign payment typed
        // in its own currency goes through set_foreign_amount (the hook l10n_ve_pos_igtf patches).
        if (this.isForeignPayment && currency.id === this.foreign_currency_id.id) {
            this.pos_order_id.assertEditable();
            this.set_foreign_amount(value);
            return;
        }
        super.setAmount(value, currency);
        this._recomputeForeignFromLocal();
        if (this.isForeignPayment) {
            this.amount_currency = this.usesAlternateEngine
                ? this.foreign_amount
                : this._localToPaymentCurrency(this.amount);
        }
    },

    get_amount() {
        // Odoo 19 renamed to getAmount(); keep get_amount() as an alias
        // because our templates and helpers still use snake_case.
        return this.getAmount();
    },

    get_foreign_amount() {
        return this.foreign_amount || 0;
    },

    set_foreign_amount(amount) {
        // Foreign payment: the user typed the amount in the payment currency. We
        // need to compute the equivalent LOCAL amount so the core's
        // remainingDue = totalDue - amountPaid works.
        //
        // Business rule (Odoo native behavior for foreign payments): when
        // the foreign amount covers the foreign due of the order, we treat
        // the order as fully settled — the local `amount` is set to exactly
        // the LOCAL remaining due, not the mathematical `foreign / rate`.
        // Difference between them is FX-rounding noise that in real
        // accounting is absorbed by an FX gain/loss entry.
        //
        // If the foreign amount is a partial payment (< foreign due), fall
        // back to strict conversion.
        //
        // Combined payments (some lines in local, some in foreign) work
        // because the foreign due is always derived from the LOCAL remaining
        // due (totalDue - amountPaid across ALL payment lines, whatever their
        // currency), then converted once. That way lines paid in local
        // currency count correctly toward the foreign due.
        const order = this.pos_order_id;
        const requested = Number(amount) || 0;
        const engine = this.usesAlternateEngine;
        this.foreign_amount = requested;
        this.amount_currency = requested;

        if (!order || typeof order.foreignToLocal !== "function") {
            this.amount = 0;
            return;
        }

        // Local remaining due BEFORE this payment line.
        // Uses core totalDue/amountPaid semantics but subtracts SELF so a
        // re-edit of the same line doesn't cascade.
        const localTotal = Number(order.totalDue ?? 0) || 0;
        const localPaidOthers = Array.from(order.payment_ids || []).reduce((sum, line) => {
            if (line === this) return sum;
            const done = typeof line.isDone === "function" ? line.isDone() : true;
            if (!done) return sum;
            const lineAmount = typeof line.getAmount === "function"
                ? line.getAmount()
                : (line.amount || 0);
            return sum + (Number(lineAmount) || 0);
        }, 0);
        const localDueBefore = localTotal - localPaidOthers;

        // Refund with a KNOWN original foreign rate (prefetched by the payment
        // screen from the original order's foreign tender): mirror the tender
        // exactly. Value the line as |foreign| * rate (direct), so refunding
        // $45 gives back the SAME Bs the original $45 payment recorded
        // (matches "ver pagos de origen" to the cent), instead of the
        // sale-oriented due-snapping below. Only snap to the exact local due
        // when the tender just covers it (within one foreign-rounding step),
        // to kill the sub-cent drift of the rounded foreign due on a full
        // refund. Refund lines are negative, so foreign_amount is negated too.
        const exactRate = engine && typeof order.getRefundForeignRate === "function"
            ? order.getRefundForeignRate() : 0;
        if (exactRate > 0) {
            const sign = localTotal < 0 ? -1 : 1;
            const mag = Math.abs(requested);
            this.foreign_amount = sign * mag;
            this.amount_currency = this.foreign_amount;
            // foreign→local at the exact original rate, via the shared engine
            // primitive (exactRate is already local-per-foreign).
            const directLocal = order.foreignToLocalAtRate(mag, exactRate);
            const absDue = Math.abs(localDueBefore);
            // "Covers the due" is decided in the currency the cashier typed:
            // the typed magnitude is at most one foreign step away from the
            // due the cashier sees (the exact-rate due rounded to the foreign
            // currency; main→foreign multiplier 1/exactRate). currency.comp
            // rounds both operands first, so float noise right at the step
            // (0.40000000000009 Bs for 1 cent at 40) no longer turns the
            // boundary into a mirror (task 83148, H20).
            const fc = this.currency;
            const fRounding = Number(fc?.rounding) || 0.01;
            const dueForeign = order.localToForeignAtRate(absDue, 1 / exactRate, false);
            const hasComp = typeof fc?.comp === "function";
            const dueShown = hasComp
                ? fc.round(dueForeign)
                : roundPrecision(dueForeign, fRounding);
            const distance = Math.abs(mag - dueShown); // magnitudes, no sign
            // Typed amounts come in foreign steps, so the distance is a whole
            // number of steps plus noise: half a step separates 1 from 2.
            const coversDue = hasComp
                ? fc.comp(distance, fRounding) !== GT
                : distance < fRounding * 1.5;
            this.amount = coversDue
                ? localDueBefore // full/exact refund: snap to due, no drift
                : sign * directLocal; // overpay/partial: mirror the tender
            return;
        }

        // A refund payment carries the refund's sign even if the cashier
        // typed a positive amount (task 83148, H1). Sales keep what was typed.
        const sign = localTotal < 0 ? -1 : 1;
        const signedRequested = sign < 0 && requested > 0 ? -requested : requested;
        this.amount_currency = signedRequested;

        // Convert local due to foreign ONCE (same rounding as
        // get_foreign_total_with_tax → foreign_currency.round).
        //
        // _convertOrderAmount (not the raw localToForeign) so a REFUND uses
        // the frozen original-sale rate, not today's live rate: otherwise the
        // foreign due shown/typed here diverges from the foreign amount the
        // original payment actually had (visible via "ver pagos de origen").
        const foreignDueBefore = this._localToPaymentCurrency(localDueBefore);

        const fc = this.currency;
        const hasComp = Boolean(fc && typeof fc.comp === "function");

        // "Covers the due" means same sign and |requested| >= |due|. Works for
        // both positive (sales) and negative (refunds) amounts. With the order
        // already overpaid the due is the change to give back, negative on a
        // sale: a positive amount is a new payment, not that change, and goes
        // through the strict conversion below.
        const sameSign = signedRequested * foreignDueBefore > 0;
        const absRequested = requested < 0 ? -requested : requested;
        const absDue = foreignDueBefore < 0 ? -foreignDueBefore : foreignDueBefore;

        // currency.comp() rounds both operands to the foreign currency
        // precision before comparing, so the half-rounding tolerance is
        // built in. isZero() also treats sub-rounding residual due (fx
        // noise) as "nothing due". Manual fallback for unresolved currency.
        const coversDue = sameSign && (hasComp
            ? !fc.isZero(foreignDueBefore) && fc.comp(absRequested, absDue) !== LT
            : foreignDueBefore !== 0
                && absRequested + (Number(fc?.rounding) || 0.01) / 2 >= absDue);

        if (coversDue) {
            // Typed exactly the due shown: the local amount is the local due,
            // with no round trip. Typed more: the whole tender is converted
            // at the rate of its currency, so the line is worth what was
            // handed over and the change comes from it. Converting only the
            // excess over the ROUNDED due shifted the line by up to half a
            // step of the payment currency (task 87709). isPositive()
            // discards float noise below the currency precision. Amounts are
            // magnitudes that take the sign of the due (negative on a refund, or
            // when it is the change of an overpaid sale).
            const dueSign = foreignDueBefore < 0 ? -1 : 1;
            const overpaymentForeign = absRequested - absDue;
            const hasOverpay = hasComp
                ? fc.isPositive(overpaymentForeign)
                : overpaymentForeign > 0;
            const absLocalDue = localDueBefore < 0 ? -localDueBefore : localDueBefore;
            const absTenderLocal = hasOverpay
                ? this._paymentCurrencyToLocal(absRequested)
                : absLocalDue;
            this.amount = absTenderLocal > absLocalDue ? dueSign * absTenderLocal : localDueBefore;
            this._stampForeignAmount(signedRequested);
            return;
        }

        // Partial payment: strict mathematical conversion. Refund-aware so a
        // partial refund's local (main-currency) amount is proportional to
        // the original sale's rate, not today's rate.
        this.amount = this._paymentCurrencyToLocal(signedRequested);
        this._stampForeignAmount(signedRequested);
    },

    _stampForeignAmount(typed) {
        // Company foreign currency: what was typed is the alternate amount.
        // Another currency: the alternate amount is the local one converted.
        if (this.usesAlternateEngine) {
            this.foreign_amount = typed;
        } else {
            this._recomputeForeignFromLocal();
        }
        this.amount_currency = typed;
    },
});
