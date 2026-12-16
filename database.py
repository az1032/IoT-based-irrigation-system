"""
Akıllı Kuyu Sulama Sistemi - SQLite Veritabanı ve Kimlik Doğrulama Modülü
- Ultra hafif, sıfır harici kütüphane gerektirir.
- PBKDF2-HMAC-SHA256 ile tuzlu ve 100.000 iterasyonlu şifre güvenliği
- Brute-force (kaba kuvvet) saldırılarına karşı IP ve numara tabanlı kilit mekanizması
- Telefon numarası kaybı / değişimi durumunda tek kullanımlık Kurtarma Anahtarı sistemi
"""

import sqlite3
import os
import json
import time
import hashlib
import secrets
import hmac
from datetime import datetime, timedelta, timezone

DB_PATH = os.path.join(os.path.dirname(__file__), "kuyu_veritabani.db")

# Güvenlik Sabitleri
MAX_LOGIN_ATTEMPTS_PHONE = 5      # 15 dakikada tek bir numaraya maks deneme
MAX_LOGIN_ATTEMPTS_IP = 15        # 15 dakikada tek bir IP'den maks deneme
LOCKOUT_DURATION_SECONDS = 900    # Kilit süresi: 15 dakika (900 saniye)
MAX_RECOVERY_ATTEMPTS = 3         # Kurtarma kodunu maks 3 kez hatalı deneme hakkı
MAX_CONTACT_ATTEMPTS_IP = 5       # 15 dakikada tek IP'den maks iletişim talebi
SESSION_DURATION_DAYS = 30        # Oturum süresi: 30 gün kalıcı

def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn

# ==========================================
# 1. KRİPTOGRAFİ VE GÜVENLİK YARDIMCILARI
# ==========================================

def hash_secret(secret_str: str, salt_hex: str = None) -> tuple:
    """PBKDF2-HMAC-SHA256 ile tuzlu ve 100.000 iterasyonlu hash üretir."""
    if not salt_hex:
        salt = secrets.token_bytes(16)
        salt_hex = salt.hex()
    else:
        salt = bytes.fromhex(salt_hex)
    
    key = hashlib.pbkdf2_hmac(
        'sha256',
        secret_str.encode('utf-8'),
        salt,
        100000
    )
    return key.hex(), salt_hex

def verify_secret(secret_str: str, hashed_hex: str, salt_hex: str) -> bool:
    """Zamanlama saldırılarına (timing attack) karşı sabit süreli doğrulama."""
    try:
        salt = bytes.fromhex(salt_hex)
        key = hashlib.pbkdf2_hmac(
            'sha256',
            secret_str.encode('utf-8'),
            salt,
            100000
        )
        return hmac.compare_digest(key.hex(), hashed_hex)
    except Exception:
        return False

# Olmayan hesaplarda zamanlama (timing) farkını ortadan kaldırmak için sahte hash
_DUMMY_HASH, _DUMMY_SALT = hash_secret("agrokuyu_timing_dummy_secret_value")

def generate_recovery_code() -> str:
    """Okunabilir, kopyalanabilir 12 karakterli kurtarma anahtarı (örn: AGRO-7K4M-9P2X)."""
    chars = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ" # Okuma karmaşasını önlemek için 0, O, 1, I hariç
    p1 = ''.join(secrets.choice(chars) for _ in range(4))
    p2 = ''.join(secrets.choice(chars) for _ in range(4))
    return f"AGRO-{p1}-{p2}"

def normalize_phone(phone_str: str) -> str:
    """Telefon numarasını standartlaştırır: '0 (532) 123 45 67' -> '05321234567'."""
    digits = ''.join(c for c in str(phone_str) if c.isdigit())
    if digits.startswith('90') and len(digits) == 12:
        digits = '0' + digits[2:]
    elif len(digits) == 10 and digits.startswith('5'):
        digits = '0' + digits
    return digits

def normalize_recovery_code(code_str: str) -> str:
    """Kurtarma kodunu temizler (boşluk ve tireleri kaldırır, büyük harfe çevirir)."""
    return ''.join(c for c in str(code_str).upper() if c.isalnum())

