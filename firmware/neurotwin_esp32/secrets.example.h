#pragma once
/**
 * firmware/neurotwin_esp32/secrets.example.h
 * ------------------------------------------
 * Copy this file to `secrets.h` in the same folder before compiling/flashing.
 * `secrets.h` is git-ignored so credentials and device keys are never
 * committed.
 */

#define WIFI_SSID "NeuroTwin"
#define WIFI_PASS "neuro12345"
#define SERVER_IP "192.168.137.1"
#define SERVER_PORT 8000
#define PATIENT_ID "PAT-004"
#define DEVICE_KEY "CHANGE_ME_MATCH_NEUROTWIN_DEVICE_KEY_ENV"
