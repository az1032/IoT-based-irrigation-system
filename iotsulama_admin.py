"""
IoT Sulama - Masaustu Sunucu, Kullanici, Envanter ve Guvenlik Yonetim Uygulamasi (PyQt6)
- Modern koyu tema (Catppuccin Mocha) arayuz sablonu baz alinarak tasarlandi.
- Arka planda internet kopma/degisimlerini izleyip yeni IP adresini otomatik olarak
  sunucu Nginx beyaz listesine (whitelist) ekler ve eski IP'yi siler.
- Siteye ve sunucuya fazla istek gonderip ban yiyen IP'leri canli olarak listeler ve yonetir.
"""

import os
import sys
import json
import time
import threading
import requests
from datetime import datetime

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
    QPushButton, QLabel, QStackedWidget, QFrame, QMessageBox, QLineEdit,
    QCheckBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QSpinBox, QDoubleSpinBox, QDialog, QFormLayout, QComboBox, QSystemTrayIcon,
    QMenu, QScrollArea, QTextEdit
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont, QBrush, QPen, QAction


APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
RESOURCE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
BASE_DIR = APP_DIR
CONFIG_FILE = os.path.join(APP_DIR, "admin_config.json")


def config_yukle() -> dict:
    """Baglanti ve uygulama ayarlarini admin_config.json dosyasindan yukler."""
    varsayilan = {
        "server_url": "http://127.0.0.1:8080",
        "admin_api_key": "",
        "whitelist_sync_token": "",
        "auto_sync_interval_sec": 20,
        "minimize_to_tray": True,
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    varsayilan.update(data)
        except Exception:
            pass
    varsayilan["server_url"] = str(varsayilan.get("server_url", "")).rstrip("/")
    return varsayilan


def config_kaydet(cfg: dict) -> bool:
    """Ayarlari admin_config.json dosyasina yazar."""
    try:
        temiz = {
            "server_url": str(cfg.get("server_url", "")).strip().rstrip("/"),
            "admin_api_key": str(cfg.get("admin_api_key", "")).strip(),
            "whitelist_sync_token": str(cfg.get("whitelist_sync_token", "")).strip(),
            "auto_sync_interval_sec": max(10, min(300, int(cfg.get("auto_sync_interval_sec", 20)))),
            "minimize_to_tray": bool(cfg.get("minimize_to_tray", True)),
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(temiz, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def create_app_icon() -> QIcon:
    """Sitenin yesil filiz logosunu (icon-192.png / fallback cizim) uygulama ikonu yapar."""
    for base in (RESOURCE_DIR, APP_DIR):
        icon_png = os.path.join(base, "public", "icon-192.png")
        if os.path.exists(icon_png):
            return QIcon(icon_png)
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#dcfce7"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)
    p.setPen(QPen(QColor("#15803d"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(32, 47, 32, 29)
    p.drawArc(20, 20, 12, 12, 0, 180 * 16)
    p.drawArc(32, 26, 12, 12, 0, 180 * 16)
    p.end()
    return QIcon(pix)


# --- CATPPUCCIN MOCHA KOYU TEMA TASARIMI ---
STYLE_SHEET = """
QMainWindow, QDialog { background-color: #1e1e2e; color: #cdd6f4; }
QWidget { color: #cdd6f4; font-family: 'Segoe UI', Arial, sans-serif; }
QFrame#Sidebar { background-color: #181825; border-right: 2px solid #313244; }
QFrame#TopBar { background-color: #181825; border-bottom: 2px solid #313244; }
QFrame#BottomBar { background-color: #181825; border-top: 1px solid #313244; min-height: 32px; max-height: 32px; }

QPushButton#SidebarBtn {
    background-color: transparent;
    color: #cdd6f4;
    text-align: left;
    padding: 12px 18px;
    border: none;
    border-left: 4px solid transparent;
    border-radius: 0px;
    font-weight: bold;
    font-size: 13px;
}
QPushButton#SidebarBtn:hover {
    background-color: #313244;
    border-left: 4px solid #89b4fa;
}
QPushButton#SidebarBtn[active="true"] {
    background-color: #313244;
    color: #89b4fa;
    border-left: 4px solid #89b4fa;
}

QPushButton#NavBtn {
    background-color: #313244;
    color: #cdd6f4;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: bold;
    font-size: 12px;
}
QPushButton#NavBtn:hover { background-color: #45475a; }

QPushButton#PrimaryBtn {
    background-color: #89b4fa;
    color: #11111b;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: bold;
    font-size: 12px;
}
QPushButton#PrimaryBtn:hover { background-color: #b4befe; }

QPushButton#SuccessBtn {
    background-color: #a6e3a1;
    color: #11111b;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: bold;
    font-size: 12px;
}
QPushButton#SuccessBtn:hover { background-color: #94e2d5; }

QPushButton#ActionBtn {
    background-color: #45475a;
    color: #cdd6f4;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: bold;
    font-size: 12px;
}
QPushButton#ActionBtn:hover { background-color: #585b70; }

QPushButton#CancelBtn {
    background-color: #f38ba8;
    color: #11111b;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: bold;
    font-size: 12px;
}
QPushButton#CancelBtn:hover { background-color: #eba0ac; }

QFrame#Card {
    background-color: #181825;
    border: 1px solid #313244;
    border-radius: 10px;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit {
    background-color: #11111b;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 6px;
    padding: 7px 10px;
    font-size: 12px;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus {
    border: 1px solid #89b4fa;
}

QTableWidget {
    background-color: #11111b;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 6px;
    gridline-color: #1e1e2e;
    selection-background-color: #313244;
    selection-color: #89b4fa;
}
QTableWidget::item { padding: 6px; }
QHeaderView::section {
    background-color: #181825;
    color: #cdd6f4;
    font-weight: bold;
    border: 1px solid #313244;
    padding: 7px;
    font-size: 12px;
}

QCheckBox { color: #cdd6f4; font-size: 12px; spacing: 8px; }
QLabel#PageTitle { font-size: 20px; font-weight: bold; color: #cdd6f4; }
QLabel#SectionTitle { font-size: 14px; font-weight: bold; color: #89b4fa; }
QLabel#MutedText { font-size: 12px; color: #a6adc8; }
"""


class ApiClient:
    """Sunucu HTTPS API istemcisi (otomatik 403 beyaz liste kurtarma destekli)."""

    def __init__(self, cfg: dict):
        self._lock = threading.Lock()
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "IoTSulama-DesktopAdmin/1.0"})
        self.update_config(cfg)

    def update_config(self, cfg: dict):
        with self._lock:
            self.server_url = str(cfg.get("server_url", "")).strip().rstrip("/")
            self.admin_api_key = str(cfg.get("admin_api_key", "")).strip()
            self.whitelist_sync_token = str(cfg.get("whitelist_sync_token", "")).strip()

    def get_public_ip(self) -> str:
        """Bilgisayarin mevcut dis IP adresini ogrenir."""
        for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
            try:
                r = requests.get(url, timeout=5)
                if r.status_code == 200:
                    ip = r.text.strip()
                    if ip and len(ip) <= 45:
                        return ip
            except Exception:
                continue
        return ""

    def sync_whitelist(self) -> dict:
        """Mevcut IP adresini sunucu Nginx beyaz listesine senkronize eder."""
        with self._lock:
            url = f"{self.server_url}/api/whitelist/sync"
            token = self.whitelist_sync_token
        if not self.server_url or not token:
            return {"success": False, "error": "Sunucu URL veya Whitelist Sync Token tanimli degil."}
        try:
            resp = self.session.post(
                url,
                headers={"X-Whitelist-Token": token, "Content-Type": "application/json"},
                json={},
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"success": False, "error": f"HTTP {resp.status_code} yaniti cozumlenemedi."}
            data["_http_status"] = resp.status_code
            return data
        except requests.exceptions.RequestException as e:
            return {"success": False, "error": f"Sunucuya ulasilamadi: {e}", "_network_error": True}

    def request(self, method: str, endpoint: str, data: dict = None, allow_auto_whitelist: bool = True) -> dict:
        """Admin API istegi gonderir; 403 alinirsa otomatik beyaz liste yenileyip tekrar dener."""
        with self._lock:
            base = self.server_url
            key = self.admin_api_key
            wl_token = self.whitelist_sync_token

        if not base or not key:
            return {"success": False, "error": "Sunucu URL veya Admin API Key ayarlanmamis."}

        url = f"{base}{endpoint}"
        headers = {"X-Admin-Key": key, "Content-Type": "application/json"}
        try:
            resp = self.session.request(method.upper(), url, headers=headers, json=data, timeout=10)
            if resp.status_code == 403 and allow_auto_whitelist and wl_token:
                sync_res = self.sync_whitelist()
                if sync_res.get("success"):
                    time.sleep(0.35)
                    resp = self.session.request(method.upper(), url, headers=headers, json=data, timeout=10)
                else:
                    return {
                        "success": False,
                        "error": f"IP erisimi engellendi (403) ve otomatik beyaz liste yenilenemedi: {sync_res.get('error')}",
                        "_http_status": 403,
                    }

            try:
                parsed = resp.json()
            except Exception:
                parsed = {"success": False, "error": f"HTTP {resp.status_code} hatasi"}
            parsed["_http_status"] = resp.status_code
            return parsed
        except requests.exceptions.RequestException as e:
            return {"success": False, "error": f"Baglanti hatasi: {e}", "_network_error": True}


class ApiWorker(QThread):
    """GUI'yi dondurmadan arka planda API cagrisi yapar."""
    finished_signal = pyqtSignal(dict)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
            if not isinstance(res, dict):
                res = {"success": True, "data": res}
        except Exception as e:
            res = {"success": False, "error": str(e)}
        self.finished_signal.emit(res)


class IpWatcherThread(QThread):
    """
    Baglanti kopmasi veya internet/IP degisimi oldugunda otomatik olarak
    yeni IP adresini beyaz listeye kaydedip eski IP'yi sunucudan silen izleyici.
    """
    ip_synced = pyqtSignal(dict)
    connection_state = pyqtSignal(bool, str)

    def __init__(self, client: ApiClient, interval_sec: int = 20):
        super().__init__()
        self.client = client
        self.interval_sec = max(10, int(interval_sec))
        self._running = True
        self._force_event = threading.Event()
        self.last_synced_ip = ""
        self.was_offline = False

    def set_interval(self, sec: int):
        self.interval_sec = max(10, min(300, int(sec)))
        self._force_event.set()

    def trigger_now(self):
        self._force_event.set()

    def stop(self):
        self._running = False
        self._force_event.set()
        self.wait(3000)

    def _do_sync(self, reason: str):
        res = self.client.sync_whitelist()
        if res.get("success"):
            new_ip = res.get("new_ip", "")
            self.last_synced_ip = new_ip or self.last_synced_ip
            self.was_offline = False
            res["reason"] = reason
            self.ip_synced.emit(res)
            self.connection_state.emit(True, f"Bagli ({self.last_synced_ip})")
        else:
            if res.get("_network_error"):
                self.was_offline = True
            self.connection_state.emit(False, res.get("error", "Senkronizasyon hatasi"))
            res["reason"] = reason
            self.ip_synced.emit(res)

    def run(self):
        # Acilista yalniz token tanimliysa beyaz listeyi senkronize et
        if self.client.whitelist_sync_token and self.client.server_url:
            self._do_sync("startup")

        while self._running:
            self._force_event.wait(timeout=self.interval_sec)
            if not self._running:
                break

            forced = self._force_event.is_set()
            self._force_event.clear()

            if forced:
                self._do_sync("manual")
                continue

            current_ip = self.client.get_public_ip()
            if not current_ip:
                self.was_offline = True
                self.connection_state.emit(False, "Internet baglantisi yok / koptu")
                continue

            if self.was_offline:
                self._do_sync("reconnect")
            elif current_ip != self.last_synced_ip:
                self._do_sync("ip_changed")
            else:
                self.connection_state.emit(True, f"Bagli ({current_ip})")


def make_stat_card(title: str, initial_val: str = "-", accent: str = "#89b4fa") -> tuple:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(6)
    lbl_title = QLabel(title)
    lbl_title.setStyleSheet("color: #a6adc8; font-size: 12px; font-weight: bold;")
    lbl_val = QLabel(initial_val)
    lbl_val.setStyleSheet(f"color: {accent}; font-size: 22px; font-weight: bold;")
    lay.addWidget(lbl_title)
    lay.addWidget(lbl_val)
    return card, lbl_val


def setup_table(table: QTableWidget, headers: list):
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(False)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)


class KullaniciEkleDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Yeni Kullanici Ekle (SMS Onaysiz)")
        self.setMinimumWidth(420)
        self.setStyleSheet(STYLE_SHEET)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        form = QFormLayout()
        self.inp_ad = QLineEdit()
        self.inp_ad.setPlaceholderText("Orn: Ahmet Yilmaz")
        self.inp_tel = QLineEdit()
        self.inp_tel.setPlaceholderText("05XX XXX XX XX")
        self.inp_sifre = QLineEdit()
        self.inp_sifre.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_sifre.setPlaceholderText("En az 4 karakter")
        form.addRow("Ad Soyad:", self.inp_ad)
        form.addRow("Telefon:", self.inp_tel)
        form.addRow("Sifre:", self.inp_sifre)
        lay.addLayout(form)

        btns = QHBoxLayout()
        b_cancel = QPushButton("Iptal")
        b_cancel.setObjectName("CancelBtn")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Kullaniciyi Olustur")
        b_ok.setObjectName("PrimaryBtn")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_cancel)
        btns.addWidget(b_ok)
        lay.addLayout(btns)


class UrunDialog(QDialog):
    def __init__(self, parent=None, urun: dict = None):
        super().__init__(parent)
        self.urun = urun
        self.setWindowTitle("Urunu Duzenle" if urun else "Yeni Urun Ekle")
        self.setMinimumWidth(460)
        self.setStyleSheet(STYLE_SHEET)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        form = QFormLayout()
        self.inp_kod = QLineEdit(urun.get("kod", "") if urun else "")
        if urun:
            self.inp_kod.setReadOnly(True)
        self.inp_ad = QLineEdit(urun.get("ad", "") if urun else "")
        self.inp_kat = QLineEdit(urun.get("kategori", "Donanim") if urun else "Donanim")
        self.inp_fiyat = QDoubleSpinBox()
        self.inp_fiyat.setRange(0.0, 10_000_000.0)
        self.inp_fiyat.setDecimals(2)
        self.inp_fiyat.setValue(float(urun.get("fiyat", 0.0)) if urun else 0.0)
        self.inp_stok = QSpinBox()
        self.inp_stok.setRange(0, 1_000_000)
        self.inp_stok.setValue(int(urun.get("stok", 0)) if urun else 0)
        if urun:
            self.inp_stok.setEnabled(False)
        self.inp_kritik = QSpinBox()
        self.inp_kritik.setRange(0, 100_000)
        self.inp_kritik.setValue(int(urun.get("kritik_stok", 5)) if urun else 5)
        self.inp_ack = QLineEdit(urun.get("aciklama", "") if urun else "")

        form.addRow("Urun Kodu:", self.inp_kod)
        form.addRow("Urun Adi:", self.inp_ad)
        form.addRow("Kategori:", self.inp_kat)
        form.addRow("Birim Fiyat (TL):", self.inp_fiyat)
        if not urun:
            form.addRow("Baslangic Stogu:", self.inp_stok)
        form.addRow("Kritik Stok Esigi:", self.inp_kritik)
        form.addRow("Aciklama:", self.inp_ack)
        lay.addLayout(form)

        btns = QHBoxLayout()
        b_cancel = QPushButton("Iptal")
        b_cancel.setObjectName("CancelBtn")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Kaydet")
        b_ok.setObjectName("PrimaryBtn")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_cancel)
        btns.addWidget(b_ok)
        lay.addLayout(btns)


class StokHareketDialog(QDialog):
    def __init__(self, parent, hareketler: list):
        super().__init__(parent)
        self.setWindowTitle("Stok Hareketleri Denetim Defteri")
        self.resize(760, 460)
        self.setStyleSheet(STYLE_SHEET)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        tbl = QTableWidget()
        setup_table(tbl, ["ID", "Kod", "Urun Adi", "Islem", "Miktar", "Onceki", "Yeni", "Aciklama", "Tarih"])
        tbl.setRowCount(len(hareketler))
        for r, h in enumerate(hareketler):
            vals = [
                str(h.get("id", "")),
                str(h.get("urun_kodu", "")),
                str(h.get("urun_adi", "")),
                str(h.get("islem_turu", "")),
                str(h.get("miktar", "")),
                str(h.get("onceki_stok", "")),
                str(h.get("yeni_stok", "")),
                str(h.get("aciklama", "")),
                str(h.get("tarih", "")),
            ]
            for c, v in enumerate(vals):
                tbl.setItem(r, c, QTableWidgetItem(v))
        lay.addWidget(tbl)
        btn = QPushButton("Kapat")
        btn.setObjectName("ActionBtn")
        btn.clicked.connect(self.accept)
        lay.addWidget(btn)


class IoTSulamaAdminApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = config_yukle()
        self.client = ApiClient(self.cfg)
        self._active_workers = []
        self._last_products = []
        self._last_users = []
        self._last_security_res = None
        self._really_quit = False

        self.app_icon = create_app_icon()
        self.setWindowIcon(self.app_icon)
        self.setWindowTitle("IoT Sulama - Sunucu, Envanter & Guvenlik Merkezi")
        self.resize(1160, 740)
        self.setStyleSheet(STYLE_SHEET)

        self._build_ui()
        self._setup_tray()
        self._start_ip_watcher()

        # Baslangicta yapilandirma varsa verileri yukle, yoksa Ayarlar sayfasini ac
        if self.cfg.get("admin_api_key"):
            QTimer.singleShot(350, self.refresh_current_page)
        else:
            self.stack.setCurrentIndex(6)
            for i, b in enumerate(self.sidebar_buttons):
                b.setProperty("active", i == 6)
                b.style().unpolish(b)
                b.style().polish(b)
            self.lbl_conn_status.setStyleSheet("color: #f9e2af; font-size: 11px; font-weight: bold;")
            self.lbl_conn_status.setText(
                "Durum: Kurulum bekleniyor - Ayarlar sekmesinden Sunucu URL ve Anahtarlari girin"
            )
            self.lbl_ip_pill.setText("Kurulum Gerekli")

    def _run_async(self, fn, callback, *args, **kwargs):
        worker = ApiWorker(fn, *args, **kwargs)
        self._active_workers.append(worker)

        def _done(res):
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            callback(res)

        worker.finished_signal.connect(_done)
        worker.start()

    # ---------------- UI KURULUMU ----------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # 1. TopBar
        self.top_bar = QFrame()
        self.top_bar.setObjectName("TopBar")
        top_lay = QHBoxLayout(self.top_bar)
        top_lay.setContentsMargins(16, 10, 16, 10)
        top_lay.setSpacing(10)

        lbl_logo = QLabel()
        lbl_logo.setFixedSize(30, 30)
        lbl_logo.setPixmap(self.app_icon.pixmap(30, 30))
        top_lay.addWidget(lbl_logo)

        lbl_brand = QLabel("IoT Sulama Yonetim Merkezi")
        lbl_brand.setStyleSheet("font-size: 16px; font-weight: bold; color: #a6e3a1;")
        top_lay.addWidget(lbl_brand)
        top_lay.addStretch()

        self.lbl_ip_pill = QLabel("Beyaz Liste: Bekleniyor...")
        self.lbl_ip_pill.setStyleSheet(
            "background-color: #313244; color: #f9e2af; padding: 5px 12px; "
            "border-radius: 12px; font-size: 12px; font-weight: bold;"
        )
        top_lay.addWidget(self.lbl_ip_pill)

        btn_sync = QPushButton("IP Senkronize Et")
        btn_sync.setObjectName("SuccessBtn")
        btn_sync.clicked.connect(lambda: self.watcher.trigger_now())
        top_lay.addWidget(btn_sync)

        btn_refresh = QPushButton("Yenile")
        btn_refresh.setObjectName("NavBtn")
        btn_refresh.clicked.connect(self.refresh_current_page)
        top_lay.addWidget(btn_refresh)

        root_lay.addWidget(self.top_bar)

        # 2. Orta Alan (Sol Sidebar + Sag StackedWidget)
        body = QWidget()
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(220)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(0, 14, 0, 14)
        sb_lay.setSpacing(4)

        self.sidebar_buttons = []
        nav_items = [
            "Genel Bakis",
            "Kullanicilar",
            "Urun & Envanter",
            "Iletisim Talepleri",
            "Guvenlik & Banlar",
            "Giris Kayitlari",
            "Ayarlar",
        ]
        for idx, title in enumerate(nav_items):
            b = QPushButton(title)
            b.setObjectName("SidebarBtn")
            b.setProperty("active", idx == 0)
            b.clicked.connect(lambda _chk, i=idx: self.switch_page(i))
            sb_lay.addWidget(b)
            self.sidebar_buttons.append(b)

        sb_lay.addStretch()
        lbl_sb_foot = QLabel("HTTPS + IP Beyaz Liste\nOtomatik Koruma Aktif")
        lbl_sb_foot.setStyleSheet("color: #6c7086; font-size: 11px; padding: 12px 18px;")
        sb_lay.addWidget(lbl_sb_foot)

        body_lay.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_overview_page())
        self.stack.addWidget(self._build_users_page())
        self.stack.addWidget(self._build_inventory_page())
        self.stack.addWidget(self._build_requests_page())
        self.stack.addWidget(self._build_security_page())
        self.stack.addWidget(self._build_logins_page())
        self.stack.addWidget(self._build_settings_page())
        body_lay.addWidget(self.stack, 1)

        root_lay.addWidget(body, 1)

        # 3. BottomBar
        self.bottom_bar = QFrame()
        self.bottom_bar.setObjectName("BottomBar")
        bot_lay = QHBoxLayout(self.bottom_bar)
        bot_lay.setContentsMargins(16, 0, 16, 0)
        self.lbl_conn_status = QLabel("Durum: Baslatiliyor...")
        self.lbl_conn_status.setStyleSheet("color: #a6adc8; font-size: 11px;")
        self.lbl_server_foot = QLabel(f"Sunucu: {self.cfg['server_url']}")
        self.lbl_server_foot.setStyleSheet("color: #a6adc8; font-size: 11px;")
        self.lbl_last_sync = QLabel("Son IP Senkronu: -")
        self.lbl_last_sync.setStyleSheet("color: #a6adc8; font-size: 11px;")
        bot_lay.addWidget(self.lbl_conn_status)
        bot_lay.addStretch()
        bot_lay.addWidget(self.lbl_server_foot)
        bot_lay.addSpacing(20)
        bot_lay.addWidget(self.lbl_last_sync)
        root_lay.addWidget(self.bottom_bar)

    def switch_page(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.sidebar_buttons):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_current_page()

    # ---------------- SAYFA 0: GENEL BAKIS ----------------
    def _build_overview_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        lbl = QLabel("Sistem Genel Bakisi")
        lbl.setObjectName("PageTitle")
        lay.addWidget(lbl)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        c1, self.ov_users_val = make_stat_card("Kayitli Kullanici", "-", "#89b4fa")
        c2, self.ov_inv_val = make_stat_card("Envanter Degeri", "-", "#a6e3a1")
        c3, self.ov_irrig_val = make_stat_card("Bugunku Sulama", "-", "#f9e2af")
        c4, self.ov_bans_val = make_stat_card("Aktif Banli IP", "-", "#f38ba8")
        for c in (c1, c2, c3, c4):
            cards.addWidget(c)
        lay.addLayout(cards)

        lbl_w = QLabel("Canli Kuyu Durumlari")
        lbl_w.setObjectName("SectionTitle")
        lay.addWidget(lbl_w)
        self.tbl_wells = QTableWidget()
        setup_table(self.tbl_wells, ["ID", "Kuyu Adi", "Konum", "Pompa", "Baglanti", "Voltaj", "Akim", "Sinyal"])
        self.tbl_wells.setMaximumHeight(200)
        lay.addWidget(self.tbl_wells)

        lbl_h = QLabel("Son Sulama Hareketleri")
        lbl_h.setObjectName("SectionTitle")
        lay.addWidget(lbl_h)
        self.tbl_history = QTableWidget()
        setup_table(self.tbl_history, ["ID", "Baslangic", "Baslatan", "Plan (Dk)", "Gerceklesen (Sn)", "Durum"])
        lay.addWidget(self.tbl_history, 1)
        return w

    def _load_overview(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/sistem"), self._on_overview_sistem)
        self._run_async(lambda: self.client.request("GET", "/api/admin/kullanicilar"), self._on_overview_users)
        self._run_async(lambda: self.client.request("GET", "/api/admin/ozet"), self._on_overview_inv)
        self._run_async(lambda: self.client.request("GET", "/api/admin/guvenlik/banlar"), self._on_overview_bans)

    def _on_overview_sistem(self, res: dict):
        if not res.get("success"):
            return
        sn = int(res.get("bugun_toplam_saniye", 0) or 0)
        self.ov_irrig_val.setText(f"{round(sn / 60)} Dk")

        kuyular = res.get("kuyular", [])
        self.tbl_wells.setRowCount(len(kuyular))
        for r, k in enumerate(kuyular):
            vals = [
                str(k.get("id", "")),
                str(k.get("kuyu_adi", "")),
                str(k.get("konum", "")),
                "ACIK" if k.get("pompa_acik") else "KAPALI",
                "Cevrimici" if k.get("kuyu_cevrimici") else "Cevrimdisi",
                f"{k.get('voltaj', 0)} V",
                f"{k.get('akim', 0)} A",
                f"%{k.get('sinyal_gucu', 0)}",
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 3:
                    item.setForeground(QColor("#a6e3a1" if k.get("pompa_acik") else "#a6adc8"))
                self.tbl_wells.setItem(r, c, item)

        logs = res.get("son_kayitlar", [])
        self.tbl_history.setRowCount(len(logs))
        for r, s in enumerate(logs):
            vals = [
                str(s.get("id", "")),
                str(s.get("baslangic_zamani", "")),
                str(s.get("tetikleyen", "")),
                str(s.get("istenen_sure_dk", "")),
                str(s.get("gerceklesen_sure_sn", "")),
                str(s.get("durum", "")),
            ]
            for c, v in enumerate(vals):
                self.tbl_history.setItem(r, c, QTableWidgetItem(v))

    def _on_overview_users(self, res: dict):
        if res.get("success"):
            self.ov_users_val.setText(str(len(res.get("kullanicilar", []))))

    def _on_overview_inv(self, res: dict):
        if res.get("success"):
            oz = res.get("ozet", {})
            self.ov_inv_val.setText(f"{oz.get('toplam_deger_tl', 0):,.0f} TL")

    def _on_overview_bans(self, res: dict):
        if res.get("success"):
            f2b = res.get("fail2ban", {})
            n_info = f2b.get("nginx_limit_req", {})
            s_info = f2b.get("sshd", {})
            b_nginx = len(n_info.get("banned_ips", []))
            b_ssh = len(s_info.get("banned_ips", []))
            app_locks = sum(1 for a in res.get("app_lockouts", []) if a.get("aktif_kilit"))
            aktif = b_nginx + b_ssh + app_locks
            toplam = int(n_info.get("total_banned", 0) or 0) + int(s_info.get("total_banned", 0) or 0)
            self.ov_bans_val.setText(f"{aktif} (Top: {toplam})" if toplam > 0 else str(aktif))

    # ---------------- SAYFA 1: KULLANICILAR ----------------
    def _build_users_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("Kullanici Yonetimi (SMS Onaysiz)")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()
        btn_add = QPushButton("Yeni Kullanici Ekle")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.clicked.connect(self._user_add)
        top.addWidget(btn_add)
        lay.addLayout(top)

        self.tbl_users = QTableWidget()
        setup_table(self.tbl_users, ["ID", "Ad Soyad", "Telefon", "Rol", "Aktif Oturum", "Kayit Tarihi"])
        lay.addWidget(self.tbl_users, 1)

        acts = QHBoxLayout()
        for label, obj_name, handler in [
            ("Sifre Degistir", "ActionBtn", self._user_change_pass),
            ("Telefon Guncelle", "ActionBtn", self._user_change_phone),
            ("Kurtarma Kodu Yenile", "ActionBtn", self._user_regen_recovery),
            ("Kullaniciyi Sil", "CancelBtn", self._user_delete),
        ]:
            b = QPushButton(label)
            b.setObjectName(obj_name)
            b.clicked.connect(handler)
            acts.addWidget(b)
        acts.addStretch()
        lay.addLayout(acts)
        return w

    def _load_users(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/kullanicilar"), self._on_users_loaded)

    def _on_users_loaded(self, res: dict):
        if not res.get("success"):
            QMessageBox.warning(self, "Hata", res.get("error", "Kullanicilar alinamadi."))
            return
        users = res.get("kullanicilar", [])
        self._last_users = users
        self.tbl_users.setRowCount(len(users))
        for r, u in enumerate(users):
            vals = [
                str(u.get("id", "")),
                str(u.get("ad_soyad", "")),
                str(u.get("telefon", "")),
                str(u.get("rol", "")),
                str(u.get("aktif_oturum_sayisi", 0)),
                str(u.get("olusturma_tarihi", "")),
            ]
            for c, v in enumerate(vals):
                self.tbl_users.setItem(r, c, QTableWidgetItem(v))

    def _selected_user(self):
        row = self.tbl_users.currentRow()
        if row < 0 or row >= len(self._last_users):
            QMessageBox.information(self, "Secim Yok", "Lutfen tablodan bir kullanici secin.")
            return None
        return self._last_users[row]

    def _user_add(self):
        dlg = KullaniciEkleDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = {
                "ad_soyad": dlg.inp_ad.text().strip(),
                "telefon": dlg.inp_tel.text().strip(),
                "sifre": dlg.inp_sifre.text().strip(),
            }
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/kullanicilar/ekle", payload),
                self._on_user_created,
            )

    def _on_user_created(self, res: dict):
        if res.get("success"):
            QMessageBox.information(
                self,
                "Kullanici Olusturuldu",
                f"Ad Soyad: {res.get('ad_soyad')}\n"
                f"Telefon: {res.get('telefon')}\n"
                f"Kurtarma Kodu: {res.get('kurtarma_kodu')}\n\n"
                "Not: Bu kurtarma kodunu kullaniciya iletebilirsiniz.",
            )
            self._load_users()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Kullanici eklenemedi."))

    def _user_change_pass(self):
        u = self._selected_user()
        if not u:
            return
        from PyQt6.QtWidgets import QInputDialog
        sifre, ok = QInputDialog.getText(
            self, "Sifre Degistir", f"{u['ad_soyad']} icin yeni sifre (en az 4 karakter):", QLineEdit.EchoMode.Password
        )
        if ok and sifre:
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/kullanicilar/sifre", {"kullanici_id": u["id"], "yeni_sifre": sifre}),
                lambda r: self._after_user_action(r, "Kullanici sifresi guncellendi (eski oturumlar kapatildi)."),
            )

    def _user_change_phone(self):
        u = self._selected_user()
        if not u:
            return
        from PyQt6.QtWidgets import QInputDialog
        tel, ok = QInputDialog.getText(
            self, "Telefon Guncelle", f"{u['ad_soyad']} (Eski: {u['telefon']}) icin yeni telefon:", text=u["telefon"]
        )
        if ok and tel:
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/kullanicilar/telefon", {"kullanici_id": u["id"], "yeni_telefon": tel}),
                lambda r: self._after_user_action(r, "Telefon numarasi guncellendi."),
            )

    def _user_regen_recovery(self):
        u = self._selected_user()
        if not u:
            return
        self._run_async(
            lambda: self.client.request("POST", "/api/admin/kullanicilar/kurtarma-yenile", {"kullanici_id": u["id"]}),
            self._on_recovery_regenerated,
        )

    def _on_recovery_regenerated(self, res: dict):
        if res.get("success"):
            QMessageBox.information(
                self, "Yeni Kurtarma Kodu", f"Yeni Kurtarma Anahtari:\n\n{res.get('yeni_kurtarma_kodu')}\n\nEski kod gecersiz kilindi."
            )
            self._load_users()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Kurtarma kodu yenilenemedi."))

    def _user_delete(self):
        u = self._selected_user()
        if not u:
            return
        ans = QMessageBox.question(
            self, "Kullaniciyi Sil", f"'{u['ad_soyad']}' ({u['telefon']}) kalici olarak silinsin mi?"
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/kullanicilar/sil", {"kullanici_id": u["id"]}),
                lambda r: self._after_user_action(r, "Kullanici silindi."),
            )

    def _after_user_action(self, res: dict, ok_msg: str):
        if res.get("success"):
            QMessageBox.information(self, "Basarili", ok_msg)
            self._load_users()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Islem basarisiz."))

    # ---------------- SAYFA 2: URUN & ENVANTER ----------------
    def _build_inventory_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("Urun & Envanter Yonetimi")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()

        self.chk_kritik = QCheckBox("Sadece Kritik Stok")
        self.chk_kritik.stateChanged.connect(lambda: self._load_inventory())
        top.addWidget(self.chk_kritik)

        btn_add = QPushButton("Yeni Urun Ekle")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.clicked.connect(self._inv_add)
        top.addWidget(btn_add)

        btn_logs = QPushButton("Stok Hareketleri")
        btn_logs.setObjectName("ActionBtn")
        btn_logs.clicked.connect(self._inv_show_logs)
        top.addWidget(btn_logs)
        lay.addLayout(top)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        c1, self.inv_cesit = make_stat_card("Urun Cesidi", "-", "#89b4fa")
        c2, self.inv_adet = make_stat_card("Toplam Stok", "-", "#a6e3a1")
        c3, self.inv_deger = make_stat_card("Toplam Deger", "-", "#f9e2af")
        c4, self.inv_kritik = make_stat_card("Kritik Stok", "-", "#f38ba8")
        for c in (c1, c2, c3, c4):
            cards.addWidget(c)
        lay.addLayout(cards)

        self.tbl_inv = QTableWidget()
        setup_table(self.tbl_inv, ["ID", "Kod", "Urun Adi", "Kategori", "Stok", "Kritik", "Fiyat (TL)", "Durum"])
        lay.addWidget(self.tbl_inv, 1)

        acts = QHBoxLayout()
        for label, obj_name, handler in [
            ("Stok Giris (+)", "SuccessBtn", lambda: self._inv_stock("GIRIS")),
            ("Stok Cikis (-)", "ActionBtn", lambda: self._inv_stock("CIKIS")),
            ("Urun Duzenle", "ActionBtn", self._inv_edit),
            ("Urun Sil", "CancelBtn", self._inv_delete),
        ]:
            b = QPushButton(label)
            b.setObjectName(obj_name)
            b.clicked.connect(handler)
            acts.addWidget(b)
        acts.addStretch()
        lay.addLayout(acts)
        return w

    def _load_inventory(self):
        kritik = "1" if self.chk_kritik.isChecked() else "0"
        self._run_async(
            lambda: self.client.request("GET", f"/api/admin/urunler?kritik={kritik}"),
            self._on_inventory_loaded,
        )

    def _on_inventory_loaded(self, res: dict):
        if not res.get("success"):
            QMessageBox.warning(self, "Hata", res.get("error", "Envanter alinamadi."))
            return
        oz = res.get("ozet", {})
        self.inv_cesit.setText(str(oz.get("toplam_cesit", 0)))
        self.inv_adet.setText(str(oz.get("toplam_adet", 0)))
        self.inv_deger.setText(f"{oz.get('toplam_deger_tl', 0):,.2f} TL")
        self.inv_kritik.setText(str(oz.get("kritik_urun_sayisi", 0)))

        urunler = res.get("urunler", [])
        self._last_products = urunler
        self.tbl_inv.setRowCount(len(urunler))
        for r, u in enumerate(urunler):
            is_crit = bool(u.get("kritik_durum"))
            vals = [
                str(u.get("id", "")),
                str(u.get("kod", "")),
                str(u.get("ad", "")),
                str(u.get("kategori", "")),
                str(u.get("stok", 0)),
                str(u.get("kritik_stok", 0)),
                f"{float(u.get('fiyat', 0)):,.2f}",
                "KRITIK" if is_crit else "NORMAL",
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if is_crit:
                    it.setForeground(QColor("#f38ba8"))
                self.tbl_inv.setItem(r, c, it)

    def _selected_product(self):
        row = self.tbl_inv.currentRow()
        if row < 0 or row >= len(self._last_products):
            QMessageBox.information(self, "Secim Yok", "Lutfen tablodan bir urun secin.")
            return None
        return self._last_products[row]

    def _inv_add(self):
        dlg = UrunDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = {
                "kod": dlg.inp_kod.text().strip(),
                "ad": dlg.inp_ad.text().strip(),
                "kategori": dlg.inp_kat.text().strip(),
                "fiyat": dlg.inp_fiyat.value(),
                "stok": dlg.inp_stok.value(),
                "kritik_stok": dlg.inp_kritik.value(),
                "aciklama": dlg.inp_ack.text().strip(),
            }
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/urunler/ekle", payload),
                lambda r: self._after_inv_action(r, "Urun envantere eklendi."),
            )

    def _inv_edit(self):
        u = self._selected_product()
        if not u:
            return
        dlg = UrunDialog(self, urun=u)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = {
                "urun_id": u["id"],
                "ad": dlg.inp_ad.text().strip(),
                "kategori": dlg.inp_kat.text().strip(),
                "fiyat": dlg.inp_fiyat.value(),
                "kritik_stok": dlg.inp_kritik.value(),
                "aciklama": dlg.inp_ack.text().strip(),
            }
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/urunler/guncelle", payload),
                lambda r: self._after_inv_action(r, "Urun bilgileri guncellendi."),
            )

    def _inv_stock(self, islem_turu: str):
        u = self._selected_product()
        if not u:
            return
        from PyQt6.QtWidgets import QInputDialog
        baslik = "Stok Girisi" if islem_turu == "GIRIS" else "Stok Cikisi"
        miktar, ok = QInputDialog.getInt(
            self, baslik, f"{u['ad']} (Mevcut: {u['stok']}) icin miktar:", 1, 1, 100000
        )
        if not ok:
            return
        ack, ok2 = QInputDialog.getText(self, baslik, "Islem aciklamasi (istege bagli):")
        if not ok2:
            return
        self._run_async(
            lambda: self.client.request(
                "POST",
                "/api/admin/urunler/stok",
                {"urun_id": u["id"], "miktar": miktar, "islem_turu": islem_turu, "aciklama": ack},
            ),
            lambda r: self._after_inv_action(r, f"Stok guncellendi. Yeni stok: {r.get('yeni_stok', '-')}"),
        )

    def _inv_delete(self):
        u = self._selected_product()
        if not u:
            return
        ans = QMessageBox.question(self, "Urunu Sil", f"'{u['kod']} - {u['ad']}' silinsin mi?")
        if ans == QMessageBox.StandardButton.Yes:
            self._run_async(
                lambda: self.client.request("POST", "/api/admin/urunler/sil", {"urun_id": u["id"]}),
                lambda r: self._after_inv_action(r, "Urun silindi."),
            )

    def _inv_show_logs(self):
        self._run_async(
            lambda: self.client.request("GET", "/api/admin/stok-hareketleri?limit=60"),
            self._on_inv_logs_loaded,
        )

    def _on_inv_logs_loaded(self, res: dict):
        if res.get("success"):
            dlg = StokHareketDialog(self, res.get("hareketler", []))
            dlg.exec()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Stok hareketleri alinamadi."))

    def _after_inv_action(self, res: dict, ok_msg: str):
        if res.get("success"):
            QMessageBox.information(self, "Basarili", ok_msg)
            self._load_inventory()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Islem basarisiz."))

    # ---------------- SAYFA 3: ILETISIM TALEPLERI ----------------
    def _build_requests_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        lbl = QLabel("Gelen Kesif & Teklif Talepleri")
        lbl.setObjectName("PageTitle")
        lay.addWidget(lbl)

        self.tbl_requests = QTableWidget()
        setup_table(self.tbl_requests, ["ID", "Ad Soyad", "Telefon", "Konum", "Kuyu Sayisi", "IP Adresi", "Tarih"])
        lay.addWidget(self.tbl_requests, 1)
        return w

    def _load_requests(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/talepler"), self._on_requests_loaded)

    def _on_requests_loaded(self, res: dict):
        if not res.get("success"):
            QMessageBox.warning(self, "Hata", res.get("error", "Talepler alinamadi."))
            return
        talepler = res.get("talepler", [])
        self.tbl_requests.setRowCount(len(talepler))
        for r, t in enumerate(talepler):
            vals = [
                str(t.get("id", "")),
                str(t.get("ad_soyad", "")),
                str(t.get("telefon", "")),
                str(t.get("konum", "")),
                str(t.get("kuyu_sayisi", "")),
                str(t.get("ip_adresi", "")),
                str(t.get("olusturma_tarihi", "")),
            ]
            for c, v in enumerate(vals):
                self.tbl_requests.setItem(r, c, QTableWidgetItem(v))

    # ---------------- SAYFA 4: GUVENLIK, BANLAR & BEYAZ LISTE ----------------
    def _build_security_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("Guvenlik, Banli IP'ler & Beyaz Liste")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()

        btn_ban = QPushButton("Manuel IP Banla")
        btn_ban.setObjectName("CancelBtn")
        btn_ban.clicked.connect(self._sec_manual_ban)
        top.addWidget(btn_ban)

        btn_sync = QPushButton("IP'mi Simdi Beyaz Listeye Al")
        btn_sync.setObjectName("SuccessBtn")
        btn_sync.clicked.connect(lambda: self.watcher.trigger_now())
        top.addWidget(btn_sync)
        lay.addLayout(top)

        # Beyaz Liste Bilgi Karti + Gecmis Filtresi
        wl_card = QFrame()
        wl_card.setObjectName("Card")
        wl_lay = QHBoxLayout(wl_card)
        wl_lay.setContentsMargins(14, 10, 14, 10)
        self.lbl_wl_info = QLabel("Sunucu Beyaz Listesi: Yukleniyor...")
        self.lbl_wl_info.setWordWrap(True)
        self.lbl_wl_info.setStyleSheet("color: #a6e3a1; font-size: 12px; font-weight: bold;")
        wl_lay.addWidget(self.lbl_wl_info, 1)

        self.chk_show_history = QCheckBox("Suresi dolan gecmis banlari da goster")
        self.chk_show_history.setChecked(True)
        self.chk_show_history.stateChanged.connect(lambda: self._render_security_tables())
        wl_lay.addWidget(self.chk_show_history)
        lay.addWidget(wl_card)

        # 1. Site (Nginx Rate Limit Fail2Ban)
        h1 = QHBoxLayout()
        self.lbl_sec_nginx = QLabel("Siteye Fazla Istek (nginx-limit-req)  |  Aktif: -  •  Toplam Ban: -")
        self.lbl_sec_nginx.setObjectName("SectionTitle")
        h1.addWidget(self.lbl_sec_nginx)
        h1.addStretch()
        b1 = QPushButton("Secili Nginx Banini Kaldir")
        b1.setObjectName("ActionBtn")
        b1.clicked.connect(lambda: self._sec_unban_from_table(self.tbl_ban_nginx, "nginx-limit-req"))
        h1.addWidget(b1)
        lay.addLayout(h1)

        self.tbl_ban_nginx = QTableWidget()
        setup_table(
            self.tbl_ban_nginx,
            ["#", "Banli IP Adresi", "Banlanma Saati (TR)", "Bitis / Unban Saati", "Kaynak", "Durum"],
        )
        self.tbl_ban_nginx.setMinimumHeight(110)
        lay.addWidget(self.tbl_ban_nginx, 1)

        # 2. Sunucu SSH (Fail2Ban: sshd)
        h2 = QHBoxLayout()
        self.lbl_sec_ssh = QLabel("Sunucu / SSH (sshd)  |  Aktif: -  •  Toplam Ban: -")
        self.lbl_sec_ssh.setObjectName("SectionTitle")
        h2.addWidget(self.lbl_sec_ssh)
        h2.addStretch()
        b2 = QPushButton("Secili SSH Banini Kaldir")
        b2.setObjectName("ActionBtn")
        b2.clicked.connect(lambda: self._sec_unban_from_table(self.tbl_ban_ssh, "sshd"))
        h2.addWidget(b2)
        lay.addLayout(h2)

        self.tbl_ban_ssh = QTableWidget()
        setup_table(
            self.tbl_ban_ssh,
            ["#", "Banli IP Adresi", "Banlanma Saati (TR)", "Bitis / Unban Saati", "Kaynak", "Durum"],
        )
        self.tbl_ban_ssh.setMinimumHeight(180)
        lay.addWidget(self.tbl_ban_ssh, 2)

        # 3. Uygulama Ici Kilitler (LOGIN / RECOVERY / ADMIN_API / WHITELIST_SYNC)
        h3 = QHBoxLayout()
        l3 = QLabel("Uygulama Ici Kaba Kuvvet Kilitleri & Basarisiz Denemeler")
        l3.setObjectName("SectionTitle")
        h3.addWidget(l3)
        h3.addStretch()
        b3 = QPushButton("Secili IP Kilidini Temizle")
        b3.setObjectName("ActionBtn")
        b3.clicked.connect(lambda: self._sec_unban_from_table(self.tbl_ban_app, "app", ip_col=1))
        h3.addWidget(b3)
        lay.addLayout(h3)

        self.tbl_ban_app = QTableWidget()
        setup_table(self.tbl_ban_app, ["Tur", "IP Adresi", "Hedef", "Hatali Sayisi", "Son Deneme", "Kilit Durumu"])
        self.tbl_ban_app.setMinimumHeight(110)
        lay.addWidget(self.tbl_ban_app, 1)
        return w

    def _load_security(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/guvenlik/banlar"), self._on_security_loaded)

    def _on_security_loaded(self, res: dict):
        if not res.get("success"):
            QMessageBox.warning(self, "Hata", res.get("error", "Guvenlik bilgileri alinamadi."))
            return
        self._last_security_res = res
        self._render_security_tables()

    def _populate_f2b_table(self, table: QTableWidget, jail_info: dict, jail_name: str):
        show_history = bool(getattr(self, "chk_show_history", None) and self.chk_show_history.isChecked())
        if show_history:
            entries = jail_info.get("recent_history")
            if entries is None:
                entries = jail_info.get("banned_entries")
        else:
            entries = jail_info.get("banned_entries")

        if entries is None:
            entries = [
                {
                    "ip": ip,
                    "banned_at": "-",
                    "unban_at": "-",
                    "active": True,
                    "status": "AKTIF BAN",
                }
                for ip in jail_info.get("banned_ips", [])
            ]

        table.setRowCount(len(entries))
        for r, item in enumerate(entries):
            is_active = bool(item.get("active", True))
            status_txt = item.get("status") or ("AKTIF BAN" if is_active else "Suresi Doldu")
            vals = [
                str(r + 1),
                str(item.get("ip", "")),
                str(item.get("banned_at") or "-"),
                str(item.get("unban_at") or "-"),
                jail_name,
                status_txt,
            ]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if is_active:
                    it.setForeground(QColor("#f38ba8"))
                else:
                    if c in (1, 2):
                        it.setForeground(QColor("#f9e2af" if c == 2 else "#cdd6f4"))
                    else:
                        it.setForeground(QColor("#a6adc8"))
                table.setItem(r, c, it)

    def _render_security_tables(self):
        res = self._last_security_res
        if not res:
            return

        wl = res.get("whitelist", {})
        ips = ", ".join(wl.get("ips", [])) or "-"
        self.lbl_wl_info.setText(
            f"Su An Sunucuda Izinli IP'ler: {ips}   |   Sunucunun Gordugu IP'niz: {wl.get('client_ip', '-')}"
        )

        f2b = res.get("fail2ban", {})
        nginx_info = f2b.get("nginx_limit_req", {})
        self.lbl_sec_nginx.setText(
            f"Siteye Fazla Istek (nginx-limit-req)  |  "
            f"Aktif: {nginx_info.get('currently_banned', len(nginx_info.get('banned_ips', [])))}  •  "
            f"Toplam Ban: {nginx_info.get('total_banned', 0)}  •  "
            f"Hatali Istek: {nginx_info.get('total_failed', 0)}"
        )
        self._populate_f2b_table(self.tbl_ban_nginx, nginx_info, "nginx-limit-req")

        ssh_info = f2b.get("sshd", {})
        self.lbl_sec_ssh.setText(
            f"Sunucu / SSH (sshd)  |  "
            f"Aktif: {ssh_info.get('currently_banned', len(ssh_info.get('banned_ips', [])))}  •  "
            f"Toplam Ban: {ssh_info.get('total_banned', 0)}  •  "
            f"Hatali Deneme: {ssh_info.get('total_failed', 0)}"
        )
        self._populate_f2b_table(self.tbl_ban_ssh, ssh_info, "sshd")

        locks = res.get("app_lockouts", [])
        self.tbl_ban_app.setRowCount(len(locks))
        for r, item in enumerate(locks):
            kilitli = bool(item.get("aktif_kilit"))
            vals = [
                str(item.get("tur", "")),
                str(item.get("ip_adresi", "")),
                str(item.get("hedef", "")),
                str(item.get("deneme_sayisi", 0)),
                str(item.get("son_zaman", "")),
                "KILITLI" if kilitli else "Izleniyor",
            ]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if kilitli:
                    it.setForeground(QColor("#f38ba8"))
                self.tbl_ban_app.setItem(r, c, it)

    def _sec_unban_from_table(self, table: QTableWidget, kaynak: str, ip_col: int = 1):
        row = table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Secim Yok", "Lutfen banini/kilidini kaldirmak istediginiz satiri secin.")
            return
        if kaynak != "app":
            durum_item = table.item(row, 5)
            if durum_item and durum_item.text().strip() == "Suresi Doldu":
                QMessageBox.information(self, "Ban Zaten Kalkmis", "Bu IP'nin bani zaten suresi doldugu icin kalkmis.")
                return
        ip_item = table.item(row, ip_col)
        if not ip_item:
            return
        ip_str = ip_item.text().strip()
        self._run_async(
            lambda: self.client.request("POST", "/api/admin/guvenlik/unban", {"ip": ip_str, "kaynak": kaynak}),
            lambda r: self._after_sec_action(r, f"{ip_str} icin engel/ban kaldirildi."),
        )

    def _sec_manual_ban(self):
        from PyQt6.QtWidgets import QInputDialog
        ip_str, ok = QInputDialog.getText(self, "Manuel IP Banla", "Banlanacak IP adresi (IPv4 / IPv6):")
        if not ok or not ip_str.strip():
            return
        self._run_async(
            lambda: self.client.request("POST", "/api/admin/guvenlik/ban", {"ip": ip_str.strip(), "jail": "nginx-limit-req"}),
            lambda r: self._after_sec_action(r, f"{ip_str.strip()} adresi sunucuda banlandi."),
        )

    def _after_sec_action(self, res: dict, ok_msg: str):
        if res.get("success"):
            QMessageBox.information(self, "Basarili", ok_msg)
            self._load_security()
        else:
            QMessageBox.warning(self, "Hata", res.get("error", "Islem yapilamadi."))

    # ---------------- SAYFA 5: GIRIS KAYITLARI ----------------
    def _build_logins_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("Sunucu & Site Giris Kayitlari")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()
        lay.addLayout(top)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        c1, self.log_ssh_active = make_stat_card("Aktif SSH Oturumu", "-", "#a6e3a1")
        c2, self.log_ssh_total = make_stat_card("Son SSH Girisleri", "-", "#89b4fa")
        c3, self.log_web_total = make_stat_card("Site Giris / Aktif", "-", "#f9e2af")
        for c in (c1, c2, c3):
            cards.addWidget(c)
        lay.addLayout(cards)

        self.lbl_log_ssh = QLabel("Sunucuya (SSH) Giris Yapanlar  |  Saatler TR (UTC+3)")
        self.lbl_log_ssh.setObjectName("SectionTitle")
        lay.addWidget(self.lbl_log_ssh)

        self.tbl_log_ssh = QTableWidget()
        setup_table(
            self.tbl_log_ssh,
            ["#", "Kullanici", "IP Adresi", "Giris Saati (TR)", "Yontem / Port", "Durum"],
        )
        self.tbl_log_ssh.setMinimumHeight(180)
        lay.addWidget(self.tbl_log_ssh, 2)

        self.lbl_log_web = QLabel("Siteye (Web) Giris Yapanlar & Aktif Oturumlar")
        self.lbl_log_web.setObjectName("SectionTitle")
        lay.addWidget(self.lbl_log_web)

        self.tbl_log_web = QTableWidget()
        setup_table(
            self.tbl_log_web,
            ["#", "Kullanici / Telefon", "IP Adresi", "Giris Saati (TR)", "Son Islem / Cihaz", "Durum"],
        )
        self.tbl_log_web.setMinimumHeight(150)
        lay.addWidget(self.tbl_log_web, 1)
        return w

    def _load_logins(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/guvenlik/girisler"), self._on_logins_loaded)

    def _fill_login_table(self, table: QTableWidget, logins: list, admin_ips: set, detail_key: str, inactive_label: str):
        table.setRowCount(len(logins))
        bold_font = QFont()
        bold_font.setBold(True)
        for r, item in enumerate(logins):
            is_act = bool(item.get("aktif"))
            ip_raw = str(item.get("ip_adresi", "")).strip()
            is_admin_ip = bool(item.get("yonetici_ip")) or (ip_raw in admin_ips)
            ip_display = f"{ip_raw} (Yonetici)" if (is_admin_ip and ip_raw and ip_raw != "-") else ip_raw
            vals = [
                str(r + 1),
                str(item.get("kullanici", "")),
                ip_display,
                str(item.get("giris_saati", "")),
                str(item.get(detail_key, "")),
                str(item.get("durum") or ("AKTIF OTURUM" if is_act else inactive_label)),
            ]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if is_act:
                    it.setForeground(QColor("#a6e3a1"))
                elif c == 2 and is_admin_ip:
                    it.setForeground(QColor("#89b4fa"))
                    it.setFont(bold_font)
                elif c == 3:
                    it.setForeground(QColor("#f9e2af"))
                elif c in (1, 2):
                    it.setForeground(QColor("#cdd6f4"))
                else:
                    it.setForeground(QColor("#a6adc8"))
                table.setItem(r, c, it)

    def _on_logins_loaded(self, res: dict):
        if not res.get("success"):
            QMessageBox.warning(self, "Hata", res.get("error", "Giris kayitlari alinamadi."))
            return

        admin_ips = set(str(x).strip() for x in res.get("admin_ips", []) if x)
        if getattr(self, "watcher", None) and getattr(self.watcher, "last_synced_ip", ""):
            admin_ips.add(self.watcher.last_synced_ip.strip())

        ssh_info = res.get("ssh", {})
        ssh_logins = ssh_info.get("logins", [])
        ssh_active = int(ssh_info.get("active_sessions", 0) or 0)
        self.log_ssh_active.setText(str(ssh_active))
        self.log_ssh_total.setText(str(len(ssh_logins)))
        self.lbl_log_ssh.setText(
            f"Sunucuya (SSH) Giris Yapanlar  |  Aktif Oturum: {ssh_active}  •  Listelenen: {len(ssh_logins)}"
        )
        self._fill_login_table(self.tbl_log_ssh, ssh_logins, admin_ips, "yontem", "Cikis Yapti")

        web_info = res.get("web", {})
        web_logins = web_info.get("logins", [])
        web_active = int(web_info.get("active_sessions", 0) or 0)
        self.log_web_total.setText(f"{len(web_logins)} ({web_active} Aktif)")
        self.lbl_log_web.setText(
            f"Siteye (Web) Giris Yapanlar  |  Aktif Oturum: {web_active}  •  Listelenen: {len(web_logins)}"
        )
        self._fill_login_table(self.tbl_log_web, web_logins, admin_ips, "detay", "Gecmis Giris")

    # ---------------- SAYFA 6: AYARLAR ----------------
    def _build_settings_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        lbl = QLabel("Baglanti & Otomatik Beyaz Liste Ayarlari")
        lbl.setObjectName("PageTitle")
        lay.addWidget(lbl)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(12)

        self.set_url = QLineEdit(self.cfg.get("server_url", ""))
        self.set_admin_key = QLineEdit(self.cfg.get("admin_api_key", ""))
        self.set_admin_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.set_wl_token = QLineEdit(self.cfg.get("whitelist_sync_token", ""))
        self.set_wl_token.setEchoMode(QLineEdit.EchoMode.Password)

        chk_show = QCheckBox("Gizli anahtarlari goster")
        chk_show.toggled.connect(self._toggle_secret_echo)

        self.set_interval = QSpinBox()
        self.set_interval.setRange(10, 300)
        self.set_interval.setSuffix(" saniye")
        self.set_interval.setValue(int(self.cfg.get("auto_sync_interval_sec", 20)))

        self.set_tray = QCheckBox("Pencere kapatildiginda arka planda (Sistem Tepsisi) calismaya devam et")
        self.set_tray.setChecked(bool(self.cfg.get("minimize_to_tray", True)))

        form.addRow("Sunucu URL:", self.set_url)
        form.addRow("Admin API Key:", self.set_admin_key)
        form.addRow("Whitelist Sync Token:", self.set_wl_token)
        form.addRow("", chk_show)
        form.addRow("Otomatik IP Kontrol Araligi:", self.set_interval)
        form.addRow("", self.set_tray)
        lay.addWidget(card)

        btns = QHBoxLayout()
        btn_test = QPushButton("Baglanti Testi Yap")
        btn_test.setObjectName("ActionBtn")
        btn_test.clicked.connect(self._test_connection)
        btn_save = QPushButton("Ayarlari Kaydet")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self._save_settings)
        btns.addWidget(btn_test)
        btns.addWidget(btn_save)
        btns.addStretch()
        lay.addLayout(btns)
        lay.addStretch()
        return w

    def _toggle_secret_echo(self, show: bool):
        mode = QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        self.set_admin_key.setEchoMode(mode)
        self.set_wl_token.setEchoMode(mode)

    def _save_settings(self):
        new_cfg = {
            "server_url": self.set_url.text().strip().rstrip("/"),
            "admin_api_key": self.set_admin_key.text().strip(),
            "whitelist_sync_token": self.set_wl_token.text().strip(),
            "auto_sync_interval_sec": self.set_interval.value(),
            "minimize_to_tray": self.set_tray.isChecked(),
        }
        if config_kaydet(new_cfg):
            self.cfg = config_yukle()
            self.client.update_config(self.cfg)
            self.watcher.set_interval(self.cfg["auto_sync_interval_sec"])
            self.lbl_server_foot.setText(f"Sunucu: {self.cfg['server_url']}")
            self.watcher.trigger_now()
            QMessageBox.information(self, "Kaydedildi", "Ayarlar kaydedildi ve IP beyaz liste kontrolu baslatildi.")
        else:
            QMessageBox.warning(self, "Hata", "admin_config.json kaydedilemedi.")

    def _test_connection(self):
        self._run_async(lambda: self.client.request("GET", "/api/admin/ping"), self._on_test_conn)

    def _on_test_conn(self, res: dict):
        if res.get("success"):
            QMessageBox.information(self, "Baglanti Basarili", f"Sunucu aktif!\nServis: {res.get('server')}")
        else:
            QMessageBox.warning(self, "Baglanti Hatasi", res.get("error", "Sunucuya baglanilamadi."))

    # ---------------- YENILEME & IP IZLEYICI ----------------
    def refresh_current_page(self):
        idx = self.stack.currentIndex()
        if idx == 0:
            self._load_overview()
        elif idx == 1:
            self._load_users()
        elif idx == 2:
            self._load_inventory()
        elif idx == 3:
            self._load_requests()
        elif idx == 4:
            self._load_security()
        elif idx == 5:
            self._load_logins()

    def _start_ip_watcher(self):
        self.watcher = IpWatcherThread(self.client, interval_sec=self.cfg.get("auto_sync_interval_sec", 20))
        self.watcher.ip_synced.connect(self._on_ip_synced)
        self.watcher.connection_state.connect(self._on_conn_state)
        self.watcher.start()

    def _on_ip_synced(self, res: dict):
        now_str = datetime.now().strftime("%H:%M:%S")
        if res.get("success"):
            new_ip = res.get("new_ip", "-")
            old_ips = res.get("old_ips", [])
            changed = bool(res.get("changed"))
            self.lbl_ip_pill.setText(f"Beyaz Liste IP: {new_ip}")
            self.lbl_ip_pill.setStyleSheet(
                "background-color: #1e3a29; color: #a6e3a1; padding: 5px 12px; "
                "border-radius: 12px; font-size: 12px; font-weight: bold;"
            )
            self.lbl_last_sync.setText(f"Son IP Senkronu: {now_str}")
            if changed and hasattr(self, "tray") and self.tray.isVisible():
                eski_str = ", ".join(old_ips) if old_ips else "yok"
                self.tray.showMessage(
                    "IoT Sulama IP Beyaz Listesi Guncellendi",
                    f"Yeni IP eklendi: {new_ip}\nEski IP silindi: {eski_str}",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            if self.stack.currentIndex() == 4:
                self._load_security()
            elif self.stack.currentIndex() == 5:
                self._load_logins()
        else:
            self.lbl_ip_pill.setText("Beyaz Liste: Baglanti Hatasi")
            self.lbl_ip_pill.setStyleSheet(
                "background-color: #3b1d28; color: #f38ba8; padding: 5px 12px; "
                "border-radius: 12px; font-size: 12px; font-weight: bold;"
            )

    def _on_conn_state(self, ok: bool, msg: str):
        color = "#a6e3a1" if ok else "#f38ba8"
        self.lbl_conn_status.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: bold;")
        self.lbl_conn_status.setText(f"Durum: {msg}")

    # ---------------- SISTEM TEPSISI (SYSTEM TRAY) ----------------
    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip("IoT Sulama Yonetim & Otomatik Beyaz Liste")
        menu = QMenu()
        act_open = QAction("Paneli Ac", self)
        act_open.triggered.connect(self._show_from_tray)
        act_sync = QAction("IP'yi Simdi Senkronize Et", self)
        act_sync.triggered.connect(lambda: self.watcher.trigger_now())
        act_quit = QAction("Tamamen Kapat", self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_open)
        menu.addAction(act_sync)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self):
        self._really_quit = True
        self.watcher.stop()
        if hasattr(self, "tray"):
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if (
            not self._really_quit
            and self.cfg.get("minimize_to_tray", True)
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "IoT Sulama Arka Planda Calisiyor",
                "Internet veya IP degisirse beyaz listeniz otomatik guncellenecektir.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )
            return
        self.watcher.stop()
        if hasattr(self, "tray"):
            self.tray.hide()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    win = IoTSulamaAdminApp()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
