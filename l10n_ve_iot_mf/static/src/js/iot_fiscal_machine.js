/** @odoo-module **/

import { Widget } from "@web/views/widgets/widget";
import { registry } from "@web/core/registry";
import { DeviceController } from "@iot/device_controller";
import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { IoTConnectionErrorDialog } from '@iot/iot_connection_error_dialog';
import { AlertDialog, ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

const PRINT_ACTIONS = Object.freeze({
  OUT_INVOICE: "print_out_invoice",
  OUT_REFUND: "print_out_refund",
  DEBIT_NOTE: "print_debit_note",
  REPRINT: "reprint"
});

function onIoTActionResult(data, notification) {
  if (data.result === true) {
    notification.add(_t("Successfully sent to printer!"));
  } else {
    notification.add(_t("Check if the printer is still connected"), {
      title: _t("Connection to printer failed"),
      type: "danger",
    });
  }
}

function onIoTError(message, notification) {
  notification.add(message, {
    title: "Error de comunicación con la impresora",
    type: "danger",
  });
}

const { xml, useState } = owl;

export class IoTFiscalMachineComponent extends Component {
  setup() {
    super.setup();
    const device = this.props.record.data
    this.orm = useService("orm")
    this.dialog = useService('dialog');
    this.notification = useService('notification');

    this.device = new DeviceController(
      this.env.services.iot_longpolling,
      { iot_ip: device.iot_ip, identifier: device.identifier }
    );


    this.button_names = {
      [PRINT_ACTIONS.OUT_INVOICE]: _t("Print Invoice"),
      [PRINT_ACTIONS.OUT_REFUND]: _t("Print Refund"),
      "generate_report_z": _t("Generate Report Z"),
      "generate_report_x": _t("Generate Report X"),
      "get_serial_machine": _t("Get Serial Machine"),
      "status_error": _t("Get Status / Error"),
      "programacion": _t("Programming"),
      "status_1": _t("Get Status 1"),
      "reprint_document": _t("Reprint Document"),
      "reprint_type": _t("Reprint"),
      "reprint_type_date": _t("Reprint Date"),
      "payment_method": _t("Set Payment Method"),
      "test": _t("Test"),
      "command": _t("Send Command"),
      "cancel_open_document": _t("Cancel Open Document"),
      "print_resume_date": _t("Print Resume"),
      "configure_device": _t("Configure Device"),
      [PRINT_ACTIONS.DEBIT_NOTE]: _t("Print Debit Note"),
    }

    this.state = useState({
      action: this[this.props.action] || this.not_function,
      name: this.button_names[this.props.action] || "CLOWN"
    });

  }
  showFailedConnection() {
    this.dialog.add(IoTConnectionErrorDialog, { href: url });
  }
  get iotDevice() {
    return this.device
  }
  /**
   * The server methods behind these buttons (get_command, get_range_*,
   * get_data_to_payment_method, configure_device) read the values stored in
   * the database, not what is typed on screen. Save first so the button uses
   * what the user just typed instead of failing ("The command is empty") or
   * sending the previous value.
   */
  async saveRecord() {
    const saved = await this.props.record.save();
    if (saved === false) {
      throw new Error(_t("The form could not be saved: check the required fields."));
    }
  }
  /*--------------------------------------------------------
   *                       Handlers
   *-------------------------------------------------------*/
  not_function() {
    // Placeholder for undefined actions
  }
  async get_serial_machine() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      const deviceResponse = await this.device_response("get_last_invoice_number", { "me": "you" });
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
      await this.orm.call('iot.device', 'set_serial_machine', [this.props.record.evalContext.active_id, deviceResponse])
      window.location.reload()
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    }
  }

  async payment_method() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      
      await this.saveRecord();
      const device = this.props.record.resId
  
      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/get_data_to_payment_method", {
        model: 'iot.device',
        method: 'get_data_to_payment_method',
        args: [device],
        kwargs: {},
      })

      const deviceResponse = await this.device_response("logger", `PE${request.payment_methods}${request.payment_method_name}`.toUpperCase());
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }


  async status_error() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      const deviceResponse = await this.device_response("status", true);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
      this.notification.add(deviceResponse.message, { type: "info", sticky: true });
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  async print_resume_date() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      await this.saveRecord();
      const device = this.props.record.resId
  
      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/get_range_resume", {
        model: 'iot.device',
        method: 'get_range_resume',
        args: [device],
        kwargs: {},
      })
      const deviceResponse = await this.device_response("print_resume", request);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  async reprint_type_date() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      await this.saveRecord();
      const device = this.props.record.resId
  
      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/get_range_reprint", {
        model: 'iot.device',
        method: 'get_range_reprint',
        args: [device],
        kwargs: {},
      })
      const deviceResponse = await this.device_response("reprint_date", request);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }
  async reprint_type() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      await this.saveRecord();
      const device = this.props.record.resId
  
      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/get_range_reprint", {
        model: 'iot.device',
        method: 'get_range_reprint',
        args: [device],
        kwargs: {},
      })
      const deviceResponse = await this.device_response("reprint_type", request);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 

  }
  async configure_device() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      await this.saveRecord();
      const device = this.props.record.resId

      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/configure_device", {
        model: 'iot.device',
        method: 'configure_device',
        args: [device],
        kwargs: {},
      })
      const deviceResponse = await this.device_response("configure_device", request);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }
  async test() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      const deviceResponse = await this.device_response("test", true);
      console.log(deviceResponse);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    }
  }
  
  async command() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      await this.saveRecord();
      const device = this.props.record.resId
  
      const request = await this.env.services.rpc("web/dataset/call_kw/iot.device/get_command", {
        model: 'iot.device',
        method: 'get_command',
        args: [device],
        kwargs: {},
      })
      const deviceResponse = await this.device_response("logger", request["command"]);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
      this.notification.add(deviceResponse.message, { type: "success" });
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  /**
   * Cancel the fiscal document left open in the printer (command "7").
   *
   * Asks for confirmation first, because the cancellation consumes a fiscal
   * number that Odoo does not register by itself. When the document is
   * cancelled, a note with the counters is posted on the device chatter and
   * a summary dialog reminds the user to register the number manually.
   */
  async cancel_open_document() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    const confirmed = await new Promise((resolve) => {
      this.dialog.add(
        ConfirmationDialog,
        {
          title: _t("Cancel the open fiscal document?"),
          body: _t(
            "Use this only when the printer was left with a document open (for example an invoice cut at the subtotal) and the order was NOT charged twice.\n\n" +
            "The printer will print a 'Factura anulada' voucher and the cancellation CONSUMES a fiscal number. " +
            "That number is NOT registered in Odoo automatically: it must be registered manually as a cancelled document for the sales book. Keep the printed voucher.\n\n" +
            "After cancelling, validate the pending order again: it will get the next fiscal number."
          ),
          confirmLabel: _t("Cancel document"),
          confirm: () => resolve(true),
          cancel: () => resolve(false),
        },
        { onClose: () => resolve(false) }
      );
    });
    if (!confirmed) {
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      const deviceResponse = await this.device_response("cancel_open_document", true);
      if (!deviceResponse.cancelled) {
        if (!deviceResponse.valid) {
          throw new Error(deviceResponse.message || "Error desconocido");
        }
        this.notification.add(deviceResponse.message, { type: "info", sticky: true });
        return
      }

      // "7" reached the printer: leave the trace even if it is still closing.
      await this.orm.call('iot.device', 'log_cancelled_document', [this.props.record.resId, deviceResponse]);
      const data = deviceResponse.data || {};
      this.dialog.add(AlertDialog, {
        title: deviceResponse.valid ? _t("Fiscal document cancelled") : _t("Cancellation sent"),
        body: [
          deviceResponse.message,
          `${_t("Fiscal machine")}: ${data.serial_machine || "-"}`,
          `${_t("Last invoice number")}: ${data.last_invoice_number_before ?? "-"} → ${data.last_invoice_number ?? "-"}`,
          `${_t("Last credit note number")}: ${data.last_credit_note_number_before ?? "-"} → ${data.last_credit_note_number ?? "-"}`,
          "",
          _t("The number used by the cancelled document is NOT registered in Odoo automatically: register it manually as a cancelled document so the sales book has no gap, and keep the printed 'Factura anulada' voucher. This information was saved in the device chatter."),
        ].join("\n"),
      });
      await this.props.record.model.load();
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    }
  }

  async generate_report_z() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }
    
    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });
      
      const request = await this.orm.call('account.move', 'check_report_z', [[], this.device.serial_machine])
  
      if (!request) {
        this.notification.add(_t("Not are invoices to Report Z"), {
          title: _t("Verify invoices with Serial Machine"),
          type: "danger",
        });
        return
      }
  
      this.iotDevice.addListener(({ value }) => {
        this.iotDevice.removeListener();
        this.orm.call('account.move', 'report_z', [[], this.device.serial_machine, value])
      });
      const deviceResponse = await this.device_response("report_z", { "me": "you" });
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  async generate_report_x() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });

      const deviceResponse = await this.device_response("report_x", { "me": "you" });
      console.log("Device response:", deviceResponse);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  async programacion() {
    if (!this.device) {
      this.showFailedConnection()
      return
    }

    try {
      this.notification.add("Comunicando con la impresora, por favor espere...", {
        type: 'warning'
      });

      const deviceResponse = await this.device_response("programacion", { "me": "you" });
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
    } catch (error) {
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    } 
  }

  async print_out_invoice() {
    return await this.print_document(PRINT_ACTIONS.OUT_INVOICE)
  }
  
  async print_out_refund() {
    return await this.print_document(PRINT_ACTIONS.OUT_REFUND)
  }

  async print_debit_note() {
    return await this.print_document(PRINT_ACTIONS.DEBIT_NOTE)
  }

  async reprint_document() {
    return await this.print_document(PRINT_ACTIONS.REPRINT)
  }

  async print_document(print_type) {

    if (!this.device) {
      this.showFailedConnection()
      return
    }

    const check_print_type = `check_${print_type}`

    try {
      
      this.notification.add("Comunicando con la impresora, por favor espere...", {
            type: 'warning'
      });

      const move_id = this.props.record.resId

      const request = await this.call_model_method(
        "account.move", 
        check_print_type,
        [move_id]
      );

      this.device = new DeviceController(
        this.env.services.iot_longpolling,
        { iot_ip: request.iot_ip, identifier: request.identifier }
      );

      const deviceResponse = await this.device_response(print_type, request);
      if (!deviceResponse.valid) {
        throw new Error(deviceResponse.message || "Error desconocido");
      }
      
      if (print_type != "reprint") {

        await this.call_model_method(
          "account.move", 
          print_type,
          [move_id, deviceResponse]
        );
        
        window.location.reload()
      }

    }catch(error){
      console.log("Error", error);
      const message = error?.data?.message || error?.message || "Error de comunicación con el dispositivo IoT.";
      onIoTError(message, this.notification);
    }
  }

  async call_model_method(model, method, args = [], kwargs = {}) {
    const endpoint = `web/dataset/call_kw/${model}/${method}`;
    const response = this.env.services.rpc(endpoint, {
      model,
      method,
      args,
      kwargs,
    });

    return response;
  }

  async device_response(action, data) {
    return new Promise((resolve, reject) => {
      const listener = ({value}) => {
        this.iotDevice.removeListener(listener);
        resolve(value);
      };
  
      this.iotDevice.addListener(listener);
  
      this.iotDevice.action({
        action: action,
        data: data,
      }). then(data => {
        onIoTActionResult(data, this.notification);
      }).catch(reject);
    });
  }

  doWarnFail(url) {
    this.dialog.add(IoTConnectionErrorDialog, { href: url });
  }
}

IoTFiscalMachineComponent.extractProps = ({ attrs }) => {
  return {
    action: attrs.action,
  };
};

IoTFiscalMachineComponent.template = xml
  `<button class="btn btn-primary" t-on-click="state.action">
    <span t-esc="state.name"/>
  </button>`;

const fiscal_component = {
  component: IoTFiscalMachineComponent,
  extractProps: (values) => {
    return values.attrs
  },

};

registry.category("view_widgets").add("iot-mf-button", fiscal_component);