# ==========================================
# 2. VERİTABANI BAŞLATMA
# ==========================================

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    
    # Sulama Geçmişi Tablosu
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sulama_gecmisi (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kuyu_id INTEGER DEFAULT 1,
        baslangic_zamani TEXT NOT NULL,
        bitis_zamani TEXT,
        istenen_sure_dk INTEGER NOT NULL,
        gerceklesen_sure_sn INTEGER DEFAULT 0,
        durum TEXT DEFAULT 'TAMAMLANDI',
        tetikleyen TEXT DEFAULT 'MOBIL_UYGULAMA'
    )
    """)

    # Mevcut sulama_gecmisi tablosunda kuyu_id yoksa ekle (geriye dönük migrasyon)
    cursor.execute("PRAGMA table_info(sulama_gecmisi)")
    mevcut_sutunlar = {row['name'] for row in cursor.fetchall()}
    if 'kuyu_id' not in mevcut_sutunlar:
        cursor.execute("ALTER TABLE sulama_gecmisi ADD COLUMN kuyu_id INTEGER DEFAULT 1")
    
    # Cihaz Ayarları Tablosu
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ayarlar (
        anahtar TEXT PRIMARY KEY,
        deger TEXT
    )
    """)
    cursor.execute("INSERT OR IGNORE INTO ayarlar (anahtar, deger) VALUES ('kuyu_adi', '1 Nolu Tarla Kuyusu')")
    cursor.execute("INSERT OR IGNORE INTO ayarlar (anahtar, deger) VALUES ('maks_calisma_saati', '4')")
    
    # Kullanıcılar Tablosu (Kimlik Doğrulama)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kullanicilar (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telefon TEXT UNIQUE NOT NULL,
        ad_soyad TEXT NOT NULL,
        sifre_hash TEXT NOT NULL,
        sifre_salt TEXT NOT NULL,
        kurtarma_hash TEXT NOT NULL,
        kurtarma_salt TEXT NOT NULL,
        rol TEXT DEFAULT 'kullanici',
        olusturma_tarihi TEXT NOT NULL
    )
    """)

    # Mevcut kayıtlarda eski rol adlandırmasını güncelle
    cursor.execute("UPDATE kullanicilar SET rol = 'kullanici' WHERE rol = 'ciftci'")
    
    # Oturumlar Tablosu (Sessions)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS oturumlar (
        token TEXT PRIMARY KEY,
        kullanici_id INTEGER NOT NULL,
        olusturma_tarihi TEXT NOT NULL,
        son_islem TEXT NOT NULL,
        son_gecerlilik TEXT NOT NULL,
        ip_adresi TEXT,
        user_agent TEXT,
        FOREIGN KEY (kullanici_id) REFERENCES kullanicilar(id) ON DELETE CASCADE
    )
    """)
    
    # Güvenlik & Abuse Denemeleri (Rate Limiting)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS guvenlik_denemeleri (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tur TEXT NOT NULL,           -- 'LOGIN', 'RECOVERY', 'ADMIN_API' veya 'CONTACT'
        hedef TEXT NOT NULL,         -- Telefon numarası / hedef
        ip_adresi TEXT NOT NULL,     -- İstemci IP adresi
        zaman REAL NOT NULL,         -- Unix timestamp
        basarili INTEGER DEFAULT 0
    )
    """)

    # İletişim & Teklif Talepleri Tablosu
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS iletisim_talepleri (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ad_soyad TEXT NOT NULL,
        telefon TEXT NOT NULL,
        konum TEXT,
        kuyu_sayisi TEXT,
        ip_adresi TEXT,
        olusturma_tarihi TEXT NOT NULL
    )
    """)
    
    # Ürünler & Donanım Envanteri Tablosu
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS urunler (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kod TEXT UNIQUE NOT NULL,
        ad TEXT NOT NULL,
        kategori TEXT DEFAULT 'Donanım',
        fiyat REAL DEFAULT 0.0,
        stok INTEGER DEFAULT 0,
        kritik_stok INTEGER DEFAULT 5,
        aciklama TEXT,
        olusturma_tarihi TEXT NOT NULL,
        guncelleme_tarihi TEXT NOT NULL
    )
    """)
    
    # Stok Hareketleri (Giriş / Çıkış Denetim Defteri)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS stok_hareketleri (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        urun_id INTEGER NOT NULL,
        islem_turu TEXT NOT NULL,   -- 'GIRIS', 'CIKIS', 'AYARLAMA'
        miktar INTEGER NOT NULL,
        onceki_stok INTEGER NOT NULL,
        yeni_stok INTEGER NOT NULL,
        aciklama TEXT,
        tarih TEXT NOT NULL,
        FOREIGN KEY (urun_id) REFERENCES urunler(id) ON DELETE CASCADE
    )
    """)
    
    # Admin API Anahtarı (Harici API İletişimi İçin)
    cursor.execute("SELECT deger FROM ayarlar WHERE anahtar = 'admin_api_key'")
    if not cursor.fetchone():
        varsayilan_api_anahtari = "agro_adm_" + secrets.token_hex(16)
        cursor.execute("INSERT INTO ayarlar (anahtar, deger) VALUES ('admin_api_key', ?)", (varsayilan_api_anahtari,))

    # Otomatik Beyaz Liste Senkronizasyon Anahtarı (Ayrı Gizli Anahtar)
    cursor.execute("SELECT deger FROM ayarlar WHERE anahtar = 'whitelist_sync_token'")
    if not cursor.fetchone():
        varsayilan_wl_token = "agro_wl_" + secrets.token_hex(32)
        cursor.execute("INSERT INTO ayarlar (anahtar, deger) VALUES ('whitelist_sync_token', ?)", (varsayilan_wl_token,))
    
    # Varsayılan Ürün Tohumlama (Tablo Boşsa)
    cursor.execute("SELECT COUNT(*) as sayi FROM urunler")
    if cursor.fetchone()['sayi'] == 0:
        simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        varsayilan_urunler = [
            ("AGRO-SOLO-01", "IoT Sulama Solo Kuyu Kontrol Modülü", "Kontrol Ünitesi", 8500.0, 15, 3, "GSM ve Wi-Fi destekli tekli kuyu otomasyon ünitesi"),
            ("AGRO-LORA-01", "IoT Sulama LoRa Uzun Mesafe Ağ İstasyonu", "Ağ Cihazı", 14500.0, 8, 2, "Hatsız 15 km menzilli merkezi kuyu yönetim istasyonu"),
            ("AGRO-SENS-SU", "Paslanmaz Kuyu İçi Su Seviye Sensörü (30m)", "Sensör", 2400.0, 25, 5, "Basınç tipi hidrostatik derin kuyu su sensörü"),
            ("AGRO-TRAFO-100", "Motor Akım & Aşırı Yük Koruma Trafosu (100A)", "Emniyet", 1250.0, 30, 5, "Dahili faz ve akım okuma koruma toroidal trafosu")
        ]
        for kod, ad, kat, fyt, stk, krt, ack in varsayilan_urunler:
            cursor.execute("""
                INSERT INTO urunler (kod, ad, kategori, fiyat, stok, kritik_stok, aciklama, olusturma_tarihi, guncelleme_tarihi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (kod, ad, kat, fyt, stk, krt, ack, simdi, simdi))
            u_id = cursor.lastrowid
            cursor.execute("""
                INSERT INTO stok_hareketleri (urun_id, islem_turu, miktar, onceki_stok, yeni_stok, aciklama, tarih)
                VALUES (?, 'GIRIS', ?, 0, ?, 'İlk Envanter Kurulumu', ?)
            """, (u_id, stk, stk, simdi))
    
    # 24 saatten eski logları temizle (veritabanı şişmesin)
    cursor.execute("DELETE FROM guvenlik_denemeleri WHERE zaman < ?", (time.time() - 86400,))
    
    conn.commit()
    conn.close()

# ==========================================
# 3. BRUTE-FORCE & KABA KUVVET KORUMASI
# ==========================================

def kontrol_giris_engeli(telefon: str, ip_adresi: str) -> tuple:
    """
    Telefon numarası veya IP üzerinde aktif kilit olup olmadığını denetler.
    Döner: (engelli_mi: bool, kalan_saniye: int, hata_mesaji: str)
    """
    conn = get_connection()
    cursor = conn.cursor()
    simdi = time.time()
    esik_zaman = simdi - LOCKOUT_DURATION_SECONDS
    
    # 1. Bu telefon numarasına son 15 dakikadaki başarısız denemeler
    cursor.execute("""
        SELECT COUNT(*) as sayi, MIN(zaman) as ilk_deneme, MAX(zaman) as son_deneme 
        FROM guvenlik_denemeleri 
        WHERE tur = 'LOGIN' AND hedef = ? AND basarili = 0 AND zaman > ?
    """, (telefon, esik_zaman))
    tel_row = cursor.fetchone()
    tel_basarisiz = tel_row['sayi'] if tel_row else 0
    
    if tel_basarisiz >= MAX_LOGIN_ATTEMPTS_PHONE:
        son_deneme = tel_row['son_deneme']
        kalan = int(LOCKOUT_DURATION_SECONDS - (simdi - son_deneme))
        if kalan > 0:
            conn.close()
            dakika = max(1, round(kalan / 60))
            return (True, kalan, f"Bu numaraya çok fazla hatalı giriş yapıldı. Güvenliğiniz için hesap {dakika} dakika kilitlendi. Dilerseniz 'Numaram değişti / Hesap kurtarma' seçeneğiyle Kurtarma Anahtarınızı kullanabilirsiniz.")
            
    # 2. Bu IP adresinden son 15 dakikadaki başarısız denemeler
    cursor.execute("""
        SELECT COUNT(*) as sayi, MAX(zaman) as son_deneme 
        FROM guvenlik_denemeleri 
        WHERE tur = 'LOGIN' AND ip_adresi = ? AND basarili = 0 AND zaman > ?
    """, (ip_adresi, esik_zaman))
    ip_row = cursor.fetchone()
    ip_basarisiz = ip_row['sayi'] if ip_row else 0
    
    if ip_basarisiz >= MAX_LOGIN_ATTEMPTS_IP:
        son_deneme = ip_row['son_deneme']
        kalan = int(LOCKOUT_DURATION_SECONDS - (simdi - son_deneme))
        if kalan > 0:
            conn.close()
            dakika = max(1, round(kalan / 60))
            return (True, kalan, f"Cihazınızdan çok fazla hatalı giriş yapıldı. Güvenlik gereği {dakika} dakika beklemelisiniz.")
            
    conn.close()
    return (False, 0, "")

def kaydet_guvenlik_denemesi(tur: str, hedef: str, ip_adresi: str, basarili: bool):
    """Her giriş ve kurtarma teşebbüsünü loglar."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO guvenlik_denemeleri (tur, hedef, ip_adresi, zaman, basarili)
        VALUES (?, ?, ?, ?, ?)
    """, (tur, hedef, ip_adresi, time.time(), 1 if basarili else 0))
    
    # Başarılı girişte o hedefin önceki başarısız denemelerini temizle
    if basarili:
        cursor.execute("DELETE FROM guvenlik_denemeleri WHERE tur = ? AND hedef = ? AND basarili = 0", (tur, hedef))
        
    conn.commit()
    conn.close()

def kontrol_admin_engeli(ip_adresi: str) -> bool:
    """Admin API anahtarı için IP tabanlı kaba kuvvet (brute-force) koruması."""
    conn = get_connection()
    cursor = conn.cursor()
    esik_zaman = time.time() - LOCKOUT_DURATION_SECONDS
    cursor.execute("""
        SELECT COUNT(*) as sayi
        FROM guvenlik_denemeleri
        WHERE tur = 'ADMIN_API' AND ip_adresi = ? AND basarili = 0 AND zaman > ?
    """, (ip_adresi, esik_zaman))
    row = cursor.fetchone()
    conn.close()
    return (row['sayi'] >= MAX_LOGIN_ATTEMPTS_IP) if row else False

# ==========================================
# 4. KULLANICI İŞLEMLERİ
# ==========================================

def kullanici_olustur(ad_soyad: str, telefon: str, sifre: str) -> dict:
    """Yeni kullanıcı kaydeder ve tek kullanımlık Kurtarma Anahtarı üretir."""
    ad_soyad = str(ad_soyad).strip()
    telefon_norm = normalize_phone(telefon)
    
    if len(ad_soyad) < 2:
        return {"success": False, "error": "Lütfen geçerli bir Ad Soyad girin."}
    if len(telefon_norm) < 10 or len(telefon_norm) > 11:
        return {"success": False, "error": "Lütfen geçerli bir telefon numarası girin (Örn: 0532 123 45 67)."}
    if len(str(sifre)) < 4:
        return {"success": False, "error": "Şifreniz en az 4 karakter olmalıdır."}
        
    conn = get_connection()
    cursor = conn.cursor()
    
    # Telefon kayıtlı mı?
    cursor.execute("SELECT id FROM kullanicilar WHERE telefon = ?", (telefon_norm,))
    if cursor.fetchone():
        conn.close()
        return {"success": False, "error": "Bu telefon numarası ile zaten kayıtlı bir hesap var. Giriş yapabilir veya şifrenizi kurtarabilirsiniz."}
        
    # Şifre hash'leme
    sifre_hash, sifre_salt = hash_secret(str(sifre))
    
    # Kurtarma kodu üretme ve hash'leme
    kurtarma_kodu = generate_recovery_code()
    kurtarma_temiz = normalize_recovery_code(kurtarma_kodu)
    kurtarma_hash, kurtarma_salt = hash_secret(kurtarma_temiz)
    
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO kullanicilar (telefon, ad_soyad, sifre_hash, sifre_salt, kurtarma_hash, kurtarma_salt, rol, olusturma_tarihi)
        VALUES (?, ?, ?, ?, ?, ?, 'kullanici', ?)
    """, (telefon_norm, ad_soyad, sifre_hash, sifre_salt, kurtarma_hash, kurtarma_salt, simdi))
    
    kullanici_id = cursor.lastrowid
    conn.commit()
    conn.close()
    
    return {
        "success": True,
        "kullanici_id": kullanici_id,
        "ad_soyad": ad_soyad,
        "telefon": telefon_norm,
        "kurtarma_kodu": kurtarma_kodu # Kullanıcıya bir kez gösterilip not ettirilecek
    }

