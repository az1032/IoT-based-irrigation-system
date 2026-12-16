**English** | [Türkçe](README.tr.md)

# IoT Sulama — Smart Well Irrigation & Remote Management System

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/Desktop%20GUI-PyQt6-41CD52?logo=qt&logoColor=white)](https://riverbankcomputing.com/software/pyqt/)
[![Database](https://img.shields.io/badge/Database-SQLite3-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Hardware](https://img.shields.io/badge/Hardware-ESP32-E7352C?logo=espressif&logoColor=white)](https://www.espressif.com/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

An end-to-end smart well irrigation automation system featuring ESP32 hardware control, a lightweight Python standard-library web/API server (~15 MB RAM), a browser/PWA control dashboard, an **Nginx + Fail2Ban + Automatic Dynamic IP Whitelist security infrastructure**, and a **PyQt6 Desktop Management Application**.

---

## Architecture Overview

```mermaid
flowchart LR
    Web["Web / Mobile PWA\n(index / login / dashboard)"] -->|"HTTPS + Session Token + SSE"| Nginx["Nginx Reverse Proxy\n(DDoS Limit + IP Whitelist)"]
    Admin["PyQt6 Desktop Panel\n(System Tray + Auto-Whitelist)"] -->|"1) On IP Change: POST /api/whitelist/sync\n(X-Whitelist-Token)"| Nginx
    Admin -->|"2) Admin Requests: /api/admin/*\n(X-Admin-Key + Whitelist IP Only)"| Nginx
    ESP["ESP32 Well Unit\n(Wi-Fi / 4G + Relay + Failsafe)"] -->|"POST /api/esp32/heartbeat"| Nginx
    Nginx --> Server["server.py\n(HTTP/SSE API + Scheduler + Fail2Ban/SSH)"]
    Server --> DB[("SQLite Database\n(auto-created on first run)")]
```

---

## Key Features

### 1. Smart Irrigation Web Panel & ESP32 Control
- **Zero External Server Dependencies:** The server side (`server.py`, `database.py`, `sms_service.py`) uses only Python standard libraries.
- **Real-Time Status Streaming (SSE):** Well pump state, remaining timer countdown, mains voltage, drawn current, signal strength, and water level stream live to the browser; when hardware is disconnected, it can be tested using the built-in **Virtual Simulator**.
- **Hardware Failsafe (`esp32_firmware.ino`):** If server connectivity is lost for more than 60 seconds or the scheduled timer expires, the ESP32 safely shuts down the motor using its local countdown timer.

### 2. Security & Automatic Dynamic IP Whitelist (Auto-Whitelist)
- **Dynamic IP Tracking:** While running in the background (`System Tray`), the desktop application detects external IP changes or internet disconnects and atomically updates Nginx `/etc/nginx/snippets/admin-whitelist.conf` and the Fail2Ban `ignoreip` list via `/api/whitelist/sync` (removes the old dynamic IP and adds the new one).
- **Permanent Fail2Ban & Timestamped Monitoring:** During `deploy/setup_ubuntu.sh` setup, `sshd` and `nginx-limit-req` violations are banned permanently (`bantime = -1`); the desktop panel displays active/permanent and expired bans with ban and expiration timestamps formatted in Turkey time (`UTC+3`).
- **SSH & Web Login Logs:** Server SSH sessions (`who` / `journalctl` / `auth.log`) and web sessions are listed with time/IP/device details; current and past administrator IPs are labeled `(Yonetici)`.
- **Authentication:** `PBKDF2-HMAC-SHA256` password hashing, constant-time (`hmac.compare_digest`) key verification, single-use Account Recovery Key, and brute-force lockouts.

### 3. PyQt6 Desktop Management Application (`iotsulama_admin.py`)
- System overview, user creation without SMS verification / password reset / recovery code regeneration, product/inventory/critical stock and stock ledger, incoming site-survey requests, security & ban management, login logs, and connection settings.

---

## Directory Structure

```text
├── deploy/
│   ├── setup_ubuntu.sh           # Single-command Ubuntu/Debian VPS setup script
│   ├── nginx-site.conf.example   # Nginx reverse proxy & IP whitelist template
│   ├── ddos-limits.conf          # L7 rate-limit and connection limit rules
│   └── iotsulama.service.example # Systemd service template
├── public/                       # Landing page, login, control dashboard, and PWA assets
├── server.py                     # Main HTTP/REST + SSE + Admin & Security API server
├── database.py                   # SQLite database and authentication/security layer
├── sms_service.py                # OTP and optional Netgsm SMS module
├── iotsulama_admin.py            # PyQt6 Desktop Management Application
├── esp32_firmware.ino            # ESP32 well control firmware
├── admin_config.example.json     # Sample desktop panel configuration file
├── .env.example                  # Sample server environment variables
├── requirements.txt              # Desktop application Python dependencies (PyQt6, requests)
├── start.bat                     # Windows local server launcher
└── IoTSulamaPanel.bat            # Windows desktop management panel launcher
```

---

## Installation & Running

### Option A — Running Locally (Windows / Linux)

```bash
# 1) On first run, generate the database and random security keys:
python server.py --show-keys

# 2) Start the server (default: http://localhost:8080):
python server.py
```
*(On Windows, you can also use `start.bat` directly.)*

### Option B — Ubuntu / Debian VPS Deployment

```bash
git clone <REPO_URL>
cd <REPO_KLASORU>
sudo bash deploy/setup_ubuntu.sh alanadiniz.com
```
*(If you do not have a domain name, run `sudo bash deploy/setup_ubuntu.sh` to deploy over IP.)*

You can view the generated `admin_api_key` (`agro_adm_...`) and `whitelist_sync_token` (`agro_wl_...`) values on the server at any time:

```bash
python3 /opt/iotsulama/server.py --show-keys
python3 /opt/iotsulama/server.py --rotate-keys
```

### Running the Desktop Management Panel

```bash
pip install -r requirements.txt
python iotsulama_admin.py
```
On first launch, if `admin_config.json` does not exist yet, the panel automatically opens the **Settings** tab. Enter the server URL and the keys obtained from `--show-keys`, then click **Save Settings**.

---

## ESP32 Hardware Setup & Wiring Draft

This section is a reference draft for developers connecting the `kuyu-sulama-sistemi` software to a physical **ESP32** development board and a field/well electrical panel. The firmware source is in [`esp32_firmware.ino`](esp32_firmware.ino).

### 1. Required Basic Hardware

- **ESP32 Development Board** (e.g., ESP32-WROOM-32 DevKit v1)
- **5V / 1-Channel (or multi-channel) Optocoupler Relay Module** (to isolate the ESP32 3.3V GPIO output)
- **Well Pump Contactor & Thermal Overload Relay** (never connect a 220V single-phase or 380V three-phase motor load directly to the ESP32 relay; the relay must only drive the contactor coil)
- **5V DC Power Supply / Adapter** (to power the ESP32 Vin/USB and the relay module)
- **Internet Connectivity** (field Wi-Fi network, GSM/4G router, or an industrial modem with an external antenna)

### 2. Pinout & Wiring Diagram

The default GPIO pins defined inside [`esp32_firmware.ino`](esp32_firmware.ino) are listed below:

| Component | ESP32 Pin | Description |
| --- | --- | --- |
| Relay Signal (`RELAY_PIN`) | `GPIO 23` | Pump control signal (`HIGH`: On, `LOW`: Off; inverse logic may be required depending on your relay module) |
| Status LED (`LED_STATUS_PIN`) | `GPIO 2` | Onboard blue LED (lights up when the pump is active) |
| Relay Power (`VCC` / `GND`) | `5V (Vin)` / `GND` | Common ground (`GND`) must be shared |

```mermaid
flowchart LR
    ESP["ESP32 DevKit (GPIO 23 / GPIO 2 / GND)"] -->|"3.3V Signal + GND"| RELAY["Optocoupler Relay Module (5V)"]
    RELAY -->|"Dry Contact (COM / NO)"| CONT["220V/380V Contactor Coil"]
    CONT -->|"Power Line + Thermal Protection"| PUMP["Well Pump Motor"]
    ESP <-->|"HTTP POST /api/esp32/heartbeat (5s)"| SRV["Server (server.py)"]
```

> [!CAUTION]
> **High Voltage & Electrical Safety:** Submersible pumps draw high current (220V/380V). The small relay module on the ESP32 must **never drive the pump motor directly**. The relay output must only switch the contactor coil (A1-A2) inside the electrical cabinet, and the cabinet must include a circuit breaker, residual-current device (RCD), and thermal overload protection.

### 3. Flashing Firmware via Arduino IDE

1. Install the **ESP32 Board Manager** package (Espressif Systems) in Arduino IDE.
2. Verify the required libraries via Library Manager:
   - `WiFi.h` and `HTTPClient.h` (included with the ESP32 Arduino core)
   - `ArduinoJson` (Benoit Blanchon - v6/v7 compatible)
3. Open [`esp32_firmware.ino`](esp32_firmware.ino) and update the network and server settings for your environment:

```cpp
const char* WIFI_SSID     = "EV_VEYA_TARLA_WIFI_ADI";
const char* WIFI_PASSWORD = "WIFI_SIFRESI";
const char* SERVER_URL    = "http://SUNUCU_IP_ADRESINIZ/api/esp32/heartbeat";
```

4. Select `ESP32 Dev Module` as the board along with the correct `COM` port, then upload the sketch.
5. Open the Serial Monitor at **`115200` baud** to monitor Wi-Fi connectivity and server responses.

### 4. Server Communication Protocol & Failsafe

Every **5 seconds** (`ILETISIM_ARALIGI = 5000`), the ESP32 sends a `POST /api/esp32/heartbeat` request to the server:

**ESP32 -> Server (Request Body):**
```json
{
  "kuyu_id": 1,
  "sinyal_gucu": 85,
  "voltaj": 227,
  "akim": 14.6
}
```

**Server -> ESP32 (HTTP 200 Response):**
```json
{
  "pompa_acik": true,
  "kalan_saniye": 1800
}
```

- **60-Second Auto-Shutdown (Failsafe):** If the server cannot be reached for 60 seconds (`60000 ms`) due to an internet or server outage, the ESP32 automatically pulls the local relay to `LOW` and stops the pump for safety.
- **Multi-Well Setup:** For each well device, match the `"kuyu_id"` value sent in `esp32_firmware.ino` (e.g., `1`, `2`, `3`) with the corresponding well record in the database.

### 5. Rural / Field Connectivity Options (Draft Notes)

- **Short-Range Wi-Fi:** If the cabinet is within range of a house, warehouse, or existing router, the ESP32 can connect directly over Wi-Fi.
- **Low-Signal Fields (Cabinet-Mounted 4G Router):** In areas with weak cellular reception, using a **4G/LTE industrial router with an external SMA antenna connector** mounted inside the cabinet is recommended to reduce ESP32 pin overhead and external module complexity. Routing a high-gain external antenna outside the cabinet door improves reception, and the ESP32 connects to the router's Wi-Fi network.
- **Multi-Well / Wide Area (LoRa Expansion):** When multiple distant wells need to be managed through a single internet-connected gateway station, a 433 MHz LoRa (e.g., SX1278 / E32 series) bridge can be added to secondary wells in future stages.

---

## Security Notice

- `admin_config.json`, `.env`, `*.db`, `*.db-wal`, and `*.db-shm` are excluded via `.gitignore`.
- Never commit your API keys, server IPs/passwords, or database files to public repositories.

## License

This project is licensed under the [MIT License](LICENSE).
