import { onRpc, defineModels, fields } from "@web/../tests/web_test_helpers";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import { hootPosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";
import { PosConfig as CorePosConfig } from "@point_of_sale/../tests/unit/data/pos_config.data";
import { ResPartner as PosResPartner } from "@point_of_sale/../tests/unit/data/res_partner.data";
import { ResUsers as PosResUsers } from "@point_of_sale/../tests/unit/data/res_users.data";

// Los datos de prueba del core no arrancan con la localización instalada:
// - l10n_ve_location redefine res.partner.city como related de city_id, y el
//   servidor de pruebas descarta los dos campos, pero los contactos lo traen.
// - `lang` solo admite los idiomas instalados en la base, y esos registros
//   usan en_US.
// - La caja no tiene moneda alterna, y l10n_ve_pos la lee al arrancar.
// Aquí los campos vuelven a ser texto libre y la caja trae moneda y tasa.
class ResPartner extends PosResPartner {
    city = fields.Char();
    lang = fields.Char();
}
class ResUsers extends PosResUsers {
    lang = fields.Char();
}
class PosConfig extends CorePosConfig {
    _records = CorePosConfig.prototype.constructor._records.map((config) => ({
        ...config,
        foreign_currency_id: 125,
        foreign_rate: 2,
        foreign_inverse_rate: 0.5,
    }));
}
const REPLACED = new Map([
    [CorePosConfig, PosConfig],
    [PosResPartner, ResPartner],
    [PosResUsers, ResUsers],
]);

// definePosModels() del core con los modelos de arriba: permite montar el PdV
// real (setupPosEnv) en las pruebas de la localización.
export function defineVePosModels() {
    const posModels = hootPosModels.map((model) => REPLACED.get(model) || model);
    const posModelNames = posModels.map((model) => model._name);
    const mailOnly = Object.values(mailModels).filter(
        (model) => !posModelNames.includes(model._name)
    );
    onRpc("/pos/ping", () => {});
    defineModels([...mailOnly, ...posModels]);
}