def kullanici_giris(telefon: str, sifre: str, ip_adresi: str = "127.0.0.1", user_agent: str = "") -> dict:
    """Telefon ve şifre doğrulaması yaparak güvenli oturum tokenı üretir."""
    telefon_norm = normalize_phone(telefon)
    
    # 1. Brute-force kilit kontrolü
    engelli, kalan_sn, hata_mesaji = kontrol_giris_engeli(telefon_norm, ip_adresi)
    if engelli:
        return {"success": False, "error": hata_mesaji, "locked": True, "kalan_saniye": kalan_sn}
        
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM kullanicilar WHERE telefon = ?", (telefon_norm,))
    user = cursor.fetchone()
    
    if not user:
        conn.close()
        verify_secret(str(sifre), _DUMMY_HASH, _DUMMY_SALT) # Zamanlama saldırısına karşı sabit süre
        kaydet_guvenlik_denemesi('LOGIN', telefon_norm, ip_adresi, basarili=False)
        return {"success": False, "error": "Telefon numarası veya şifre hatalı."}
        
    # Şifre kontrolü (Zamanlama saldırısı korumalı)
    dogru_mu = verify_secret(str(sifre), user['sifre_hash'], user['sifre_salt'])
    if not dogru_mu:
        conn.close()
        kaydet_guvenlik_denemesi('LOGIN', telefon_norm, ip_adresi, basarili=False)
        return {"success": False, "error": "Telefon numarası veya şifre hatalı."}
        
    # Başarılı giriş
    kaydet_guvenlik_denemesi('LOGIN', telefon_norm, ip_adresi, basarili=True)
    
    # Oturum Anahtarı (Token) oluştur
    token = secrets.token_hex(32) # 64 karakter yüksek entropi
    simdi_dt = datetime.now()
    gecerlilik_dt = simdi_dt + timedelta(days=SESSION_DURATION_DAYS)
    
    simdi_str = simdi_dt.strftime("%Y-%m-%d %H:%M:%S")
    gecerlilik_str = gecerlilik_dt.strftime("%Y-%m-%d %H:%M:%S")
    
    cursor.execute("""
        INSERT INTO oturumlar (token, kullanici_id, olusturma_tarihi, son_islem, son_gecerlilik, ip_adresi, user_agent)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (token, user['id'], simdi_str, simdi_str, gecerlilik_str, ip_adresi, user_agent))
    
    conn.commit()
    conn.close()
    
    return {
        "success": True,
        "token": token,
        "user": {
            "id": user['id'],
            "ad_soyad": user['ad_soyad'],
            "telefon": user['telefon'],
            "rol": "kullanici" if user['rol'] == "ciftci" else user['rol']
        }
    }

def oturum_dogrula(token: str) -> dict:
    """Oturum anahtarını (token) teyit eder ve kullanıcı bilgilerini döner."""
    if not token or len(token) < 32:
        return None
        
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT o.*, k.ad_soyad, k.telefon, k.rol
        FROM oturumlar o
        JOIN kullanicilar k ON o.kullanici_id = k.id
        WHERE o.token = ?
    """, (token,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return None
        
    # Süre dolmuş mu?
    try:
        son_gecerlilik = datetime.strptime(row['son_gecerlilik'], "%Y-%m-%d %H:%M:%S")
        if datetime.now() > son_gecerlilik:
            cursor.execute("DELETE FROM oturumlar WHERE token = ?", (token,))
            conn.commit()
            conn.close()
            return None
    except Exception:
        pass
        
    # Son işlem zamanını güncelle
    simdi_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE oturumlar SET son_islem = ? WHERE token = ?", (simdi_str, token))
    conn.commit()
    conn.close()
    
    return {
        "id": row['kullanici_id'],
        "ad_soyad": row['ad_soyad'],
        "telefon": row['telefon'],
        "rol": "kullanici" if row['rol'] == "ciftci" else row['rol']
    }

def oturum_kapat(token: str):
    """Kullanıcı çıkış yaptığında oturumu geçersiz kılar."""
    if not token:
        return
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM oturumlar WHERE token = ?", (token,))
    conn.commit()
    conn.close()

# ==========================================
# 5. NUMARA KAYBI & HESAP KURTARMA (RECOVERY)
# ==========================================

def kullanici_kurtar(eski_telefon: str, kurtarma_kodu: str, yeni_telefon: str, yeni_sifre: str, ip_adresi: str = "127.0.0.1") -> dict:
    """
    Telefon numarasını kaybetmiş / değiştirmiş kullanıcının hesabını Kurtarma Anahtarı ile kurtarır.
    Eski oturumları emniyet için anında sonlandırır ve yepyeni bir Kurtarma Kodu verir.
    """
    eski_tel_norm = normalize_phone(eski_telefon)
    yeni_tel_norm = normalize_phone(yeni_telefon)
    kurtarma_temiz = normalize_recovery_code(kurtarma_kodu)
    
    if len(yeni_tel_norm) < 10 or len(yeni_tel_norm) > 11:
        return {"success": False, "error": "Geçerli bir yeni telefon numarası girin."}
    if len(str(yeni_sifre)) < 6:
        return {"success": False, "error": "Yeni şifreniz en az 6 karakter olmalıdır."}
    if len(kurtarma_temiz) < 8:
        return {"success": False, "error": "Kurtarma anahtarı eksik veya geçersiz formatta."}
        
    conn = get_connection()
    cursor = conn.cursor()
    
    # 1. Kurtarma denemesi kaba kuvvet koruması (Numara bazlı max 3, IP bazlı max 10 deneme / 30 dk)
    simdi = time.time()
    esik_zaman = simdi - 1800 # 30 dakika
    cursor.execute("""
        SELECT COUNT(*) as sayi FROM guvenlik_denemeleri
        WHERE tur = 'RECOVERY' AND hedef = ? AND basarili = 0 AND zaman > ?
    """, (eski_tel_norm, esik_zaman))
    row = cursor.fetchone()
    if row and row['sayi'] >= MAX_RECOVERY_ATTEMPTS:
        conn.close()
        return {"success": False, "error": "Çok fazla hatalı kurtarma denemesi yapıldı. Güvenlik için bu işlem 30 dakika askıya alındı."}

    cursor.execute("""
        SELECT COUNT(*) as sayi FROM guvenlik_denemeleri
        WHERE tur = 'RECOVERY' AND ip_adresi = ? AND basarili = 0 AND zaman > ?
    """, (ip_adresi, esik_zaman))
    ip_row = cursor.fetchone()
    if ip_row and ip_row['sayi'] >= 10:
        conn.close()
        return {"success": False, "error": "Cihazınızdan çok fazla hatalı kurtarma denemesi yapıldı. Güvenlik için 30 dakika bekleyin."}
        
    # 2. Eski hesap var mı?
    cursor.execute("SELECT * FROM kullanicilar WHERE telefon = ?", (eski_tel_norm,))
    user = cursor.fetchone()
    birlesik_hata = "Eski telefon numarası veya Kurtarma Anahtarı hatalı! Lütfen bilgilerinizi kontrol edin."
    if not user:
        conn.close()
        verify_secret(kurtarma_temiz, _DUMMY_HASH, _DUMMY_SALT) # Zamanlama ve numara tarama koruması
        kaydet_guvenlik_denemesi('RECOVERY', eski_tel_norm, ip_adresi, basarili=False)
        return {"success": False, "error": birlesik_hata}
        
    # 3. Kurtarma anahtarı eşleşiyor mu?
    kod_dogru_mu = verify_secret(kurtarma_temiz, user['kurtarma_hash'], user['kurtarma_salt'])
    if not kod_dogru_mu:
        conn.close()
        kaydet_guvenlik_denemesi('RECOVERY', eski_tel_norm, ip_adresi, basarili=False)
        return {"success": False, "error": birlesik_hata}
        
    # 4. Yeni telefon başka biri tarafından kullanılıyor mu?
    if eski_tel_norm != yeni_tel_norm:
        cursor.execute("SELECT id FROM kullanicilar WHERE telefon = ? AND id != ?", (yeni_tel_norm, user['id']))
        if cursor.fetchone():
            conn.close()
            return {"success": False, "error": "Yeni telefon numarası zaten başka bir hesap tarafından kullanılıyor."}
            
    # 5. Kurtarma başarılı!
    kaydet_guvenlik_denemesi('RECOVERY', eski_tel_norm, ip_adresi, basarili=True)
    
    # Yeni şifre ve YENİ kurtarma kodu oluştur (eski kurtarma kodu artık geçersiz)
    yeni_sifre_hash, yeni_sifre_salt = hash_secret(str(yeni_sifre))
    yeni_kurtarma_kodu = generate_recovery_code()
    yeni_kurtarma_temiz = normalize_recovery_code(yeni_kurtarma_kodu)
    yeni_kurtarma_hash, yeni_kurtarma_salt = hash_secret(yeni_kurtarma_temiz)
    
    cursor.execute("""
        UPDATE kullanicilar 
        SET telefon = ?, sifre_hash = ?, sifre_salt = ?, kurtarma_hash = ?, kurtarma_salt = ?
        WHERE id = ?
    """, (yeni_tel_norm, yeni_sifre_hash, yeni_sifre_salt, yeni_kurtarma_hash, yeni_kurtarma_salt, user['id']))
    
    # Güvenlik önlemi: Eski telefondaki/cihazlardaki TÜM aktif oturumları iptal et
    cursor.execute("DELETE FROM oturumlar WHERE kullanici_id = ?", (user['id'],))
    
    # Kullanıcı için yeni bir oturum aç
    token = secrets.token_hex(32)
    simdi_dt = datetime.now()
    gecerlilik_dt = simdi_dt + timedelta(days=SESSION_DURATION_DAYS)
    
    cursor.execute("""
        INSERT INTO oturumlar (token, kullanici_id, olusturma_tarihi, son_islem, son_gecerlilik, ip_adresi, user_agent)
        VALUES (?, ?, ?, ?, ?, ?, 'Recovery')
    """, (token, user['id'], simdi_dt.strftime("%Y-%m-%d %H:%M:%S"), simdi_dt.strftime("%Y-%m-%d %H:%M:%S"), gecerlilik_dt.strftime("%Y-%m-%d %H:%M:%S"), ip_adresi))
    
    conn.commit()
    conn.close()
    
    return {
        "success": True,
        "token": token,
        "yeni_kurtarma_kodu": yeni_kurtarma_kodu,
        "user": {
            "id": user['id'],
            "ad_soyad": user['ad_soyad'],
            "telefon": yeni_tel_norm,
            "rol": "kullanici" if user['rol'] == "ciftci" else user['rol']
        }
    }

def toplam_kullanici_sayisi() -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as sayi FROM kullanicilar")
    row = cursor.fetchone()
    conn.close()
    return row['sayi'] if row else 0

# ==========================================
# 6. İLETİŞİM & TEKLİF TALEPLERİ
# ==========================================

def iletisim_talebi_kaydet(ad_soyad: str, telefon: str, konum: str = "", kuyu_sayisi: str = "1", ip_adresi: str = "127.0.0.1") -> dict:
    """Ana sayfadaki keşif & teklif formundan gelen talepleri doğrular ve kaydeder."""
    ad_soyad = str(ad_soyad or "").strip()
    telefon_norm = normalize_phone(telefon or "")
    konum = str(konum or "").strip()[:150]
    kuyu_sayisi = str(kuyu_sayisi or "1").strip()[:40]

    if len(ad_soyad) < 2 or len(ad_soyad) > 120:
        return {"success": False, "error": "Lütfen geçerli bir Ad Soyad giriniz."}
    if len(telefon_norm) < 10 or len(telefon_norm) > 11:
        return {"success": False, "error": "Lütfen geçerli bir telefon numarası giriniz (Örn: 05XX XXX XX XX)."}

    conn = get_connection()
    cursor = conn.cursor()
    simdi_ts = time.time()
    esik_zaman = simdi_ts - LOCKOUT_DURATION_SECONDS

    cursor.execute("""
        SELECT COUNT(*) as sayi FROM guvenlik_denemeleri
        WHERE tur = 'CONTACT' AND ip_adresi = ? AND zaman > ?
    """, (ip_adresi, esik_zaman))
    row = cursor.fetchone()
    if row and row['sayi'] >= MAX_CONTACT_ATTEMPTS_IP:
        conn.close()
        return {"success": False, "rate_limited": True, "error": "Kısa süre içinde çok fazla talep gönderdiniz. Lütfen bir süre sonra tekrar deneyin veya doğrudan telefon ile ulaşın."}

    simdi_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO iletisim_talepleri (ad_soyad, telefon, konum, kuyu_sayisi, ip_adresi, olusturma_tarihi)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (ad_soyad, telefon_norm, konum, kuyu_sayisi, ip_adresi, simdi_str))
    talep_id = cursor.lastrowid

    cursor.execute("""
        INSERT INTO guvenlik_denemeleri (tur, hedef, ip_adresi, zaman, basarili)
        VALUES ('CONTACT', ?, ?, ?, 1)
    """, (telefon_norm, ip_adresi, simdi_ts))

    conn.commit()
    conn.close()
    return {
        "success": True,
        "talep_id": talep_id,
        "message": "Talebiniz başarıyla alındı. Uzman ekibimiz en kısa sürede sizinle iletişime geçecektir."
    }

def iletisim_taleplerini_listele(limit: int = 50) -> list:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, ad_soyad, telefon, konum, kuyu_sayisi, ip_adresi, olusturma_tarihi
        FROM iletisim_talepleri
        ORDER BY id DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ==========================================
# 7. SULAMA LOGLARI
# ==========================================

def log_sulama_baslat(istenen_sure_dk, tetikleyen='MOBIL_UYGULAMA', kuyu_id=1):
    conn = get_connection()
    cursor = conn.cursor()
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO sulama_gecmisi (kuyu_id, baslangic_zamani, istenen_sure_dk, durum, tetikleyen)
        VALUES (?, ?, ?, 'CALISIYOR', ?)
    """, (kuyu_id, simdi, istenen_sure_dk, tetikleyen))
    log_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return log_id

def log_sulama_bitir(log_id, gerceklesen_sure_sn, durum='TAMAMLANDI'):
    if not log_id:
        return
    conn = get_connection()
    cursor = conn.cursor()
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        UPDATE sulama_gecmisi 
        SET bitis_zamani = ?, gerceklesen_sure_sn = ?, durum = ?
        WHERE id = ?
    """, (simdi, gerceklesen_sure_sn, durum, log_id))
    conn.commit()
    conn.close()

