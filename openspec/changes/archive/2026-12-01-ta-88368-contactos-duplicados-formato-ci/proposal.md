## Why

En la ficha de Contactos se podían crear clientes y proveedores duplicados por CI/RIF/Pasaporte y por correo, y el formato del CI solo se validaba en el onchange del formulario. La condición `if "vat" and "prefix_vat" in vals` se evalúa como `"prefix_vat" in vals`, así que un alta por RPC o una importación sin columna de prefijo no se validaba; en `write` se usaba el prefijo del payload y no el del contacto; las filas de un mismo lote no se comparaban entre sí; las búsquedas excluían los archivados; el correo se comparaba distinguiendo mayúsculas; y si el CNE no respondía, el alta saltaba el control de correo.

## What Changes

- El CI/RIF se valida (formato y duplicidad) en toda vía de entrada: al crear, con el prefijo por defecto si no viene, y detectando filas repetidas del mismo lote; al escribir, con los valores finales del contacto, solo si el CI/RIF cambia; al desarchivar y al quitarle el padre a un contacto, solo la duplicidad.
- El formato venezolano: solo dígitos sin separadores, y letras y dígitos para pasaporte (`P`). No aplica a contactos de otro país.
- Solo se validan y cuentan los contactos dueños de su CI/RIF: los contactos y direcciones de una empresa llevan la copia que Odoo sincroniza desde el padre, y el partner de una compañía (las sucursales comparten el RIF de su matriz) queda fuera. Al crear una compañía, el RIF lo escribe el campo relacionado una vez creada.
- Los pasaportes se comparan sin distinguir mayúsculas y el CI/RIF cuenta aunque el otro contacto esté archivado.
- El correo se compara por la dirección normalizada (`email_normalized`, con índice), sin distinguir mayúsculas, también dentro del lote, y con el alcance de la compañía del contacto. Los archivados no bloquean el alta (Odoo crea remitentes de correo, usuarios y registros del portal buscando solo activos); sí se bloquea desarchivar un duplicado. Se revalida al pasar a tipo `contact` y se controla antes de la consulta al CNE.
- «Crear empresa» desde un contacto pasa su CI/RIF, con su prefijo, a la empresa nueva sin chocar con el propio contacto. Cambiar el país también dispara el control de formato.
- Los procesos internos con `sudo()` y `skip_vat_unique_check` (beneficiarios de `binaural_clinics`) no se validan.

## Impact

- Módulo: `l10n_ve_contact` (`res.partner`, `res.company`).
- Comportamiento: ahora se rechazan CI con puntos, guiones, espacios o letras (salvo pasaportes) en contactos venezolanos, por formulario, RPC o importación; los procesos o pruebas que crean contactos con `V12345678` o `J-12345678-9` fallan. Desarchivar un contacto puede fallar si su CI/RIF o correo lo tiene otro.
- Datos: los duplicados existentes no se corrigen; reescribir el mismo CI/RIF o correo no falla.
- Decisión respecto de la tarea: el correo de un contacto archivado no bloquea un alta nueva (sí desarchivarlo), para no romper el correo entrante, el alta de usuarios ni el portal.
- Pruebas de otros módulos de este repo (`l10n_ve_accountant`, `l10n_ve_dispatch_guide_digital`, `l10n_ve_donation`, `l10n_ve_exchange_difference`, `l10n_ve_igtf`, `l10n_ve_invoice`, `l10n_ve_invoice_digital`, `l10n_ve_payment_extension`): sus datos de prueba pasan la letra del `vat` a `prefix_vat`.
- Otros repos: las pruebas de `integra-addons` que crean contactos venezolanos con letra en el `vat` deben ajustarse.
