"""Interface simples para controlar uma valvula conectada a um ESP32 via MQTT.

Dependencia externa:
    pip install paho-mqtt

O ESP32 e este aplicativo devem usar o mesmo broker e os mesmos topicos.
"""

import tkinter as tk
from tkinter import messagebox, ttk
import uuid

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

# Configuracao sincronizada com o firmware do ESP32 (rede UFSC / broker nuvem).
BROKER = "broker.hivemq.com"
PORT = 1883
TOPIC_POSITION = "ufsc/teg/valvula3vias/posicao"  # ESP32 publica um numero de 0 a 100
TOPIC_COMMAND = "ufsc/teg/valvula3vias/comando"   # Aplicativo publica um numero de 0 a 100


class ValveApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Controle da valvula")
        self.geometry("530x430")
        self.resizable(False, False)

        self.connected = False
        self.closing = False
        self.position = tk.DoubleVar(value=0)
        self.command = tk.StringVar()
        self.status = tk.StringVar(value="DESCONECTADO")

        # Gera um client_id unico por sessao para evitar conflitos no broker publico.
        unique_client_id = f"ufsc-teg-valve-ui-{uuid.uuid4().hex[:8]}"

        # callback_api_version evita avisos nas versoes atuais do paho-mqtt.
        self.mqtt_client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=unique_client_id,
        )
        self.mqtt_client.on_connect = self._on_connect
        self.mqtt_client.on_disconnect = self._on_disconnect
        self.mqtt_client.on_message = self._on_message

        self._build_interface()
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _build_interface(self):
        container = ttk.Frame(self, padding=20)
        container.pack(fill="both", expand=True)

        ttk.Label(container, text="CONTROLE DA VÁLVULA", font=("Segoe UI", 18, "bold")).pack()

        connection_frame = ttk.Frame(container)
        connection_frame.pack(fill="x", pady=(20, 15))

        self.connect_button = ttk.Button(
            connection_frame, text="CONECTAR AO ESP32", command=self.connect_mqtt
        )
        self.connect_button.pack(side="left")
        ttk.Label(connection_frame, textvariable=self.status).pack(side="right")

        position_frame = ttk.LabelFrame(container, text="Posicao atual", padding=12)
        position_frame.pack(fill="x", pady=5)

        self.position_label = ttk.Label(
            position_frame, text="0.0%", font=("Segoe UI", 24, "bold")
        )
        self.position_label.pack()
        ttk.Progressbar(
            position_frame, variable=self.position, maximum=100, length=440
        ).pack(pady=(8, 0))

        flow_legend = ttk.Frame(position_frame)
        flow_legend.pack(fill="x", pady=(6, 0))
        ttk.Label(
            flow_legend,
            text="0% — SOMENTE RECIRCULAÇÃO",
        ).pack(side="left")
        ttk.Label(
            flow_legend,
            text="100% — SOMENTE FLUXO DIRETO",
        ).pack(side="right")

        command_frame = ttk.LabelFrame(container, text="NOVA POSIÇÃO (%)", padding=12)
        command_frame.pack(fill="x", pady=(15, 0))

        self.command_entry = ttk.Entry(command_frame, textvariable=self.command, width=12)
        self.command_entry.pack(side="left", padx=(0, 10))
        self.command_entry.bind("<Return>", lambda _event: self.send_command())

        self.send_button = ttk.Button(
            command_frame, text="ENVIAR COMANDO", command=self.send_command, state="disabled"
        )
        self.send_button.pack(side="left")

    def connect_mqtt(self):
        """Inicia a conexao sem bloquear a interface grafica."""
        self.connect_button.config(state="disabled")
        self.status.set("Conectando...")

        try:
            self.mqtt_client.connect_async(BROKER, PORT, keepalive=60)
            self.mqtt_client.loop_start()
        except Exception as error:
            self.connect_button.config(state="normal")
            self.status.set("Falha na conexao")
            messagebox.showerror("Erro MQTT", f"Nao foi possivel conectar:\n{error}")

    def _on_connect(self, client, _userdata, _flags, reason_code, _properties):
        if self.closing:
            return

        if reason_code == 0:
            client.subscribe(TOPIC_POSITION)
            self.after(0, self._show_connected)
        else:
            self.after(0, self._show_connection_error, str(reason_code))

    def _show_connected(self):
        self.connected = True
        self.status.set("CONECTADO")
        self.connect_button.config(text="Conectado", state="disabled")
        self.send_button.config(state="normal")

    def _show_connection_error(self, reason):
        self.connected = False
        self.status.set("FALHA NA CONEXÃO")
        self.connect_button.config(state="normal")
        messagebox.showerror("Erro MQTT", f"Broker recusou a conexao: {reason}")

    def _on_disconnect(self, _client, _userdata, _flags, _reason_code, _properties):
        if not self.closing:
            self.after(0, self._show_disconnected)

    def _show_disconnected(self):
        self.connected = False
        self.status.set("Desconectado")
        self.connect_button.config(text="Conectar ao ESP32", state="normal")
        self.send_button.config(state="disabled")

    def _on_message(self, _client, _userdata, message):
        """Recebe a posicao publicada pelo ESP32."""
        if self.closing:
            return

        try:
            value = float(message.payload.decode("utf-8"))
            if 0 <= value <= 100:
                # Callbacks MQTT rodam em outra thread; o Tkinter deve ser
                # atualizado pela thread principal usando after().
                self.after(0, self._update_position, value)
        except (UnicodeDecodeError, ValueError):
            print(f"Mensagem invalida em {message.topic}: {message.payload!r}")

    def _update_position(self, value):
        self.position.set(value)
        self.position_label.config(text=f"{value:.1f}%")

    def send_command(self):
        if not self.connected:
            messagebox.showwarning("Sem conexao", "Conecte-se ao broker MQTT primeiro.")
            return

        try:
            value = float(self.command.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("Valor invalido", "Digite uma porcentagem entre 0 e 100.")
            return

        if not 0 <= value <= 100:
            messagebox.showerror("Valor invalido", "A porcentagem deve estar entre 0 e 100.")
            return

        result = self.mqtt_client.publish(TOPIC_COMMAND, f"{value:g}", qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            messagebox.showerror("Erro MQTT", "Nao foi possivel enviar o comando.")
            return

        self.command.set("")

    def _close(self):
        if self.closing:
            return

        self.closing = True

        # Impede callbacks da thread MQTT de acessarem widgets destruidos.
        self.mqtt_client.on_connect = None
        self.mqtt_client.on_disconnect = None
        self.mqtt_client.on_message = None

        if self.mqtt_client.is_connected():
            self.mqtt_client.disconnect()
        self.mqtt_client.loop_stop()
        self.destroy()


if __name__ == "__main__":
    ValveApp().mainloop()