def son_kayitlari_getir(limit=15):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM sulama_gecmisi 
        ORDER BY id DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def bugunku_toplam_sure():
    conn = get_connection()
    cursor = conn.cursor()
    bugun = datetime.now().strftime("%Y-%m-%d") + "%"
    cursor.execute("""
        SELECT SUM(gerceklesen_sure_sn) as toplam 
        FROM sulama_gecmisi 
        WHERE baslangic_zamani LIKE ?
    """, (bugun,))
    row = cursor.fetchone()
    conn.close()
    return row['toplam'] if row and row['toplam'] else 0

# ==========================================
# 8. YÖNETİCİ (ADMIN) DOĞRUDAN YÖNETİM FONKSİYONLARI
# ==========================================

def admin_kullanicilari_listele():
    """Tüm kayıtlı kullanıcıları ve durumlarını döner."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT k.id, k.ad_soyad, k.telefon, k.rol, k.olusturma_tarihi,
               COUNT(o.token) as aktif_oturum_sayisi
        FROM kullanicilar k
        LEFT JOIN oturumlar o ON k.id = o.kullanici_id
        GROUP BY k.id
        ORDER BY k.id ASC
    """)
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def admin_sifre_guncelle(kullanici_id: int, yeni_sifre: str) -> bool:
    """Yönetici tarafından doğrudan şifre değiştirilir; eski oturumlar iptal edilir."""
    if len(str(yeni_sifre)) < 4:
        return False
    conn = get_connection()
    cursor = conn.cursor()
    sifre_hash, sifre_salt = hash_secret(str(yeni_sifre))
    cursor.execute("""
        UPDATE kullanicilar 
        SET sifre_hash = ?, sifre_salt = ? 
        WHERE id = ?
    """, (sifre_hash, sifre_salt, kullanici_id))
    guncellendi = cursor.rowcount > 0
    if guncellendi:
        cursor.execute("DELETE FROM oturumlar WHERE kullanici_id = ?", (kullanici_id,))
    conn.commit()
    conn.close()
    return guncellendi

