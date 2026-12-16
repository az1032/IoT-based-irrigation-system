[English](README.md) | **Türkçe**

# IoT Sulama — Akıllı Kuyu Otomasyonu & Uzaktan Yönetim Sistemi

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/Desktop%20GUI-PyQt6-41CD52?logo=qt&logoColor=white)](https://riverbankcomputing.com/software/pyqt/)
[![Database](https://img.shields.io/badge/Database-SQLite3-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Hardware](https://img.shields.io/badge/Hardware-ESP32-E7352C?logo=espressif&logoColor=white)](https://www.espressif.com/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

ESP32 donanım kontrolü, Python standart kütüphaneli hafif web/API sunucusu (~15 MB RAM), tarayıcı/PWA kontrol paneli, **Nginx + Fail2Ban + Otomatik Dinamik IP Beyaz Listeli güvenlik altyapısı** ve **PyQt6 Masaüstü Yönetim Uygulaması** içeren uçtan uca akıllı kuyu sulama otomasyon sistemi.

---

## Mimari Genel Bakış

```mermaid
flowchart LR
    Web["Web / Mobil PWA\n(index / login / dashboard)"] -->|"HTTPS + Oturum Token + SSE"| Nginx["Nginx Reverse Proxy\n(DDoS Limit + IP Whitelist)"]
    Admin["PyQt6 Masaüstü Paneli\n(Sistem Tepsisi + Oto-Whitelist)"] -->|"1) IP Değişince: POST /api/whitelist/sync\n(X-Whitelist-Token)"| Nginx
    Admin -->|"2) Yönetim İstekleri: /api/admin/*\n(X-Admin-Key + Sadece Whitelist IP)"| Nginx
    ESP["ESP32 Kuyu Ünitesi\n(Wi-Fi / 4G + Röle + Failsafe)"] -->|"POST /api/esp32/heartbeat"| Nginx
    Nginx --> Server["server.py\n(HTTP/SSE API + Zamanlayıcı + Fail2Ban/SSH)"]
    Server --> DB[("SQLite Veritabanı\n(ilk kurulumda otomatik oluşur)")]
```

---

## Temel Özellikler

### 1. Akıllı Sulama Web Paneli & ESP32 Kontrolü
- **Sıfır Harici Sunucu Bağımlılığı:** Sunucu tarafı (`server.py`, `database.py`, `sms_service.py`) yalnızca Python standart kütüphanelerini kullanır.
- **Anlık Durum Yayını (SSE):** Kuyu pompa durumu, kalan süre sayacı, şebeke voltajı, çekilen akım, sinyal gücü ve su seviyesi tarayıcıya anlık akar; donanım bağlı değilken dahili **Sanal Simülatör** ile test edilebilir.
- **Donanım Failsafe (`esp32_firmware.ino`):** Sunucu bağlantısı 60 saniyeden uzun süre kesilirse veya planlanan süre biterse ESP32 yerel saat sayacıyla motoru emniyetli kapatır.

### 2. Güvenlik & Otomatik Dinamik IP Beyaz Listesi (Auto-Whitelist)
- **Dinamik IP Takibi:** Masaüstü uygulaması arka planda (`Sistem Tepsisi`) açıkken dış IP değişimini veya internet kesintisini yakalayıp `/api/whitelist/sync` üzerinden Nginx `/etc/nginx/snippets/admin-whitelist.conf` ve Fail2Ban `ignoreip` listesini atomik olarak günceller (eski dinamik IP'yi siler, yenisini ekler).
- **Kalıcı Fail2Ban & Zaman Damgalı İzleme:** `deploy/setup_ubuntu.sh` kurulumunda `sshd` ve `nginx-limit-req` ihlalleri kalıcı (`bantime = -1`) banlanır; masaüstü panelinde aktif/kalıcı ve süresi dolmuş banların Türkiye saatine (`UTC+3`) göre banlanma ve bitiş saatleri görüntülenir.
- **SSH & Web Giriş Kayıtları:** Sunucu SSH oturumları (`who` / `journalctl` / `auth.log`) ve web oturumları saat/IP/cihaz bilgileriyle listelenir; yöneticiye ait güncel ve geçmiş IP'ler `(Yonetici)` olarak işaretlenir.
- **Kimlik Doğrulama:** `PBKDF2-HMAC-SHA256` parola özetleme, sabit süreli (`hmac.compare_digest`) anahtar doğrulama, tek kullanımlık Hesap Kurtarma Anahtarı ve brute-force kilitleri.

### 3. PyQt6 Masaüstü Yönetim Uygulaması (`iotsulama_admin.py`)
- Sistem genel bakışı, SMS onaysız kullanıcı ekleme/şifre sıfırlama/kurtarma kodu yenileme, ürün/envanter/kritik stok ve stok hareket defteri, gelen keşif talepleri, güvenlik & ban yönetimi, giriş kayıtları ve bağlantı ayarları.

---

## Klasör Yapısı

```text
├── deploy/
│   ├── setup_ubuntu.sh           # Ubuntu/Debian VPS tek komutla kurulum betiği
│   ├── nginx-site.conf.example   # Nginx reverse proxy & IP beyaz liste şablonu
│   ├── ddos-limits.conf          # L7 rate-limit ve bağlantı sınırı kuralları
│   └── iotsulama.service.example # Systemd servis şablonu
├── public/                       # Tanıtım sayfası, giriş, kontrol paneli ve PWA dosyaları
├── server.py                     # Ana HTTP/REST + SSE + Yönetici & Güvenlik API sunucusu
├── database.py                   # SQLite veritabanı ve kimlik/güvenlik katmanı
├── sms_service.py                # OTP ve opsiyonel Netgsm SMS modülü
├── iotsulama_admin.py            # PyQt6 Masaüstü Yönetim Uygulaması
├── esp32_firmware.ino            # ESP32 kuyu kontrol yazılımı
├── admin_config.example.json     # Masaüstü paneli örnek ayar dosyası
├── .env.example                  # Sunucu ortam değişkenleri örneği
├── requirements.txt              # Masaüstü uygulaması Python bağımlılıkları (PyQt6, requests)
├── start.bat                     # Windows yerel sunucu başlatıcı
└── IoTSulamaPanel.bat            # Windows masaüstü yönetim paneli başlatıcı
```

---

## Kurulum & Çalıştırma

### Seçenek A — Yerel Bilgisayarda (Windows / Linux) Çalıştırma

```bash
# 1) İlk çalıştırmada veritabanını ve rastgele güvenlik anahtarlarını üretin:
python server.py --show-keys

# 2) Sunucuyu başlatın (varsayılan: http://localhost:8080):
python server.py
```
*(Windows'ta doğrudan `start.bat` dosyasını da kullanabilirsiniz.)*

### Seçenek B — Ubuntu / Debian VPS Kurulumu

```bash
git clone <REPO_URL>
cd <REPO_KLASORU>
sudo bash deploy/setup_ubuntu.sh alanadiniz.com
```
*(Alan adınız yoksa sadece `sudo bash deploy/setup_ubuntu.sh` yazarak IP üzerinden kurabilirsiniz.)*

Kurulum sonunda üretilen `admin_api_key` (`agro_adm_...`) ve `whitelist_sync_token` (`agro_wl_...`) değerlerini istediğiniz zaman sunucuda yeniden görüntüleyebilirsiniz:

```bash
python3 /opt/iotsulama/server.py --show-keys
python3 /opt/iotsulama/server.py --rotate-keys
```

### Masaüstü Yönetim Panelini Çalıştırma

```bash
pip install -r requirements.txt
python iotsulama_admin.py
```
İlk açılışta `admin_config.json` henüz yoksa panel otomatik olarak **Ayarlar** sekmesini açar. Buraya sunucu adresini ve `--show-keys` çıktısından aldığınız anahtarları girip **Ayarları Kaydet** demeniz yeterlidir.

---

## ESP32 Donanım Kurulumu ve Bağlantı Taslağı

Bu bölüm, `kuyu-sulama-sistemi` yazılımını fiziksel bir **ESP32** geliştirme kartına ve tarla/kuyu panosuna bağlamak isteyen geliştiriciler için referans taslaktır. Donanım kodu [`esp32_firmware.ino`](esp32_firmware.ino) dosyasındadır.

### 1. Gerekli Temel Donanımlar

- **ESP32 Geliştirme Kartı** (ör. ESP32-WROOM-32 DevKit v1)
- **5V / 1 Kanal (veya çok kanallı) Optokuplörlü Röle Modülü** (ESP32 3.3V GPIO çıkışını izole etmek için)
- **Kuyu Pompası Kontaktörü ve Termik Röle** (220V monofaze veya 380V trifaze motor yükünü doğrudan ESP32 rölesine bağlamayın; röle yalnızca kontaktör bobinini tetiklemelidir)
- **5V DC Güç Kaynağı / Adaptör** (ESP32 Vin/USB beslemesi ve röle modülü için)
- **İnternet Erişimi** (Tarla Wi-Fi ağı, GSM/4G router veya harici antenli endüstriyel modem)

### 2. Pin Bağlantı Şeması

[`esp32_firmware.ino`](esp32_firmware.ino) içinde tanımlanan varsayılan GPIO pinleri aşağıdadır:

| Bileşen | ESP32 Pini | Açıklama |
| --- | --- | --- |
| Röle Sinyal (`RELAY_PIN`) | `GPIO 23` | Pompa kontrol sinyali (`HIGH`: Açık, `LOW`: Kapalı; kullandığınız röle modülüne göre ters mantık gerekebilir) |
| Durum LED (`LED_STATUS_PIN`) | `GPIO 2` | Kart üzerindeki mavi LED (pompa aktifken yanar) |
| Röle Besleme (`VCC` / `GND`) | `5V (Vin)` / `GND` | Ortak toprak (`GND`) bağlantısı yapılmalıdır |

```mermaid
flowchart LR
    ESP["ESP32 DevKit (GPIO 23 / GPIO 2 / GND)"] -->|"3.3V Sinyal + GND"| RELAY["Optokuplörlü Röle Modülü (5V)"]
    RELAY -->|"Kuru Kontak (COM / NO)"| CONT["220V/380V Kontaktör Bobini"]
    CONT -->|"Güç Hattı + Termik Koruma"| PUMP["Kuyu Pompası Motoru"]
    ESP <-->|"HTTP POST /api/esp32/heartbeat (5 sn)"| SRV["Sunucu (server.py)"]
```

> [!CAUTION]
> **Yüksek Gerilim ve İş Güvenliği:** Dalgıç pompalar yüksek akım (220V/380V) çeker. ESP32 üzerindeki küçük röle modülü **asla doğrudan pompa motorunu sürmemelidir**. Röle çıkışı yalnızca pano içindeki kontaktör bobinini (A1-A2) anahtarlamalı, panoda sigorta, kaçak akım rölesi ve termik koruma bulunmalıdır.

### 3. Arduino IDE ile Yazılım Yükleme

1. Arduino IDE içine **ESP32 Board Manager** paketini (Espressif Systems) kurun.
2. Gerekli kütüphaneleri Kütüphane Yöneticisi üzerinden doğrulayın:
   - `WiFi.h` ve `HTTPClient.h` (ESP32 çekirdeği ile dahili gelir)
   - `ArduinoJson` (Benoit Blanchon - v6/v7 uyumlu)
3. [`esp32_firmware.ino`](esp32_firmware.ino) dosyasını açıp ağ ve sunucu ayarlarını kendi ortamınıza göre düzenleyin:

```cpp
const char* WIFI_SSID     = "EV_VEYA_TARLA_WIFI_ADI";
const char* WIFI_PASSWORD = "WIFI_SIFRESI";
const char* SERVER_URL    = "http://SUNUCU_IP_ADRESINIZ/api/esp32/heartbeat";
```

4. Kart olarak `ESP32 Dev Module` ve doğru `COM` portunu seçip kodu yükleyin.
5. Seri Port Monitörünü **`115200` baud** hızında açarak Wi-Fi bağlantısını ve sunucu yanıtlarını izleyin.

### 4. Sunucu İletişim Protokolü ve Failsafe (Güvenlik Kesmesi)

ESP32 her **5 saniyede bir** (`ILETISIM_ARALIGI = 5000`) sunucuya `POST /api/esp32/heartbeat` isteği gönderir:

**ESP32 -> Sunucu (İstek Gövdesi):**
```json
{
  "kuyu_id": 1,
  "sinyal_gucu": 85,
  "voltaj": 227,
  "akim": 14.6
}
```

**Sunucu -> ESP32 (HTTP 200 Yanıtı):**
```json
{
  "pompa_acik": true,
  "kalan_saniye": 1800
}
```

- **60 Saniye Otomatik Kapatma (Failsafe):** Sunucuya 60 saniye (`60000 ms`) boyunca erişilemezse (internet kopması veya sunucu kesintisi durumunda), ESP32 yerel röleyi güvenlik amacıyla otomatik olarak `LOW` konumuna çeker ve pompayı durdurur.
- **Çoklu Kuyu Kullanımı:** Her kuyu cihazı için `esp32_firmware.ino` içinde gönderilen `"kuyu_id"` değerini (ör. `1`, `2`, `3`) veritabanındaki ilgili kuyu kaydıyla eşleştirmeniz gerekir.

### 5. Kırsal / Tarla Bağlantı Seçenekleri (Taslak Notları)

- **Yakın Mesafe Wi-Fi:** Pano ev, depo veya mevcut modem kapsama alanındaysa doğrudan Wi-Fi üzerinden bağlanabilir.
- **Zayıf Çekimli Tarlalar (Pano İçi 4G Router):** Mobil şebekenin zayıf olduğu alanlarda ESP32 pin maliyetini ve harici modül karmaşıklığını azaltmak için pano içine yerleştirilebilen, **harici SMA anten girişli 4G/LTE endüstriyel router** kullanılması önerilir. Harici yüksek kazançlı anten pano kapağının dışına çıkarılarak çekim gücü artırılır, ESP32 bu modemin Wi-Fi ağına bağlanır.
- **Çoklu Kuyu / Geniş Alan (LoRa Genişletme):** Birbirinden uzak birden fazla kuyu tek bir internete bağlı ana istasyon üzerinden yönetilecekse, ilerleyen aşamalarda alt kuyularda 433 MHz LoRa (ör. SX1278 / E32 serisi) köprüsü eklenebilir.

---

## Güvenlik Notu

- `admin_config.json`, `.env`, `*.db`, `*.db-wal`, `*.db-shm` dosyaları `.gitignore` ile hariç tutulmuştur.
- Kendi API anahtarlarınızı, sunucu IP/şifrelerinizi ve veritabanınızı asla herkese açık depolara yüklemeyin.

## Lisans

Bu proje [MIT Lisansı](LICENSE) altında sunulmaktadır.
