## MODIFIED Requirements

### Requirement: Configuración TFHKA por compañía y generación de token

Cada compañía DEBE (MUST) poder configurar sus credenciales TFHKA (`username_tfhka`, `password_tfhka`, `url_tfhka`), el interruptor general `invoice_digital_tfhka` y la validación de secuencia `sequence_validation_tfhka` (por defecto `True`) desde ajustes (campos related con `readonly=False` en `res.config.settings`). El método `generate_token_tfhka` DEBE (MUST) validar que usuario, clave y URL estén configurados, autenticarse contra el endpoint `/Autenticacion` y almacenar el token recibido en `token_auth_tfhka`. Si la respuesta no es un JSON válido (por ejemplo, la página web del portal), DEBE (MUST) pedir que se revise la URL, registrar la llamada en `tfhka.api.log` y conservar el token que había; la cola lo trata como un error de conexión y lo reintenta.

(Antes: una respuesta que no era JSON mostraba un error técnico de Python.)

#### Scenario: Credenciales incompletas

- **WHEN** se solicita generar el token sin usuario, clave o URL configurados
- **THEN** se lanza un error indicando el dato faltante y no se llama a la API

#### Scenario: Autenticación exitosa

- **WHEN** la API responde con código 200 y un campo `token`
- **THEN** el token se guarda en `token_auth_tfhka` de la compañía

#### Scenario: URL del portal en vez de la API

- **WHEN** se genera el token con una URL que responde una página web
- **THEN** el mensaje pide revisar la URL de la API, la llamada queda en el registro y el token anterior no cambia

## ADDED Requirements

### Requirement: Avisos de configuración en los diarios de TFHKA

Con TFHKA activa en la compañía, los avisos de configuración de `l10n_ve_invoice` DEBEN (MUST) aparecer en los diarios de TFHKA: en los de venta, por alícuotas y secuencia de notas de crédito; en los de banco o caja marcados como digitales, por los métodos de pago entrantes sin cuenta. NO DEBEN (MUST NOT) aparecer en los diarios de otra imprenta por causa de TFHKA.

#### Scenario: Diario de otra imprenta

- **WHEN** falta la alícuota general y la compañía tiene un diario de TFHKA y otro de otra imprenta que no está activa
- **THEN** solo el de TFHKA muestra el aviso

#### Scenario: Caja digital con un método sin cuenta

- **WHEN** un diario de caja de TFHKA tiene un método de pago entrante sin cuenta
- **THEN** el diario lo avisa; si el diario deja de ser digital, no