def admin_telefon_guncelle(kullanici_id: int, yeni_telefon: str) -> dict:
    """Yönetici tarafından doğrudan telefon numarası güncellenir."""
    tel_norm = normalize_phone(yeni_telefon)
    if len(tel_norm) < 10 or len(tel_norm) > 11:
        return {"success": False, "error": "Geçerli bir telefon numarası girin (10-11 hane)."}
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM kullanicilar WHERE telefon = ? AND id != ?", (tel_norm, kullanici_id))
    if cursor.fetchone():
        conn.close()
        return {"success": False, "error": "Bu telefon numarası başka bir kullanıcıda kayıtlı."}
    try:
        cursor.execute("UPDATE kullanicilar SET telefon = ? WHERE id = ?", (tel_norm, kullanici_id))
        if cursor.rowcount == 0:
            conn.close()
            return {"success": False, "error": "Kullanıcı bulunamadı."}
        cursor.execute("DELETE FROM oturumlar WHERE kullanici_id = ?", (kullanici_id,))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return {"success": False, "error": "Bu telefon numarası başka bir kullanıcıda kayıtlı."}
    conn.close()
    return {"success": True}

def admin_kullanici_sil(kullanici_id: int) -> bool:
    """Kullanıcıyı ve tüm oturumlarını siler."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM oturumlar WHERE kullanici_id = ?", (kullanici_id,))
    cursor.execute("DELETE FROM kullanicilar WHERE id = ?", (kullanici_id,))
    silindi = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return silindi

def admin_kurtarma_kodu_yenile(kullanici_id: int):
    """Kullanıcı için yeni bir Kurtarma Kodu üretir ve döner; kullanıcı yoksa None döner."""
    yeni_kod = generate_recovery_code()
    temiz_kod = normalize_recovery_code(yeni_kod)
    k_hash, k_salt = hash_secret(temiz_kod)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE kullanicilar 
        SET kurtarma_hash = ?, kurtarma_salt = ? 
        WHERE id = ?
    """, (k_hash, k_salt, kullanici_id))
    guncellendi = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return yeni_kod if guncellendi else None

