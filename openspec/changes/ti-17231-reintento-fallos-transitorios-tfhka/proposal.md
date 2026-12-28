## Why

Cuando The Factory HKA responde HTTP 502, 503 o 504, la factura queda en `error` sin reintentarse y la cola de su diario se detiene hasta que alguien la atiende. En la compañía que lo reportó ocurrió con un 502 durante una caída de la imprenta.

La causa es que solo los fallos de red se trataban como fallo de conexión: una respuesta 5xx es una respuesta HTTP, y se clasificaba como un rechazo de negocio. El inicio de sesión tenía el mismo problema con los timeouts.

Reintentar sin más no es seguro. En el modo normal el número se calcula como «último de TFHKA + 1» en cada intento: si TFHKA emitió la factura y se perdió la respuesta, el reintento emite otra con el número siguiente. Eso ya podía pasar con los timeouts.

## What Changes

- Un 5xx, 408 o 429 sin `codigo` de negocio y los códigos 99 y 500 se reintentan como fallo de conexión, también en el inicio de sesión. Los rechazos por datos (203 y 205) quedan igual. Se mantienen los 5 intentos.
- Antes de cada `/Emision` se guardan el número y un `transaccionId` propio del documento. Mientras no haya respuesta definitiva, el siguiente intento consulta `/EstadoDocumento`: si el documento ya existe se registra sin reenviarlo, y si no se puede saber queda en `error`.
- Un administrador de contabilidad resuelve ese caso con «Emitido por TFHKA» o «No emitido por TFHKA». Mientras tanto el documento no se puede cancelar ni pasar a borrador.
- Un documento cancelado ya no detiene la cola. Un borrador o un cancelado no se puede reintentar: antes el botón lo emitía.
- Con diarios que comparten numeración, si TFHKA asigna el número que tiene como nombre otra factura en cola, se intercambian los nombres. Un documento confirmado que no está en la cola conserva su número.
- El número que aceptó TFHKA se guarda en `tfhka_document_number` (el mismo campo de 20.0). Las notas, las retenciones, el PDF y el correo al cliente lo usan, porque puede no coincidir con el nombre en Odoo.
- Si TFHKA emite con un número distinto del enviado, Odoo registra el de TFHKA y avisa en el chatter. Puede pasar porque ahora recibe un `transaccionId`.
- Una retención o guía en cola sale de ella al cancelarla. En borrador no se envía.
- «No emitido por TFHKA» libera el documento sin reenviarlo: la persona lo reintenta, lo corrige o lo cancela. Si TFHKA rechaza la consulta de estado, no se libera.
- Migración: marca los documentos cuyo último envío quedó sin respuesta según `tfhka.api.log`, y cambia el número en la plantilla de correo existente sin tocar lo personalizado.

## Impact

- **Specs afectadas**: `l10n_ve_invoice_digital` (también describe las guías de `l10n_ve_dispatch_guide_digital`).
- **Código**: `services/`, `models/`, `wizard/tfhka_issued_wizard.py`, vistas de factura, retención y guía, y migraciones `19.0.1.4.16` y `19.0.1.2.4`. Los dos módulos se actualizan juntos.
- **Lo que no cambia**: el orden de la cola, el número de intentos, los payloads (salvo `transaccionId`, que antes iba vacío) y las extensiones de `integra-addons`, que solo sobrescriben métodos `_prepare_*`.
- **Por confirmar en el demo de TFHKA**: que `/EstadoDocumento` devuelve el `transaccionId` enviado, que un documento inexistente responde `codigo` 203, que un número repetido responde 201 y que TFHKA respeta el `numeroDocumento` cuando también recibe un `transaccionId`.
- **Fuera de alcance**: qué hacer después de agotar los intentos y el porte a 20.0.
