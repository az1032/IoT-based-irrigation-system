/*
 * AKILLI KUYU SULAMA SISTEMI - ESP32 YAZILIMI
 * 
 * Özellikler:
 * - Wi-Fi üzerinden sunucuya HTTP Heartbeat gönderir
 * - Röleyi (Kontaktörü) güvenle çeker/bırakır
 * - Donanım Failsafe Koruması: İnternet kopsa dahi yerel saat sayacıyla motoru kapatır
 */

#include <WiFi.h>
#include <HTTPClient.h>

// --- AĞ VE SUNUCU AYARLARI ---
const char* WIFI_SSID     = "EV_VEYA_TARLA_WIFI_ADI";
const char* WIFI_PASSWORD = "WIFI_SIFRESI";

// Sunucunuzun IP adresi veya alan adiniz (Ornek: "http://192.168.1.50:8080/api/esp32/heartbeat" veya "http://SUNUCU_IP_ADRESINIZ/api/esp32/heartbeat")
const char* SERVER_URL    = "http://SUNUCU_IP_ADRESINIZ/api/esp32/heartbeat";

// --- PIN TANIMLARI ---
const int RELAY_PIN       = 23;   // Röle Sinyal Pini (GPIO 23)
const int LED_STATUS_PIN  = 2;    // Kart üzerindeki mavi durum ledi

// --- GÜVENLİK VE ZAMANLAYICI ---
unsigned long sonIletisimZamani = 0;
const unsigned long ILETISIM_ARALIGI = 5000; // 5 saniyede bir durum raporu
unsigned long sonBasariliPaket = 0;

int yerelKalanSaniye = 0;
bool yerelPompaDurumu = false;

void setup() {
  Serial.begin(115200);
  
  // Pin Modları
  pinMode(RELAY_PIN, OUTPUT);
  pinMode(LED_STATUS_PIN, OUTPUT);
  
  // Başlangıçta emniyet için röleyi MUTLAKA kapalı tut (Röle modülleri genelde ters mantık çalışır)
  digitalWrite(RELAY_PIN, LOW);
  digitalWrite(LED_STATUS_PIN, LOW);

  Serial.println("\n🌱 Akilli Kuyu Sulama Sistemi Baslatiliyor...");
  wifiBaglan();
}

void loop() {
  // Wi-Fi Koptuysa Yeniden Bağlan
  if (WiFi.status() != WL_CONNECTED) {
    digitalWrite(LED_STATUS_PIN, LOW);
    wifiBaglan();
  }

  // 1 saniyede bir yerel emniyet geri sayımı
  static unsigned long sonSaniyeZamani = 0;
  if (millis() - sonSaniyeZamani >= 1000) {
    sonSaniyeZamani = millis();
    
    if (yerelPompaDurumu && yerelKalanSaniye > 0) {
      yerelKalanSaniye--;
    } else if (yerelPompaDurumu && yerelKalanSaniye <= 0) {
      // SÜRE DOLDU -> YEREL OLARAK KAPAT
      Serial.println("⚠️ Yerel sayac doldu! Pompa emniyet icin kapatildi.");
      roleyiAyarla(false);
    }

    // DONANIM FAILSAFE: 60 saniye boyunca sunucuyla iletişim koptuysa emniyet kapatması yap!
    if (yerelPompaDurumu && (millis() - sonBasariliPaket > 60000)) {
      Serial.println("🚨 Tehlike: Sunucu baglantisi 60 sn koptu! Motor acil durduruldu.");
      roleyiAyarla(false);
    }
  }

  // Belirli aralıklarla sunucuya durum raporu at
  if (millis() - sonIletisimZamani >= ILETISIM_ARALIGI) {
    sonIletisimZamani = millis();
    sunucuyaRaporGonder();
  }
}

void wifiBaglan() {
  Serial.print("Wi-Fi baglaniliyor: ");
  Serial.println(WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  
  int deneme = 0;
  while (WiFi.status() != WL_CONNECTED && deneme < 20) {
    delay(500);
    Serial.print(".");
    deneme++;
  }
  
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\n✅ Wi-Fi Baglandi! ESP32 IP: " + WiFi.localIP().toString());
    digitalWrite(LED_STATUS_PIN, HIGH);
  } else {
    Serial.println("\n❌ Wi-Fi Baglanamadi! Tekrar denenecek.");
  }
}

void sunucuyaRaporGonder() {
  if (WiFi.status() != WL_CONNECTED) return;

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");

  // Telemetri verilerini hazırla (Sinyal gücü dBm -> %, Voltaj vb.)
  int rssi = WiFi.RSSI();
  int sinyalYuzde = map(constrain(rssi, -100, -50), -100, -50, 0, 100);

  String jsonPayload = "{\"kuyu_id\":1,\"sinyal_gucu\":" + String(sinyalYuzde) + 
                       ",\"voltaj\":227,\"akim\":" + (yerelPompaDurumu ? "14.6" : "0.0") + "}";

  int httpKod = http.POST(jsonPayload);

  if (httpKod == 200) {
    sonBasariliPaket = millis();
    String yanit = http.getString();
    
    // Basit JSON çözümleme (Sunucudan gelen: {"pompa_acik": true, "kalan_saniye": 1800})
    bool sunucuPompaAcik = yanit.indexOf("\"pompa_acik\": true") > 0 || yanit.indexOf("\"pompa_acik\":true") > 0;
    
    // Kalan saniyeyi oku
    int saniyeIndex = yanit.indexOf("\"kalan_saniye\":");
    if (saniyeIndex > 0) {
      int virgulIndex = yanit.indexOf("}", saniyeIndex);
      String saniyeStr = yanit.substring(saniyeIndex + 15, virgulIndex);
      saniyeStr.trim();
      yerelKalanSaniye = saniyeStr.toInt();
    }

    roleyiAyarla(sunucuPompaAcik);
  } else {
    Serial.printf("Sunucu iletisim hatasi: %d\n", httpKod);
  }

  http.end();
}

void roleyiAyarla(bool acik) {
  yerelPompaDurumu = acik;
  if (acik) {
    digitalWrite(RELAY_PIN, HIGH); // Röleyi Çek (Motor Çalışır)
    Serial.println("⚡ POMPA AKTIF (ROLE CEKTI)");
  } else {
    digitalWrite(RELAY_PIN, LOW);  // Röleyi Bırak (Motor Durur)
    yerelKalanSaniye = 0;
    Serial.println("⏹️ POMPA KAPALI (ROLE BIRAKILDI)");
  }
}