# ==========================================
# 9. ÜRÜN & ENVANTER / STOK YÖNETİMİ (ADMIN API)
# ==========================================

def get_admin_api_key() -> str:
    """Sistemin Admin API anahtarını döner (ortam değişkeni veya veritabanı)."""
    env_key = os.environ.get("AGRO_ADMIN_KEY")
    if env_key:
        return env_key.strip()
    
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deger FROM ayarlar WHERE anahtar = 'admin_api_key'")
    row = cursor.fetchone()
    conn.close()
    if row and row['deger']:
        return row['deger']
    
    # Yoksa oluştur
    yeni_key = "agro_adm_" + secrets.token_hex(16)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('admin_api_key', ?)", (yeni_key,))
    conn.commit()
    conn.close()
    return yeni_key

def verify_admin_api_key(key_to_check: str) -> bool:
    """Admin API anahtarını sabit zamanlı doğrulama ile kontrol eder (Timing attack koruması)."""
    if not key_to_check:
        return False
    gercek_anahtar = get_admin_api_key()
    return hmac.compare_digest(str(key_to_check).strip(), gercek_anahtar.strip())

def get_whitelist_sync_token() -> str:
    """Beyaz liste otomatik senkronizasyon anahtarını döner (env veya veritabanı)."""
    env_key = os.environ.get("AGRO_WHITELIST_TOKEN")
    if env_key:
        return env_key.strip()

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deger FROM ayarlar WHERE anahtar = 'whitelist_sync_token'")
    row = cursor.fetchone()
    conn.close()
    if row and row['deger']:
        return row['deger']

    yeni_token = "agro_wl_" + secrets.token_hex(32)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('whitelist_sync_token', ?)", (yeni_token,))
    conn.commit()
    conn.close()
    return yeni_token

def verify_whitelist_sync_token(key_to_check: str) -> bool:
    """Beyaz liste senkronizasyon anahtarını sabit zamanlı doğrulama ile kontrol eder."""
    if not key_to_check:
        return False
    gercek_token = get_whitelist_sync_token()
    return hmac.compare_digest(str(key_to_check).strip(), gercek_token.strip())

def rotate_security_tokens() -> dict:
    """Admin API ve beyaz liste tokenlerini yeniler ve veritabanına kaydeder."""
    yeni_admin_key = "agro_adm_" + secrets.token_hex(16)
    yeni_wl_token = "agro_wl_" + secrets.token_hex(32)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('admin_api_key', ?)", (yeni_admin_key,))
    cursor.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('whitelist_sync_token', ?)", (yeni_wl_token,))
    conn.commit()
    conn.close()
    return {
        "admin_api_key": yeni_admin_key,
        "whitelist_sync_token": yeni_wl_token,
    }

def kontrol_whitelist_engeli(ip_adresi: str) -> bool:
    """Beyaz liste senkronizasyon denemeleri için IP bazlı kaba kuvvet koruması (15 dk max 10 hata)."""
    conn = get_connection()
    cursor = conn.cursor()
    esik_zaman = time.time() - LOCKOUT_DURATION_SECONDS
    cursor.execute("""
        SELECT COUNT(*) as sayi
        FROM guvenlik_denemeleri
        WHERE tur = 'WHITELIST_SYNC' AND ip_adresi = ? AND basarili = 0 AND zaman > ?
    """, (ip_adresi, esik_zaman))
    row = cursor.fetchone()
    conn.close()
    return (row['sayi'] >= 10) if row else False

def guvenlik_denemeleri_ozet(limit: int = 100) -> list:
    """Son başarısız güvenlik denemelerini tür/IP/hedef bazında gruplayıp döner."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT tur, ip_adresi, hedef, COUNT(*) as deneme_sayisi, MAX(zaman) as son_zaman
        FROM guvenlik_denemeleri
        WHERE basarili = 0
        GROUP BY tur, ip_adresi, hedef
        ORDER BY son_zaman DESC
        LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()

    simdi = time.time()
    esikler = {
        "LOGIN": (MAX_LOGIN_ATTEMPTS_PHONE, LOCKOUT_DURATION_SECONDS),
        "RECOVERY": (MAX_RECOVERY_ATTEMPTS, 1800),
        "ADMIN_API": (MAX_LOGIN_ATTEMPTS_IP, LOCKOUT_DURATION_SECONDS),
        "WHITELIST_SYNC": (10, LOCKOUT_DURATION_SECONDS),
    }
    sonuc = []
    for r in rows:
        tur = r["tur"]
        limit_sayi, pencere_sn = esikler.get(tur, (5, LOCKOUT_DURATION_SECONDS))
        son_ts = float(r["son_zaman"] or 0)
        aktif_kilit = (simdi - son_ts) < pencere_sn and r["deneme_sayisi"] >= limit_sayi
        sonuc.append({
            "tur": tur,
            "ip_adresi": r["ip_adresi"],
            "hedef": r["hedef"],
            "deneme_sayisi": r["deneme_sayisi"],
            "son_zaman": datetime.fromtimestamp(son_ts).strftime("%Y-%m-%d %H:%M:%S") if son_ts else "",
            "aktif_kilit": aktif_kilit
        })
    return sonuc

def guvenlik_denemeleri_temizle(ip_adresi: str) -> int:
    """Belirtilen IP adresine ait uygulama içi güvenlik kilidi/deneme kayıtlarını temizler."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM guvenlik_denemeleri WHERE ip_adresi = ?", (ip_adresi,))
    silinen = cursor.rowcount
    conn.commit()
    conn.close()
    return silinen

def _kisa_cihaz_ozeti(ua: str) -> str:
    """User-Agent bilgisinden kısa cihaz/tarayıcı özeti çıkarır."""
    s = str(ua or "").strip()
    if not s:
        return "Web Tarayici"
    if s == "Recovery":
        return "Hesap Kurtarma"
    browser = "Tarayici"
    if "Edg/" in s:
        browser = "Edge"
    elif "OPR/" in s or "Opera" in s:
        browser = "Opera"
    elif "Firefox/" in s:
        browser = "Firefox"
    elif "Chrome/" in s or "CriOS/" in s:
        browser = "Chrome"
    elif "Safari/" in s:
        browser = "Safari"
    elif "IoTSulama" in s:
        return "IoT Sulama App"

    os_name = ""
    if "Android" in s:
        os_name = "Android"
    elif "iPhone" in s or "iPad" in s:
        os_name = "iOS"
    elif "Windows" in s:
        os_name = "Windows"
    elif "Mac OS" in s or "Macintosh" in s:
        os_name = "macOS"
    elif "Linux" in s:
        os_name = "Linux"
    return f"{browser} / {os_name}" if os_name else s[:36]

_STATIC_SERVER_IPS = {ip for ip in ("127.0.0.1", "::1", os.environ.get("SERVER_PUBLIC_IP", "").strip(), "")}


def admin_ip_kaydet(ip_list) -> list:
    """Bilinen yonetici IP adreslerini (guncel ve eski) ayarlar tablosuna kalici kaydeder."""
    if not ip_list:
        return []
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deger FROM ayarlar WHERE anahtar = 'admin_known_ips'")
    row = cursor.fetchone()
    existing = []
    if row and row["deger"]:
        try:
            loaded = json.loads(row["deger"])
            if isinstance(loaded, list):
                existing = [str(x).strip() for x in loaded if str(x).strip() not in _STATIC_SERVER_IPS]
        except Exception:
            existing = []

    changed = False
    for ip in ip_list:
        clean = str(ip or "").strip()
        if clean and clean not in _STATIC_SERVER_IPS and clean not in existing:
            existing.append(clean)
            changed = True

    if changed:
        cursor.execute(
            "INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('admin_known_ips', ?)",
            (json.dumps(existing),),
        )
        conn.commit()
    conn.close()
    return existing


