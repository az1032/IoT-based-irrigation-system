"""
IoT Sulama - SMS ve OTP (Doğrulama Kodu) Servisi
- 6 Haneli güvenli doğrulama kodu üretir.
- 3 Dakika geçerlilik süresi ve spam/kaba kuvvet koruması uygular.
- Geliştirme/Pazarlama Öncesi Mod: Kodları renkli olarak sunucu terminaline yazdırır.
- Netgsm/İletimerkezi Modu: Gerçek API bilgisi girildiğinde tek satırla gerçek SMS'e döner.
"""

import os
import time
import secrets
import threading
import hmac
from typing import Tuple, Dict

# Bellek içi OTP deposu: {telefon: {"kod": "123456", "son_kullanim": timestamp, "deneme": 0}}
_otp_store: Dict[str, dict] = {}

# Gönderim sıklığı koruması: {telefon: son_gonderim_timestamp}
_son_gonderimler: Dict[str, float] = {}

# Thread güvenliği kilidi
_otp_lock = threading.Lock()

OTP_GECERLILIK_SANIYE = 180  # 3 Dakika
MIN_GONDERIM_ARALIGI = 45    # Aynı numaraya 45 saniyeden önce tekrar SMS atılamaz
MAX_HATALI_DENEME = 4        # 4 Hatalı kod denemesinde kod iptal olur

# Netgsm Kullanıcı Bilgileri (Ortam değişkenlerinden veya aşağıdan yapılandırılabilir)
NETGSM_CONFIG = {
    "aktif": os.environ.get("NETGSM_ACTIVE", "0") == "1",
    "kullanici_adi": os.environ.get("NETGSM_USER", ""),
    "sifre": os.environ.get("NETGSM_PASSWORD", ""),
    "baslik": os.environ.get("NETGSM_HEADER", "IOTSULAMA")
}

def otp_kodu_uret() -> str:
    """Kriptografik olarak güvenli 6 haneli sayısal kod üretir."""
    return f"{secrets.randbelow(900000) + 100000}"

def kod_gonder(telefon_norm: str) -> Tuple[bool, str, str]:
    """
    Telefon numarasına 6 haneli onay kodu gönderir.
    Döner: (basarili: bool, mesaj: str, kod: str)
    """
    simdi = time.time()
    
    with _otp_lock:
        # 1. Gönderim Sıklığı Koruması (Spam engeli)
        if telefon_norm in _son_gonderimler:
            gecen = simdi - _son_gonderimler[telefon_norm]
            if gecen < MIN_GONDERIM_ARALIGI:
                kalan = int(MIN_GONDERIM_ARALIGI - gecen)
                return False, f"Yeni kod istemek için lütfen {kalan} saniye bekleyin.", ""

        kod = otp_kodu_uret()
        son_kullanim = simdi + OTP_GECERLILIK_SANIYE
        
        _otp_store[telefon_norm] = {
            "kod": kod,
            "son_kullanim": son_kullanim,
            "deneme": 0
        }
        _son_gonderimler[telefon_norm] = simdi

    # 2. Gerçek SMS Modu veya Terminal Konsol Modu
    if NETGSM_CONFIG["aktif"] and NETGSM_CONFIG["kullanici_adi"]:
        # Gerçek Netgsm HTTP API Gönderimi
        try:
            import urllib.request, urllib.parse
            mesaj = f"IoT Sulama dogrulama kodunuz: {kod}. Bu kodu kimseyle paylasmayiniz."
            params = urllib.parse.urlencode({
                "usercode": NETGSM_CONFIG["kullanici_adi"],
                "password": NETGSM_CONFIG["sifre"],
                "gsmno": telefon_norm,
                "message": mesaj,
                "msgheader": NETGSM_CONFIG["baslik"]
            })
            url = f"https://api.netgsm.com.tr/sms/send/get/?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": "IoTSulama-Server"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = resp.read().decode("utf-8")
                print(f"[NETGSM SMS] {telefon_norm} numarasına SMS iletildi. Yanıt: {result}")
        except Exception as e:
            print(f"[NETGSM HATA] SMS gönderilemedi: {e}")
    else:
        # Geliştirme / Konsol Modu (ÜCRETSİZ)
        print("\n" + "=" * 60)
        print("📨 [SMS SİMÜLATÖRÜ] TELEFONA SMS GÖNDERİLDİ!")
        print(f"📱 Alıcı Numara:        {telefon_norm}")
        print(f"🔑 DOĞRULAMA KODU:     >>> {kod} <<<")
        print(f"⏳ Geçerlilik Süresi:  3 Dakika ({OTP_GECERLILIK_SANIYE} sn)")
        print("💡 Not: Netgsm aktif olmadığından bu kod konsola basılmıştır.")
        print("=" * 60 + "\n")

    return True, "Doğrulama kodu telefonunuza gönderildi.", kod

def kod_dogrula(telefon_norm: str, girilen_kod: str) -> Tuple[bool, str]:
    """
    Girilen 6 haneli kodu sabit süreli karşılaştırma ile kontrol eder.
    Döner: (dogru_mu: bool, mesaj: str)
    """
    simdi = time.time()
    temiz_girilen = ''.join(c for c in str(girilen_kod) if c.isdigit())

    with _otp_lock:
        if not telefon_norm or telefon_norm not in _otp_store:
            return False, "Bu numaraya ait aktif bir doğrulama kodu bulunamadı. Lütfen tekrar kod isteyin."

        kayit = _otp_store[telefon_norm]

        # Süre dolmuş mu?
        if simdi > kayit["son_kullanim"]:
            del _otp_store[telefon_norm]
            return False, "Doğrulama kodunun süresi (3 dakika) dolmuş. Lütfen yeni bir kod isteyin."

        # Hatalı deneme limiti
        kayit["deneme"] += 1
        if kayit["deneme"] > MAX_HATALI_DENEME:
            del _otp_store[telefon_norm]
            return False, "Çok fazla hatalı kod girdiniz. Güvenlik gereği yeni bir kod talep etmelisiniz."

        # Sabit süreli (timing-safe) kod karşılaştırma
        if len(temiz_girilen) == len(kayit["kod"]) and hmac.compare_digest(temiz_girilen, kayit["kod"]):
            # Başarılı doğrulama: Kodu tek kullanımlık olduğu için hemen sil
            del _otp_store[telefon_norm]
            return True, "Numara başarıyla doğrulandı."

        kalan_hak = MAX_HATALI_DENEME - kayit["deneme"]
        return False, f"Hatalı doğrulama kodu! Kalan deneme hakkınız: {kalan_hak}"

