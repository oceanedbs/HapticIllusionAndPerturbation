#include <Arduino_AdvancedAnalog.h>

AdvancedDAC dacR(A12);   // DAC0 -> canal droit du jack
AdvancedDAC dacL(A13);   // DAC1 -> canal gauche du jack

const uint32_t SAMPLE_RATE = 48000;
const size_t   N_SAMPLES   = 256;
const size_t   N_BUFFERS   = 8;

const int CTRL_PIN = A0;   // LOW = sinus actif

float freq      = 90.0f;   // Hz
float amplitude = 1.0f;   // 0.0–1.0 ; 0.25 ≈ 0.3 V RMS (niveau ligne)
float phase     = 0.0f;

bool running = false;

void readControl() {
  bool active = (digitalRead(CTRL_PIN) == LOW);
  if (active != running) {
    running = active;
    if (!running) phase = 0.0f;   // redémarrage propre
    Serial.println(running ? "Sinus ON" : "Sinus OFF");
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(CTRL_PIN, INPUT_PULLUP);   // repos = HIGH, appui vers GND = LOW
  if (!dacR.begin(AN_RESOLUTION_12, SAMPLE_RATE, N_SAMPLES, N_BUFFERS) ||
      !dacL.begin(AN_RESOLUTION_12, SAMPLE_RATE, N_SAMPLES, N_BUFFERS)) {
    Serial.println("Erreur init DAC");
    while (1);
  }
}

void loop() {
  readControl();

  if (dacR.available() && dacL.available()) {
    SampleBuffer bufR = dacR.dequeue();
    SampleBuffer bufL = dacL.dequeue();
    const float dphi = 2.0f * PI * freq / SAMPLE_RATE;

    for (size_t i = 0; i < bufR.size(); i++) {
      uint16_t v = 2048;   // silence (milieu d'échelle)
      if (running) {
        v = (uint16_t)(2048.0f + 2047.0f * amplitude * sinf(phase));
        phase += dphi;
        if (phase >= 2.0f * PI) phase -= 2.0f * PI;
      }
      bufR[i] = v;
      bufL[i] = v;
    }
    dacR.write(bufR);
    dacL.write(bufL);
  }
}