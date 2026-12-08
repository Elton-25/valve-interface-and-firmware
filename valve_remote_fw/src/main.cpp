#include <Arduino.h>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <Wire.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <Adafruit_MCP4725.h>
#include "esp_wpa2.h"
#include "secrets.h"

// Preencha suas credenciais do idUFSC antes de gravar o firmware.
constexpr char WIFI_SSID[]    = "eduroam";
constexpr char EAP_IDENTITY[] = "elton.ferraz@ufsc.br"; // Inclua o @ufsc.br
constexpr char EAP_PASSWORD[] = "Gabrielt0n-ufsc";

// Broker publico para contornar o isolamento de clientes da rede UFSC
constexpr char MQTT_BROKER[] = "broker.hivemq.com";
constexpr uint16_t MQTT_PORT = 1883;

// Identificadores exclusivos para evitar colisoes no broker compartilhado
constexpr char MQTT_CLIENT_ID[] = "ufsc-teg-3way-valve-esp32-01";
constexpr char TOPIC_COMMAND[]  = "ufsc/teg/valvula3vias/comando";
constexpr char TOPIC_POSITION[] = "ufsc/teg/valvula3vias/posicao";
constexpr char TOPIC_STATUS[]   = "ufsc/teg/valvula3vias/status";

constexpr int SDA_PIN = 22;
constexpr int SCL_PIN = 21;
constexpr uint8_t DAC_ADDRESS = 0x60;
constexpr float DAC_VOLTAGE = 3.3F;
constexpr unsigned long WIFI_RETRY_INTERVAL_MS = 10000;
constexpr unsigned long MQTT_RETRY_INTERVAL_MS = 5000;

Adafruit_MCP4725 dac;
WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);

float commandedPosition = 0.0F;
unsigned long lastWifiAttempt = 0;
unsigned long lastMqttAttempt = 0;

void publishPosition(bool retained = true) {
  char payload[16];
  snprintf(payload, sizeof(payload), "%.1f", commandedPosition);
  mqttClient.publish(TOPIC_POSITION, payload, retained);
}

void setPosition(float position) {
  commandedPosition = constrain(position, 0.0F, 100.0F);
  // Logica eletrica da valvula original:
  // codigo/posicao 0 -> 3,3 V (fecha B)
  // codigo/posicao 100 -> 0 V (fecha A)
  const float outputPercent = 100.0F - commandedPosition;
  const float voltage = outputPercent * DAC_VOLTAGE / 100.0F;
  const uint16_t dacValue = static_cast<uint16_t>(
      lroundf(outputPercent * 4095.0F / 100.0F));

  dac.setVoltage(dacValue, false);

  Serial.printf("Posicao comandada: %.1f %% | Tensao: %.3f V | DAC: %u\n",
                commandedPosition, voltage, dacValue);

  if (mqttClient.connected()) {
    publishPosition();
  }
}

bool parsePosition(const byte *payload, unsigned int length, float &position) {
  if (length == 0 || length >= 16) {
    return false;
  }

  char text[16];
  memcpy(text, payload, length);
  text[length] = '\0';

  char *end = nullptr;
  position = strtof(text, &end);
  while (end != nullptr && isspace(static_cast<unsigned char>(*end))) {
    ++end;
  }

  return end != text && end != nullptr && *end == '\0' &&
         isfinite(position) && position >= 0.0F && position <= 100.0F;
}

void onMqttMessage(char *topic, byte *payload, unsigned int length) {
  if (strcmp(topic, TOPIC_COMMAND) != 0) {
    return;
  }

  float position;
  if (!parsePosition(payload, length, position)) {
    Serial.println("Comando MQTT invalido; esperado valor entre 0 e 100.");
    return;
  }

  setPosition(position);
}

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  const unsigned long now = millis();
  if (lastWifiAttempt != 0 && now - lastWifiAttempt < WIFI_RETRY_INTERVAL_MS) {
    return;
  }

  lastWifiAttempt = now;
  Serial.printf("Conectando ao Wi-Fi %s (WPA2-Enterprise)...\n", WIFI_SSID);

  WiFi.disconnect(true);
  WiFi.mode(WIFI_STA);

  esp_wifi_sta_wpa2_ent_set_identity((uint8_t *)EAP_IDENTITY, strlen(EAP_IDENTITY));
  esp_wifi_sta_wpa2_ent_set_username((uint8_t *)EAP_IDENTITY, strlen(EAP_IDENTITY));
  esp_wifi_sta_wpa2_ent_set_password((uint8_t *)EAP_PASSWORD, strlen(EAP_PASSWORD));
  esp_wifi_sta_wpa2_ent_enable();

  WiFi.begin(WIFI_SSID);
}

void connectMqtt() {
  if (WiFi.status() != WL_CONNECTED || mqttClient.connected()) {
    return;
  }

  const unsigned long now = millis();
  if (lastMqttAttempt != 0 && now - lastMqttAttempt < MQTT_RETRY_INTERVAL_MS) {
    return;
  }

  lastMqttAttempt = now;
  Serial.print("Wi-Fi IP: ");
  Serial.println(WiFi.localIP());
  Serial.printf("Conectando ao broker MQTT %s:%u...\n", MQTT_BROKER, MQTT_PORT);

  if (mqttClient.connect(MQTT_CLIENT_ID, TOPIC_STATUS, 1, true, "offline")) {
    Serial.println("MQTT conectado.");
    mqttClient.publish(TOPIC_STATUS, "online", true);
    mqttClient.subscribe(TOPIC_COMMAND, 1);
    publishPosition();
  } else {
    Serial.printf("Falha MQTT, codigo %d.\n", mqttClient.state());
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);

  Wire.begin(SDA_PIN, SCL_PIN);
  if (!dac.begin(DAC_ADDRESS)) {
    Serial.println("Erro: MCP4725 nao encontrado no endereco 0x60.");
    while (true) {
      delay(1000);
    }
  }

  // Mantem o estado inicial usado pelo firmware original: 3,3 V.
  setPosition(0.0F);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
  mqttClient.setCallback(onMqttMessage);
  mqttClient.setBufferSize(128);
  connectWifi();
}

void loop() {
  connectWifi();
  connectMqtt();

  if (mqttClient.connected()) {
    mqttClient.loop();
  }

  delay(10);
}