def admin_bilinen_ipler(extra_ips=None) -> list:
    """Tum bilinen guncel ve gecmis yonetici IP adreslerini tek listede toplar."""
    ips = set()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT anahtar, deger FROM ayarlar WHERE anahtar IN ('admin_known_ips', 'last_whitelist_ip')")
    for r in cursor.fetchall():
        val = str(r["deger"] or "").strip()
        if r["anahtar"] == "admin_known_ips" and val:
            try:
                loaded = json.loads(val)
                if isinstance(loaded, list):
                    for item in loaded:
                        s = str(item or "").strip()
                        if s not in _STATIC_SERVER_IPS:
                            ips.add(s)
            except Exception:
                pass
        elif val and val not in _STATIC_SERVER_IPS:
            ips.add(val)

    cursor.execute("""
        SELECT DISTINCT ip_adresi
        FROM guvenlik_denemeleri
        WHERE basarili = 1 AND tur IN ('ADMIN_API', 'WHITELIST_SYNC')
    """)
    for r in cursor.fetchall():
        s = str(r["ip_adresi"] or "").strip()
        if s not in _STATIC_SERVER_IPS:
            ips.add(s)
    conn.close()

    for item in (extra_ips or []):
        s = str(item or "").strip()
        if s not in _STATIC_SERVER_IPS:
            ips.add(s)

    return sorted(ips)


def admin_giris_kayitlari(limit: int = 80) -> dict:
    """Siteye (web) yapılan başarılı girişleri ve aktif oturumları saat (TR) bilgisiyle döner."""
    tr_tz = timezone(timedelta(hours=3))
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT o.olusturma_tarihi, o.son_islem, o.son_gecerlilik, o.ip_adresi, o.user_agent,
               k.ad_soyad, k.telefon
        FROM oturumlar o
        JOIN kullanicilar k ON o.kullanici_id = k.id
        ORDER BY o.olusturma_tarihi DESC
        LIMIT ?
    """, (limit,))
    session_rows = cursor.fetchall()

    cursor.execute("""
        SELECT g.tur, g.hedef, g.ip_adresi, g.zaman, k.ad_soyad
        FROM guvenlik_denemeleri g
        LEFT JOIN kullanicilar k ON k.telefon = g.hedef
        WHERE g.basarili = 1 AND g.tur IN ('LOGIN', 'RECOVERY')
        ORDER BY g.zaman DESC
        LIMIT ?
    """, (limit * 2,))
    hist_rows = cursor.fetchall()
    conn.close()

    now_dt = datetime.now()
    active_items = []
    seen_keys = set()
    active_count = 0

    for r in session_rows:
        try:
            gec_dt = datetime.strptime(str(r["son_gecerlilik"]), "%Y-%m-%d %H:%M:%S")
            is_valid = gec_dt > now_dt
        except Exception:
            is_valid = True
        if not is_valid:
            continue
        active_count += 1
        ad = r["ad_soyad"] or "-"
        tel = r["telefon"] or ""
        kullanici_etiket = f"{ad} ({tel})" if tel else ad
        giris_saati = str(r["olusturma_tarihi"] or "-")
        ip = str(r["ip_adresi"] or "-")
        cihaz = _kisa_cihaz_ozeti(r["user_agent"])
        son_islem = str(r["son_islem"] or "-")
        active_items.append({
            "kullanici": kullanici_etiket,
            "ip_adresi": ip,
            "giris_saati": giris_saati,
            "detay": f"Son: {son_islem} | {cihaz}",
            "aktif": True,
            "durum": "AKTIF OTURUM",
        })
        seen_keys.add((tel, ip, giris_saati[:16]))

    past_items = []
    for r in hist_rows:
        tel = str(r["hedef"] or "")
        ip = str(r["ip_adresi"] or "-")
        ts = float(r["zaman"] or 0)
        giris_saati = datetime.fromtimestamp(ts, tz=tr_tz).strftime("%Y-%m-%d %H:%M:%S") if ts else "-"
        if (tel, ip, giris_saati[:16]) in seen_keys:
            continue
        seen_keys.add((tel, ip, giris_saati[:16]))
        ad = r["ad_soyad"] or "Kullanici"
        kullanici_etiket = f"{ad} ({tel})" if tel else ad
        tur_etiket = "Kurtarma Girisi" if r["tur"] == "RECOVERY" else "Web Girisi"
        past_items.append({
            "kullanici": kullanici_etiket,
            "ip_adresi": ip,
            "giris_saati": giris_saati,
            "detay": tur_etiket,
            "aktif": False,
            "durum": "Gecmis Giris",
        })

    items = (active_items + past_items)[:limit]
    return {
        "active_sessions": active_count,
        "total_shown": len(items),
        "logins": items,
    }

def set_admin_api_key(new_key: str) -> bool:
    """Admin API anahtarını günceller."""
    if not new_key or len(new_key.strip()) < 8:
        return False
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('admin_api_key', ?)", (new_key.strip(),))
    conn.commit()
    conn.close()
    return True

def urun_ekle(kod: str, ad: str, kategori: str = "Donanım", fiyat: float = 0.0, stok: int = 0, kritik_stok: int = 5, aciklama: str = "") -> dict:
    """Yeni donanım/ürün ekler ve başlangıç stok kaydını tutar."""
    kod = str(kod).strip().upper()
    ad = str(ad).strip()
    kategori = str(kategori).strip() or "Donanım"
    aciklama = str(aciklama).strip()
    
    if not kod:
        return {"success": False, "error": "Ürün kodu boş bırakılamaz."}
    if not ad:
        return {"success": False, "error": "Ürün adı boş bırakılamaz."}
    
    try:
        fiyat = max(0.0, float(fiyat))
        stok = max(0, int(stok))
        kritik_stok = max(0, int(kritik_stok))
    except (ValueError, TypeError):
        return {"success": False, "error": "Fiyat veya stok sayısal bir değer olmalıdır."}
        
    conn = get_connection()
    cursor = conn.cursor()
    
    # Kod tekil mi?
    cursor.execute("SELECT id FROM urunler WHERE kod = ?", (kod,))
    if cursor.fetchone():
        conn.close()
        return {"success": False, "error": f"'{kod}' kodlu bir ürün zaten mevcut!"}
        
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO urunler (kod, ad, kategori, fiyat, stok, kritik_stok, aciklama, olusturma_tarihi, guncelleme_tarihi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (kod, ad, kategori, fiyat, stok, kritik_stok, aciklama, simdi, simdi))
    
    urun_id = cursor.lastrowid
    
    # Başlangıç stoğu varsa stok hareketine kaydet
    if stok > 0:
        cursor.execute("""
            INSERT INTO stok_hareketleri (urun_id, islem_turu, miktar, onceki_stok, yeni_stok, aciklama, tarih)
            VALUES (?, 'GIRIS', ?, 0, ?, 'İlk Stok Girişi', ?)
        """, (urun_id, stok, stok, simdi))
        
    conn.commit()
    conn.close()
    
    return {
        "success": True,
        "urun_id": urun_id,
        "kod": kod,
        "ad": ad,
        "stok": stok,
        "fiyat": fiyat
    }

def urun_guncelle(urun_id: int, ad: str = None, kategori: str = None, fiyat: float = None, kritik_stok: int = None, aciklama: str = None) -> dict:
    """Ürün temel bilgilerini günceller (stok doğrudan bu fonksiyondan değil, denetim defteriyle güncellenir)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM urunler WHERE id = ?", (urun_id,))
    urun = cursor.fetchone()
    if not urun:
        conn.close()
        return {"success": False, "error": "Ürün bulunamadı."}
        
    yeni_ad = str(ad).strip() if ad is not None else urun['ad']
    yeni_kat = str(kategori).strip() if kategori is not None else urun['kategori']
    yeni_ack = str(aciklama).strip() if aciklama is not None else urun['aciklama']
    
    try:
        yeni_fiyat = float(fiyat) if fiyat is not None else urun['fiyat']
        yeni_kritik = int(kritik_stok) if kritik_stok is not None else urun['kritik_stok']
    except (ValueError, TypeError):
        conn.close()
        return {"success": False, "error": "Fiyat ve kritik stok sayısal olmalıdır."}
        
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        UPDATE urunler 
        SET ad = ?, kategori = ?, fiyat = ?, kritik_stok = ?, aciklama = ?, guncelleme_tarihi = ?
        WHERE id = ?
    """, (yeni_ad, yeni_kat, yeni_fiyat, yeni_kritik, yeni_ack, simdi, urun_id))
    
    conn.commit()
    conn.close()
    return {"success": True, "message": "Ürün bilgileri güncellendi."}

def urun_stok_guncelle(urun_id: int, miktar_degisimi: int, islem_turu: str = "GIRIS", aciklama: str = "") -> dict:
    """
    Ürün stoğunu artırır veya azaltır; stok hareket günlüğüne işler.
    islem_turu: 'GIRIS' (stok artışı), 'CIKIS' (satış/sarfiyat), 'AYARLAMA' (doğrudan stok eşitleme)
    """
    try:
        miktar = int(miktar_degisimi)
    except (ValueError, TypeError):
        return {"success": False, "error": "Miktar tam sayı olmalıdır."}
        
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM urunler WHERE id = ?", (urun_id,))
    urun = cursor.fetchone()
    if not urun:
        conn.close()
        return {"success": False, "error": "Ürün bulunamadı."}
        
    onceki_stok = urun['stok']
    islem_turu = str(islem_turu).upper().strip()
    
    if islem_turu == "GIRIS":
        if miktar <= 0:
            conn.close()
            return {"success": False, "error": "Stok giriş miktarı 0'dan büyük olmalıdır."}
        yeni_stok = onceki_stok + miktar
        kaydedilecek_miktar = miktar
    elif islem_turu == "CIKIS":
        if miktar <= 0:
            conn.close()
            return {"success": False, "error": "Stok çıkış miktarı 0'dan büyük olmalıdır."}
        if onceki_stok < miktar:
            conn.close()
            return {"success": False, "error": f"Yetersiz stok! Mevcut: {onceki_stok}, Çıkılmak istenen: {miktar}"}
        yeni_stok = onceki_stok - miktar
        kaydedilecek_miktar = miktar
    elif islem_turu == "AYARLAMA":
        yeni_stok = max(0, miktar)
        kaydedilecek_miktar = abs(yeni_stok - onceki_stok)
    else:
        conn.close()
        return {"success": False, "error": "Geçersiz işlem türü. (GIRIS, CIKIS veya AYARLAMA olmalı)"}
        
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE urunler SET stok = ?, guncelleme_tarihi = ? WHERE id = ?", (yeni_stok, simdi, urun_id))
    
    cursor.execute("""
        INSERT INTO stok_hareketleri (urun_id, islem_turu, miktar, onceki_stok, yeni_stok, aciklama, tarih)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (urun_id, islem_turu, kaydedilecek_miktar, onceki_stok, yeni_stok, aciklama or f"Stok {islem_turu}", simdi))
    
    conn.commit()
    conn.close()
    
    return {
        "success": True,
        "urun_id": urun_id,
        "ad": urun['ad'],
        "onceki_stok": onceki_stok,
        "yeni_stok": yeni_stok,
        "kritik_uyari": yeni_stok <= urun['kritik_stok']
    }

