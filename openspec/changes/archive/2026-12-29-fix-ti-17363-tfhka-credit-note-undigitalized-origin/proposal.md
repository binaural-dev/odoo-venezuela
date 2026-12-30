## Why

Con «digitalización con pago» activa, la nota de crédito de una factura que no está en The Factory HKA queda publicada, con número de la serie digital y sin forma de enviarla: el botón solo aparecía si la factura original estaba digitalizada, y en ese modo la nota tampoco entra sola en la cola. Pasa con facturas de un diario no digital y con facturas de un diario digital sin enviar.

La imprenta sí acepta esa nota: en el staging de 20.0 se envió llamando la acción por fuera de la pantalla.

## What Changes

- El botón de la nota de crédito digital aparece en toda nota de crédito de cliente publicada, sin digitalizar, con factura original y en un diario digital, aunque la original no esté en la imprenta.
- El resto del envío no cambia: con «digitalización con pago» la nota pasa por la misma validación de secuencia, entra en la cola e informa la factura original.

## Impact

- **Specs afectadas**: `l10n_ve_invoice_digital`.
- **Código**: `_compute_invisible_check` en `models/account_move.py`.
- **Usuarios**: también verán el botón las notas publicadas antes de activar la facturación digital si su diario pasó a ser digital, igual que ya ocurre con las facturas.
- **Número de la factura original**: es el de Odoo, sin prefijo ni año. Si la factura es de un diario no digital, puede coincidir con el de otra factura que sí está en la imprenta. Si es de un diario digital y se envía después de su nota, puede recibir otro número.
- **Modo sin pago**: el botón también aparece si la nota quedó sin entrar en la cola; ahí no hay validación de secuencia previa.
- **Fuera de alcance**: la nota de débito, que tiene la misma condición.
- **Monto de la factura original**: el IGTF sugerido del 3 % que inflaba `montoFacturaAfectada` se corrige en el change `2026-12-29-fix-ta-90430-tfhka-affected-amount-igtf`, en un commit aparte de esta misma rama para poder llevarlo en otro ticket.