def urun_sil(urun_id: int) -> dict:
    """Ürünü ve bağlı stok hareketlerini veritabanından kaldırır."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, ad, kod FROM urunler WHERE id = ?", (urun_id,))
    u = cursor.fetchone()
    if not u:
        conn.close()
        return {"success": False, "error": "Ürün bulunamadı."}
        
    cursor.execute("DELETE FROM stok_hareketleri WHERE urun_id = ?", (urun_id,))
    cursor.execute("DELETE FROM urunler WHERE id = ?", (urun_id,))
    conn.commit()
    conn.close()
    return {"success": True, "message": f"'{u['kod']} - {u['ad']}' ürünü silindi."}

def urunleri_listele(kategori: str = None, sadece_kritik: bool = False) -> list:
    """Tüm ürünleri ve stok durumlarını listeler."""
    conn = get_connection()
    cursor = conn.cursor()
    
    sql = "SELECT * FROM urunler WHERE 1=1"
    params = []
    
    if kategori:
        sql += " AND kategori = ?"
        params.append(kategori)
        
    if sadece_kritik:
        sql += " AND stok <= kritik_stok"
        
    sql += " ORDER BY id ASC"
    
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    conn.close()
    
    urunler = []
    for r in rows:
        d = dict(r)
        d['kritik_durum'] = d['stok'] <= d['kritik_stok']
        urunler.append(d)
    return urunler

def urun_getir(urun_id: int) -> dict:
    """ID'ye göre tek ürün detayını döner."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM urunler WHERE id = ?", (urun_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d['kritik_durum'] = d['stok'] <= d['kritik_stok']
    return d

def stok_hareketleri_listele(urun_id: int = None, limit: int = 50) -> list:
    """Stok giriş/çıkış denetim defteri kayıtlarını getirir."""
    conn = get_connection()
    cursor = conn.cursor()
    if urun_id:
        cursor.execute("""
            SELECT sh.*, u.ad as urun_adi, u.kod as urun_kodu
            FROM stok_hareketleri sh
            JOIN urunler u ON sh.urun_id = u.id
            WHERE sh.urun_id = ?
            ORDER BY sh.id DESC LIMIT ?
        """, (urun_id, limit))
    else:
        cursor.execute("""
            SELECT sh.*, u.ad as urun_adi, u.kod as urun_kodu
            FROM stok_hareketleri sh
            JOIN urunler u ON sh.urun_id = u.id
            ORDER BY sh.id DESC LIMIT ?
        """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def envanter_ozeti() -> dict:
    """Üst düzey envanter istatistiklerini hesaplar."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 
            COUNT(*) as toplam_cesit,
            SUM(stok) as toplam_adet,
            SUM(stok * fiyat) as toplam_deger,
            SUM(CASE WHEN stok <= kritik_stok THEN 1 ELSE 0 END) as kritik_adet
        FROM urunler
    """)
    row = cursor.fetchone()
    conn.close()
    return {
        "toplam_cesit": row['toplam_cesit'] or 0,
        "toplam_adet": row['toplam_adet'] or 0,
        "toplam_deger_tl": round(row['toplam_deger'] or 0.0, 2),
        "kritik_urun_sayisi": row['kritik_adet'] or 0
    }

if __name__ == "__main__":
    init_db()
    print("Veritabanı ve Güvenlik Altyapısı Başlatıldı!")
