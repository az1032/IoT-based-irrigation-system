"""
Akıllı Kuyu Sulama Sistemi - Ana Sunucu (Python Standard Library)
- Ultra hafif: ~15 MB RAM tüketimi
- Dahili Server-Sent Events (SSE) ile anlık bildirim
- REST API (Web/Mobil + ESP32 desteği)
- Dahili Sanal ESP32 Simülatörü
"""

import os
import sys
import json
import time
import threading
import socket
import webbrowser
import ipaddress
import subprocess
import shutil
import sqlite3
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse, parse_qs

# Windows konsolunda UTF-8 çıktı desteğini sağla
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import database
import sms_service

# Sunucu Portu ve Dinleme Adresi
HOST = os.environ.get("HOST", "")
PORT = int(os.environ.get("PORT", "8080"))
REGISTRATION_ENABLED = os.environ.get("AGRO_REGISTRATION_ENABLED", "0") == "1"
PUBLIC_DIR = os.path.join(os.path.dirname(__file__), "public")
MAX_BODY_BYTES = 1048576  # 1 MB
WHITELIST_FILE = os.environ.get("AGRO_WHITELIST_FILE", "/etc/nginx/snippets/admin-whitelist.conf")
SERVER_PUBLIC_IP = os.environ.get("SERVER_PUBLIC_IP", "").strip()
SERVER_STATIC_WHITELIST = tuple(dict.fromkeys([ip for ip in (SERVER_PUBLIC_IP, "127.0.0.1", "::1") if ip]))
_whitelist_lock = threading.Lock()
ALLOWED_FAIL2BAN_JAILS = ("nginx-limit-req", "sshd")


def read_current_whitelist_ips() -> list:
    """Nginx beyaz liste dosyasındaki izinli IP adreslerini okur."""
    if not os.path.exists(WHITELIST_FILE):
        return list(SERVER_STATIC_WHITELIST)
    ips = []
    try:
        with open(WHITELIST_FILE, "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^\s*allow\s+([^\s;]+)\s*;", line)
                if m and m.group(1) not in ips:
                    ips.append(m.group(1))
    except Exception:
        pass
    return ips


def _sync_fail2ban_ignoreip(new_ip: str, old_dynamic_ips: list = None):
    """Fail2Ban jaillerinde kullanicinin guncel IP adresini ignoreip olarak tutar ve eski dinamik IP'yi cikarir."""
    f2b_bin = shutil.which("fail2ban-client") or "/usr/bin/fail2ban-client"
    if os.name == "nt" or (not os.path.exists(f2b_bin) and not shutil.which("fail2ban-client")):
        return
    for jail in ALLOWED_FAIL2BAN_JAILS:
        try:
            subprocess.run([f2b_bin, "set", jail, "addignoreip", new_ip], capture_output=True, text=True, timeout=5)
            subprocess.run([f2b_bin, "set", jail, "unbanip", new_ip], capture_output=True, text=True, timeout=5)
            for old_ip in (old_dynamic_ips or []):
                if old_ip and old_ip != new_ip and old_ip not in SERVER_STATIC_WHITELIST:
                    subprocess.run([f2b_bin, "set", jail, "delignoreip", old_ip], capture_output=True, text=True, timeout=5)
        except Exception:
            pass


def sync_admin_whitelist(new_ip: str) -> dict:
    """
    İstemcinin yeni IP adresini Nginx beyaz listesine atomik olarak yazar,
    eski dinamik istemci IP'lerini kaldırır ve Nginx yapılandırmasını yeniden yükler.
    """
    try:
        clean_ip = str(ipaddress.ip_address(str(new_ip).strip()))
    except ValueError:
        return {"success": False, "error": "Geçersiz IP adresi formatı."}

    with _whitelist_lock:
        existing_ips = read_current_whitelist_ips()
        old_dynamic = [ip for ip in existing_ips if ip not in SERVER_STATIC_WHITELIST]

        # İstemci zaten tek dinamik IP ise veya sunucu sabit IP'sinden bağlandıysa dosya yazma
        if clean_ip in SERVER_STATIC_WHITELIST and not old_dynamic:
            return {
                "success": True,
                "old_ips": [],
                "new_ip": clean_ip,
                "changed": False,
                "ips": existing_ips or list(SERVER_STATIC_WHITELIST),
            }
        if old_dynamic == [clean_ip]:
            _sync_fail2ban_ignoreip(clean_ip, [])
            try:
                database.admin_ip_kaydet([clean_ip])
            except Exception:
                pass
            return {
                "success": True,
                "old_ips": old_dynamic,
                "new_ip": clean_ip,
                "changed": False,
                "ips": existing_ips,
            }

        target_ips = ([clean_ip] if clean_ip not in SERVER_STATIC_WHITELIST else []) + list(SERVER_STATIC_WHITELIST)
        lines = ["# IoT Sulama Yonetici & Envanter API IP Beyaz Listesi (Oto-Senkron)"]
        for ip_item in target_ips:
            lines.append(f"allow {ip_item};")
        lines.append("deny all;")
        new_content = "\n".join(lines) + "\n"

        # Lokal geliştirme (Windows) ortamında dosya yoksa yalnızca DB'yi güncelle
        parent_dir = os.path.dirname(WHITELIST_FILE)
        if os.name == "nt" or not os.path.isdir(parent_dir):
            return {
                "success": True,
                "old_ips": old_dynamic,
                "new_ip": clean_ip,
                "changed": False,
                "ips": target_ips,
                "note": "Nginx snippet dizini bu sistemde bulunmadığından yalnız doğrulandı.",
            }

        prev_content = None
        if os.path.exists(WHITELIST_FILE):
            try:
                with open(WHITELIST_FILE, "r", encoding="utf-8") as f:
                    prev_content = f.read()
            except Exception:
                prev_content = None

        tmp_path = WHITELIST_FILE + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            os.replace(tmp_path, WHITELIST_FILE)

            nginx_bin = shutil.which("nginx") or "/usr/sbin/nginx"
            systemctl_bin = shutil.which("systemctl") or "/usr/bin/systemctl"

            test_res = subprocess.run([nginx_bin, "-t"], capture_output=True, text=True, timeout=10)
            if test_res.returncode != 0:
                if prev_content is not None:
                    with open(WHITELIST_FILE, "w", encoding="utf-8") as f:
                        f.write(prev_content)
                return {"success": False, "error": f"Nginx test hatası: {test_res.stderr.strip()}"}

            reload_res = subprocess.run([systemctl_bin, "reload", "nginx"], capture_output=True, text=True, timeout=10)
            if reload_res.returncode != 0:
                return {"success": False, "error": f"Nginx reload hatası: {reload_res.stderr.strip()}"}
            time.sleep(0.35)  # Yeni Nginx iscilerinin guncel beyaz listeyi devralmasini bekle
            _sync_fail2ban_ignoreip(clean_ip, old_dynamic)
        except Exception as e:
            if prev_content is not None:
                try:
                    with open(WHITELIST_FILE, "w", encoding="utf-8") as f:
                        f.write(prev_content)
                except Exception:
                    pass
            return {"success": False, "error": f"Beyaz liste güncellenemedi: {e}"}

        # Son senkronizasyon bilgisini ayarlara kaydet
        try:
            database.admin_ip_kaydet([clean_ip] + list(old_dynamic))
            conn = database.get_connection()
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")
            conn.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('last_whitelist_ip', ?)", (clean_ip,))
            conn.execute("INSERT OR REPLACE INTO ayarlar (anahtar, deger) VALUES ('last_whitelist_updated', ?)", (now_str,))
            conn.commit()
            conn.close()
        except Exception:
            pass

        return {
            "success": True,
            "old_ips": old_dynamic,
            "new_ip": clean_ip,
            "changed": True,
            "ips": target_ips,
        }


TR_TZ = timezone(timedelta(hours=3))
FAIL2BAN_DB_PATH = "/var/lib/fail2ban/fail2ban.sqlite3"
FAIL2BAN_LOG_PATHS = ("/var/log/fail2ban.log", "/var/log/fail2ban.log.1")


def _epoch_to_tr_str(epoch_val) -> str:
    """Unix epoch zaman damgasini TR (UTC+3) tarih/saat metnine cevirir."""
    try:
        return datetime.fromtimestamp(float(epoch_val), tz=TR_TZ).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "-"


def _server_local_str_to_tr(dt_str: str) -> str:
    """Sunucu yerel saatindeki YYYY-MM-DD HH:MM:SS metnini TR (UTC+3) saatine cevirir."""
    try:
        dt_naive = datetime.strptime(dt_str.strip(), "%Y-%m-%d %H:%M:%S")
        return dt_naive.astimezone().astimezone(TR_TZ).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return dt_str.strip() or "-"


def _add_hours_tr(dt_str: str, hours: int = 1) -> str:
    """TR tarih/saat metnine belirtilen saat kadar ekler."""
    try:
        dt = datetime.strptime(dt_str.strip(), "%Y-%m-%d %H:%M:%S")
        return (dt + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "-"


def _get_fail2ban_active_with_time(f2b_bin: str, jail_name: str, fallback_ips: list) -> dict:
    """Aktif banli IP'lerin banlanma ve bitis zamanlarini Fail2Ban'dan okur."""
    active_map = {}
    try:
        res = subprocess.run(
            [f2b_bin, "get", jail_name, "banip", "--with-time"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            pattern = re.compile(
                r"^(\S+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+\+\s+(-?\d+)\s*=\s*(.+?)$"
            )
            for line in res.stdout.splitlines():
                m = pattern.match(line.strip())
                if not m:
                    continue
                ip, ban_t, dur_s, unban_t = m.groups()
                dur_int = int(dur_s)
                unban_clean = unban_t.strip()
                is_perm = dur_int < 0 or "permanent" in unban_clean.lower() or unban_clean.startswith("9999")
                active_map[ip] = {
                    "ip": ip,
                    "banned_at": _server_local_str_to_tr(ban_t),
                    "bantime_sec": dur_int,
                    "unban_at": "Kalici" if is_perm else _server_local_str_to_tr(unban_clean),
                    "active": True,
                    "status": "KALICI BAN" if is_perm else "AKTIF BAN",
                }
    except Exception:
        pass

    for ip in fallback_ips:
        if ip not in active_map:
            active_map[ip] = {
                "ip": ip,
                "banned_at": "-",
                "bantime_sec": -1,
                "unban_at": "Kalici",
                "active": True,
                "status": "KALICI BAN",
            }
    return active_map


def _get_fail2ban_ban_history(jail_name: str, active_map: dict, limit: int = 200) -> list:
    """Fail2Ban SQLite DB ve log dosyalarindan ban gecmisini (TR saatine cevirerek) okur."""
    candidates = {}

    def _upsert(ip: str, banned_at: str, bantime_sec: int, unban_at: str, is_active: bool):
        if not ip or not banned_at or banned_at == "-":
            return
        dedup_key = (ip, banned_at[:16])
        is_perm = is_active and (bantime_sec < 0 or unban_at == "Kalici")
        status_label = "KALICI BAN" if is_perm else ("AKTIF BAN" if is_active else "Suresi Doldu")
        entry = {
            "ip": ip,
            "banned_at": banned_at,
            "bantime_sec": bantime_sec,
            "unban_at": unban_at or "-",
            "active": bool(is_active),
            "status": status_label,
        }
        existing = candidates.get(dedup_key)
        if not existing:
            candidates[dedup_key] = entry
            return
        # Aktif kayit ve gercek unban_at degeri onceliklidir
        if entry["active"] and not existing["active"]:
            candidates[dedup_key] = entry
        elif entry["active"] == existing["active"] and existing.get("unban_at", "-") == "-" and entry["unban_at"] != "-":
            candidates[dedup_key] = entry

    # 1. Fail2Ban SQLite DB (bips tablosu)
    if os.path.exists(FAIL2BAN_DB_PATH):
        conn = None
        try:
            conn = sqlite3.connect(f"file:{FAIL2BAN_DB_PATH}?mode=ro", uri=True, timeout=2)
            rows = conn.execute(
                "SELECT ip, timeofban, bantime FROM bips WHERE jail = ? ORDER BY timeofban DESC LIMIT ?",
                (jail_name, limit * 2),
            ).fetchall()
            for ip, timeofban, bantime in rows:
                try:
                    t_ban = float(timeofban)
                    b_sec = int(bantime) if bantime is not None else 3600
                except Exception:
                    continue
                banned_at = _epoch_to_tr_str(t_ban)
                if b_sec < 0:
                    unban_at = "Kalici"
                else:
                    unban_at = _epoch_to_tr_str(t_ban + b_sec)
                is_active = ip in active_map and (active_map[ip].get("banned_at", "")[:16] == banned_at[:16])
                _upsert(str(ip), banned_at, b_sec, unban_at, is_active)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # 2. Fail2Ban log dosyalari (/var/log/fail2ban.log ve .1)
    ban_re = re.compile(
        r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})(?:,\d+)?\s+.*?\bNOTICE\s+\[([^\]]+)\]\s+(?:Restore\s+)?Ban\s+(\S+)"
    )
    unban_re = re.compile(
        r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})(?:,\d+)?\s+.*?\bNOTICE\s+\[([^\]]+)\]\s+Unban\s+(\S+)"
    )
    events = []
    for log_path in reversed(FAIL2BAN_LOG_PATHS):
        if not os.path.exists(log_path):
            continue
        try:
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    m_ban = ban_re.match(line)
                    if m_ban and m_ban.group(2) == jail_name:
                        events.append(("BAN", m_ban.group(3), _server_local_str_to_tr(m_ban.group(1))))
                        continue
                    m_unban = unban_re.match(line)
                    if m_unban and m_unban.group(2) == jail_name:
                        events.append(("UNBAN", m_unban.group(3), _server_local_str_to_tr(m_unban.group(1))))
        except Exception:
            continue

    # Ban -> Unban eslestirmesi
    open_bans = {}
    parsed_log_bans = []
    for ev_type, ip, ts_tr in events:
        if ev_type == "BAN":
            if ip not in open_bans:
                rec = {"ip": ip, "banned_at": ts_tr, "unban_at": None}
                open_bans[ip] = rec
                parsed_log_bans.append(rec)
        elif ev_type == "UNBAN":
            rec = open_bans.pop(ip, None)
            if rec is not None:
                rec["unban_at"] = ts_tr

    for rec in parsed_log_bans:
        ip = rec["ip"]
        banned_at = rec["banned_at"]
        is_active = ip in active_map
        unban_at = rec["unban_at"]
        b_sec = active_map[ip]["bantime_sec"] if is_active else 3600
        if not unban_at:
            if is_active and b_sec < 0:
                unban_at = "Kalici"
            elif is_active and active_map[ip].get("unban_at", "-") != "-":
                unban_at = active_map[ip]["unban_at"]
            else:
                unban_at = _add_hours_tr(banned_at, 1)
        _upsert(ip, banned_at, b_sec, unban_at, is_active)

    # Aktif banli IP'lerin her kosulda listede yer almasini garanti et
    for ip, act in active_map.items():
        if act.get("banned_at", "-") != "-":
            _upsert(ip, act["banned_at"], act.get("bantime_sec", 3600), act.get("unban_at", "-"), True)
        else:
            candidates[("ACTIVE", ip)] = dict(act)

    items = list(candidates.values())
    items.sort(key=lambda x: (0 if x.get("active") else 1, "" if x.get("banned_at", "-") == "-" else x["banned_at"]))
    # Once aktifler, kendi iclerinde yeniden eskiye; sonra suresi dolanlar yeniden eskiye
    aktifler = sorted([x for x in items if x.get("active")], key=lambda x: x.get("banned_at", ""), reverse=True)
    gecmisler = sorted([x for x in items if not x.get("active")], key=lambda x: x.get("banned_at", ""), reverse=True)
    return (aktifler + gecmisler)[:limit]


def get_fail2ban_jail_status(jail_name: str) -> dict:
    """Fail2Ban jail durumunu, aktif banli IP'leri ve saatli gecmis listesini okur."""
    if jail_name not in ALLOWED_FAIL2BAN_JAILS:
        return {"available": False, "jail": jail_name, "error": "Geçersiz jail adı."}
    f2b_bin = shutil.which("fail2ban-client") or "/usr/bin/fail2ban-client"
    if not os.path.exists(f2b_bin) and not shutil.which("fail2ban-client"):
        return {
            "available": False,
            "jail": jail_name,
            "currently_failed": 0,
            "total_failed": 0,
            "currently_banned": 0,
            "total_banned": 0,
            "banned_ips": [],
            "banned_entries": [],
            "recent_history": [],
            "timezone": "UTC+3 (TR)",
        }
    try:
        res = subprocess.run([f2b_bin, "status", jail_name], capture_output=True, text=True, timeout=5)
        if res.returncode != 0:
            return {
                "available": False,
                "jail": jail_name,
                "currently_failed": 0,
                "total_failed": 0,
                "currently_banned": 0,
                "total_banned": 0,
                "banned_ips": [],
                "banned_entries": [],
                "recent_history": [],
                "timezone": "UTC+3 (TR)",
                "error": res.stderr.strip() or res.stdout.strip(),
            }
        out = res.stdout
        def _extract_int(label):
            m = re.search(rf"{label}:\s*(\d+)", out)
            return int(m.group(1)) if m else 0
        banned_ips = []
        m_ips = re.search(r"Banned IP list:\s*(.*)", out)
        if m_ips:
            banned_ips = [tok.strip() for tok in m_ips.group(1).split() if tok.strip()]

        active_map = _get_fail2ban_active_with_time(f2b_bin, jail_name, banned_ips)
        banned_entries = sorted(active_map.values(), key=lambda x: x.get("banned_at", ""), reverse=True)
        recent_history = _get_fail2ban_ban_history(jail_name, active_map, limit=200)

        return {
            "available": True,
            "jail": jail_name,
            "currently_failed": _extract_int("Currently failed"),
            "total_failed": _extract_int("Total failed"),
            "currently_banned": _extract_int("Currently banned"),
            "total_banned": _extract_int("Total banned"),
            "banned_ips": banned_ips,
            "banned_entries": banned_entries,
            "recent_history": recent_history,
            "timezone": "UTC+3 (TR)",
        }
    except Exception as e:
        return {
            "available": False,
            "jail": jail_name,
            "currently_failed": 0,
            "total_failed": 0,
            "currently_banned": 0,
            "total_banned": 0,
            "banned_ips": [],
            "banned_entries": [],
            "recent_history": [],
            "timezone": "UTC+3 (TR)",
            "error": str(e),
        }


def run_fail2ban_ip_action(jail_name: str, action: str, ip_str: str) -> tuple:
    """Fail2Ban üzerinde banip veya unbanip komutunu güvenli argüman listesiyle çalıştırır."""
    if jail_name not in ALLOWED_FAIL2BAN_JAILS or action not in ("banip", "unbanip"):
        return False, "Geçersiz jail veya işlem."
    f2b_bin = shutil.which("fail2ban-client") or "/usr/bin/fail2ban-client"
    if not os.path.exists(f2b_bin) and not shutil.which("fail2ban-client"):
        return False, "fail2ban-client bu sistemde kurulu değil."
    try:
        res = subprocess.run([f2b_bin, "set", jail_name, action, ip_str], capture_output=True, text=True, timeout=5)
        if res.returncode == 0:
            return True, res.stdout.strip()
        return False, res.stderr.strip() or res.stdout.strip()
    except Exception as e:
        return False, str(e)


def _iso_or_local_to_tr(ts_raw: str) -> str:
    """ISO-8601 veya yerel tarih/saat metnini TR (UTC+3) saatine cevirir."""
    s = str(ts_raw or "").strip()
    if not s:
        return "-"
    try:
        s_norm = s.replace("Z", "+00:00")
        s_norm = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s_norm)
        dt = datetime.fromisoformat(s_norm)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return dt.astimezone(TR_TZ).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return _server_local_str_to_tr(s)


def get_ssh_login_history(limit: int = 80) -> dict:
    """Sunucuya (SSH) giris yapan kullanicilari, IP adreslerini ve saatlerini TR saatine gore okur."""
    if os.name == "nt":
        return {"available": False, "active_sessions": 0, "total_shown": 0, "logins": []}

    active_sessions = []
    active_pairs = set()
    try:
        who_res = subprocess.run(["who"], capture_output=True, text=True, timeout=3)
        if who_res.returncode == 0:
            who_re = re.compile(
                r"^(\S+)\s+(pts/\d+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?)\s*(?:\(([^)]+)\)|\s+(\S+))?"
            )
            for line in who_res.stdout.splitlines():
                m = who_re.match(line.strip())
                if not m:
                    continue
                user, tty, dt_str, ip_paren, ip_col = m.groups()
                ip = (ip_paren or ip_col or "-").strip()
                dt_full = dt_str if len(dt_str) == 19 else f"{dt_str}:00"
                tr_time = _server_local_str_to_tr(dt_full)
                active_pairs.add((user, ip))
                active_sessions.append({
                    "kullanici": user,
                    "ip_adresi": ip,
                    "giris_saati": tr_time,
                    "yontem": f"SSH ({tty})",
                    "aktif": True,
                    "durum": "AKTIF OTURUM",
                })
    except Exception:
        pass

    accepted_re = re.compile(
        r"^(\S+)\s+.*?Accepted\s+(\S+)\s+for\s+(\S+)\s+from\s+(\S+)\s+port\s+(\d+)"
    )
    journal_lines = []
    try:
        j_res = subprocess.run(
            ["journalctl", "-u", "ssh", "-u", "sshd", "--no-pager", "-n", "400", "-o", "short-iso"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if j_res.returncode == 0 and j_res.stdout.strip():
            journal_lines = j_res.stdout.splitlines()
        if not journal_lines:
            j_res2 = subprocess.run(
                ["journalctl", "_COMM=sshd", "--no-pager", "-n", "400", "-o", "short-iso"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if j_res2.returncode == 0:
                journal_lines = j_res2.stdout.splitlines()
    except Exception:
        pass

    logins = []
    seen = set()
    for line in reversed(journal_lines):
        m = accepted_re.match(line.strip())
        if not m:
            continue
        ts_raw, method, user, ip, port = m.groups()
        giris_saati = _iso_or_local_to_tr(ts_raw)
        yontem = f"{method} (port {port})"
        key = (user, ip, giris_saati, yontem)
        if key in seen:
            continue
        seen.add(key)
        logins.append({
            "kullanici": user,
            "ip_adresi": ip,
            "giris_saati": giris_saati,
            "yontem": yontem,
            "aktif": False,
            "durum": "Cikis Yapti",
        })

    if not logins:
        auth_re = re.compile(
            r"^(\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}\S*)\s+.*?Accepted\s+(\S+)\s+for\s+(\S+)\s+from\s+(\S+)\s+port\s+(\d+)"
        )
        for path in ("/var/log/auth.log", "/var/log/auth.log.1"):
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in reversed(f.readlines()):
                        m = auth_re.match(line.strip())
                        if not m:
                            continue
                        ts_raw, method, user, ip, port = m.groups()
                        giris_saati = _iso_or_local_to_tr(ts_raw)
                        yontem = f"{method} (port {port})"
                        key = (user, ip, giris_saati, yontem)
                        if key in seen:
                            continue
                        seen.add(key)
                        logins.append({
                            "kullanici": user,
                            "ip_adresi": ip,
                            "giris_saati": giris_saati,
                            "yontem": yontem,
                            "aktif": False,
                            "durum": "Cikis Yapti",
                        })
            except Exception:
                continue

    matched_active = set()
    for entry in logins:
        pair = (entry["kullanici"], entry["ip_adresi"])
        if pair in active_pairs and pair not in matched_active:
            entry["aktif"] = True
            entry["durum"] = "AKTIF OTURUM"
            matched_active.add(pair)

    for act in active_sessions:
        pair = (act["kullanici"], act["ip_adresi"])
        if pair not in matched_active:
            logins.insert(0, act)
            matched_active.add(pair)

    aktifler = sorted([x for x in logins if x.get("aktif")], key=lambda x: x.get("giris_saati", ""), reverse=True)
    gecmisler = sorted([x for x in logins if not x.get("aktif")], key=lambda x: x.get("giris_saati", ""), reverse=True)
    items = (aktifler + gecmisler)[:limit]
    return {
        "available": True,
        "active_sessions": len(active_sessions),
        "total_shown": len(items),
        "logins": items,
    }

# Kuyu ve Sistem Durumları (Çoklu Kuyu In-Memory State)
state_lock = threading.Lock()

kuyular = [
    {
        "id": 1,
        "kuyu_adi": "1 Nolu Ana Saha Kuyusu",
        "konum": "Aşağı Bölge (Parsel 14)",
        "derinlik": "120 Metre",
        "pompa_acik": False,
        "kalan_saniye": 0,
        "toplam_sure_dakika": 0,
        "kuyu_cevrimici": True,        # Kuyu bağlı mı?
        "son_gorulme": time.time(),    # ESP32 son iletişim zamanı
        "voltaj": 228,                 # Şebeke voltajı (V)
        "akim": 0.0,                   # Çekilen akım (Amper)
        "sinyal_gucu": 88,             # % GSM / LoRa sinyali
        "su_seviyesi": "NORMAL",       # Kuyu su durumu
        "simulator_modu": True,        # Donanım yokken sanal kuyu simülasyonu
        "aktif_log_id": None
    },
    {
        "id": 2,
        "kuyu_adi": "2 Nolu Doğu Parsel Kuyusu",
        "konum": "Doğu Parsel (Ana Hat)",
        "derinlik": "95 Metre",
        "pompa_acik": False,
        "kalan_saniye": 0,
        "toplam_sure_dakika": 0,
        "kuyu_cevrimici": True,
        "son_gorulme": time.time(),
        "voltaj": 231,
        "akim": 0.0,
        "sinyal_gucu": 92,
        "su_seviyesi": "NORMAL",
        "simulator_modu": True,
        "aktif_log_id": None
    },
    {
        "id": 3,
        "kuyu_adi": "3 Nolu Tepe Bahçe Kuyusu",
        "konum": "Tepe Yamaç (Damlama Hattı)",
        "derinlik": "140 Metre",
        "pompa_acik": False,
        "kalan_saniye": 0,
        "toplam_sure_dakika": 0,
        "kuyu_cevrimici": True,
        "son_gorulme": time.time(),
        "voltaj": 224,
        "akim": 0.0,
        "sinyal_gucu": 76,
        "su_seviyesi": "NORMAL",
        "simulator_modu": True,
        "aktif_log_id": None
    }
]

def get_state_payload():
    """Tüm kuyuların ve 1. kuyu özet alanlarının birleşik durumunu döner (tam geriye dönük uyumluluk)."""
    with state_lock:
        root = dict(kuyular[0])
        root["kuyular"] = [dict(k) for k in kuyular]
        root["toplam_kuyu"] = len(kuyular)
        root["calisan_kuyu_sayisi"] = sum(1 for k in kuyular if k["pompa_acik"])
        return root

# SSE (Server-Sent Events) istemcileri listesi
sse_clients = []
sse_lock = threading.Lock()

def broadcast_state():
    """Tüm bağlı istemcilere anlık durum gönderir."""
    payload_data = get_state_payload()
    payload = f"data: {json.dumps(payload_data)}\n\n".encode("utf-8")
    
    with sse_lock:
        dead_clients = []
        for client in sse_clients:
            try:
                client.wfile.write(payload)
                client.wfile.flush()
            except Exception:
                dead_clients.append(client)
        for dead in dead_clients:
            if dead in sse_clients:
                sse_clients.remove(dead)

def timer_worker():
    """Arka plan zamanlayıcı ve emniyet motoru (Tüm kuyular için otomatik durdurma)."""
    while True:
        time.sleep(1)
        need_broadcast = False
        
        with state_lock:
            for k in kuyular:
                if k["pompa_acik"]:
                    if k["kalan_saniye"] > 0:
                        k["kalan_saniye"] -= 1
                        # Simülasyon modundaysa akım göster
                        if k["simulator_modu"]:
                            k["akim"] = 14.8
                            k["son_gorulme"] = time.time()
                            k["kuyu_cevrimici"] = True
                        need_broadcast = True
                    else:
                        # SÜRE BİTTİ -> OTOMATİK KAPAT
                        k["pompa_acik"] = False
                        k["kalan_saniye"] = 0
                        k["akim"] = 0.0
                        log_id = k["aktif_log_id"]
                        toplam_sn = k["toplam_sure_dakika"] * 60
                        k["aktif_log_id"] = None
                        need_broadcast = True
                        
                        # Veritabanına kaydet
                        if log_id:
                            threading.Thread(
                                target=database.log_sulama_bitir,
                                args=(log_id, toplam_sn, f"{k['kuyu_adi']} TAMAMLANDI"),
                                daemon=True
                            ).start()
                else:
                    if k["simulator_modu"]:
                        k["akim"] = 0.0
                        k["son_gorulme"] = time.time()
                        k["kuyu_cevrimici"] = True
                
                # Donanım bağlantı emniyeti kontrolü (simülatör kapalıyken)
                if not k["simulator_modu"]:
                    gecen_sure = time.time() - k["son_gorulme"]
                    if gecen_sure > 25 and k["kuyu_cevrimici"]:
                        k["kuyu_cevrimici"] = False
                        need_broadcast = True
        
        if need_broadcast:
            broadcast_state()

class KuyuHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    def log_message(self, format, *args):
        # Konsolu log kalabalığından temiz tut
        pass

    def end_headers(self):
        """Tarayıcı önbelleğini ve temel güvenlik başlıklarını ayarlar."""
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        super().end_headers()

    def do_OPTIONS(self):
        """CORS ön uçuş (preflight) isteklerini yanıtlar."""
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key, X-Admin-API-Key, X-Whitelist-Token")
        self.end_headers()

    def send_json_res(self, status_code, data):
        """JSON formatında standart yanıt üretir."""
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key, X-Admin-API-Key, X-Whitelist-Token")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def get_admin_key(self):
        """Admin API anahtarını yalnızca HTTP başlığından (X-Admin-Key / X-Admin-API-Key) çeker."""
        admin_hdr = self.headers.get("X-Admin-Key") or self.headers.get("X-Admin-API-Key") or ""
        if admin_hdr:
            return admin_hdr.strip()
        return None

    def check_admin_auth(self):
        """Admin API anahtarını brute-force engeli ve sabit süreli doğrulama ile kontrol eder."""
        client_ip = self.get_client_ip()
        if database.kontrol_admin_engeli(client_ip):
            return False
        key = self.get_admin_key()
        gecerli = database.verify_admin_api_key(key)
        database.kaydet_guvenlik_denemesi('ADMIN_API', 'admin_key', client_ip, basarili=gecerli)
        return gecerli

    def get_auth_token(self):
        """İstek başlıklarından, query parametresinden veya çerezden oturum anahtarını çeker."""
        auth_hdr = self.headers.get("Authorization", "")
        if auth_hdr.startswith("Bearer "):
            tok = auth_hdr[7:].strip()
            if tok and tok not in ("null", "undefined"):
                return tok

        # URL Query parametresi (?t= veya ?token=)
        parsed = urlparse(self.path)
        if parsed.query:
            qs = parse_qs(parsed.query)
            if "t" in qs and qs["t"]:
                return qs["t"][0].strip()
            if "token" in qs and qs["token"]:
                return qs["token"][0].strip()

        cookie_hdr = self.headers.get("Cookie", "")
        for part in cookie_hdr.split(";"):
            part = part.strip()
            if part.startswith("session_token="):
                tok = part[14:].strip()
                if tok:
                    return tok
        return None

    def get_current_user(self):
        """Mevcut oturumu doğrular ve kullanıcı bilgilerini döner."""
        token = self.get_auth_token()
        if token:
            return database.oturum_dogrula(token)
        return None

    def get_client_ip(self):
        """Nginx/reverse proxy arkasında gerçek istemci IP adresini güvenle alır."""
        raw_ip = self.client_address[0]
        if raw_ip in ("127.0.0.1", "::1"):
            x_real = self.headers.get("X-Real-IP", "").strip()
            if x_real:
                return x_real
            x_fwd = self.headers.get("X-Forwarded-For", "").strip()
            if x_fwd:
                return x_fwd.split(",")[0].strip()
        return raw_ip

    def require_user_if_configured(self, err_msg="Bu işlem için oturum açmalısınız."):
        """Sistemde kayıtlı kullanıcı varsa oturum doğrulaması zorunlu kılar."""
        user = self.get_current_user()
        if database.toplam_kullanici_sayisi() > 0 and not user:
            self.send_json_res(401, {"success": False, "error": err_msg})
            return False, None
        return True, user

    def rewrite_static_path(self):
        clean_path = urlparse(self.path).path
        if clean_path in ["/login", "/giris"]:
            self.path = "/login.html"
        elif clean_path in ["/dashboard"]:
            self.path = "/dashboard.html"
        elif clean_path == "/favicon.ico":
            self.path = "/icon-192.png"
        return clean_path

    def do_HEAD(self):
        self.rewrite_static_path()
        return super().do_HEAD()

    def do_GET(self):
        clean_path = self.rewrite_static_path()

        if clean_path in ["/dashboard", "/dashboard.html"]:
            if database.toplam_kullanici_sayisi() > 0 and not self.get_current_user():
                self.send_response(302)
                self.send_header("Location", "/login.html")
                self.end_headers()
                return

        if clean_path == "/api/auth/me":
            user = self.get_current_user()
            resp = {
                "authenticated": user is not None,
                "user": user,
                "total_users": database.toplam_kullanici_sayisi()
            }
            self.send_json_res(200, resp)
            return

        elif clean_path == "/api/status":
            ok, _ = self.require_user_if_configured("Durum bilgisi için giriş yapmalısınız.")
            if not ok:
                return
            self.send_json_res(200, get_state_payload())
            return

        elif clean_path == "/api/history":
            ok, _ = self.require_user_if_configured("Sulama geçmişi için giriş yapmalısınız.")
            if not ok:
                return
            kayitlar = database.son_kayitlari_getir(30)
            toplam_bugun = database.bugunku_toplam_sure()
            resp = {"kayitlar": kayitlar, "bugun_toplam_saniye": toplam_bugun}
            self.send_json_res(200, resp)
            return

        elif clean_path == "/api/events":
            ok, _ = self.require_user_if_configured("Canlı yayın için giriş yapmalısınız.")
            if not ok:
                return
            # Server-Sent Events (Canlı yayın hattı)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            
            # İlk durumu hemen gönder
            ilk_durum = f"data: {json.dumps(get_state_payload())}\n\n".encode("utf-8")
            try:
                self.wfile.write(ilk_durum)
                self.wfile.flush()
            except Exception:
                return

            with sse_lock:
                sse_clients.append(self)
                
            # Bağlantıyı canlı tut
            try:
                while True:
                    time.sleep(15)
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with sse_lock:
                    if self in sse_clients:
                        sse_clients.remove(self)
            return

        # ---------------------------
        # ADMIN ENVANTER & ÜRÜN API (GET)
        # ---------------------------
        elif clean_path.startswith("/api/admin/"):
            if not self.check_admin_auth():
                self.send_json_res(401, {"success": False, "error": "Yetkisiz erişim. Geçerli bir X-Admin-Key başlığı gereklidir."})
                return

            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            if clean_path in ["/api/admin/ping", "/api/admin/health"]:
                self.send_json_res(200, {
                    "success": True, 
                    "server": "IoT Sulama Envanter API", 
                    "status": "online",
                    "ozet": database.envanter_ozeti()
                })
                return

            elif clean_path == "/api/admin/urunler":
                kategori = qs.get("kategori", [None])[0]
                sadece_kritik = qs.get("kritik", [""])[0] in ["1", "true", "True"]
                urunler = database.urunleri_listele(kategori=kategori, sadece_kritik=sadece_kritik)
                ozet = database.envanter_ozeti()
                self.send_json_res(200, {"success": True, "urunler": urunler, "ozet": ozet})
                return

            elif clean_path == "/api/admin/ozet":
                self.send_json_res(200, {"success": True, "ozet": database.envanter_ozeti()})
                return

            elif clean_path == "/api/admin/stok-hareketleri":
                urun_id = None
                limit = 50
                if "urun_id" in qs:
                    try:
                        urun_id = int(qs["urun_id"][0])
                    except (ValueError, TypeError):
                        self.send_json_res(400, {"success": False, "error": "Geçersiz urun_id parametresi."})
                        return
                if "limit" in qs:
                    try:
                        limit = max(1, min(500, int(qs["limit"][0])))
                    except (ValueError, TypeError):
                        self.send_json_res(400, {"success": False, "error": "Geçersiz limit parametresi."})
                        return
                hareketler = database.stok_hareketleri_listele(urun_id=urun_id, limit=limit)
                self.send_json_res(200, {"success": True, "hareketler": hareketler})
                return

            elif clean_path == "/api/admin/kullanicilar":
                kullanicilar = database.admin_kullanicilari_listele()
                self.send_json_res(200, {"success": True, "kullanicilar": kullanicilar})
                return

            elif clean_path == "/api/admin/talepler":
                talepler = database.iletisim_taleplerini_listele(limit=100)
                self.send_json_res(200, {"success": True, "talepler": talepler})
                return

            elif clean_path == "/api/admin/sistem":
                conn = database.get_connection()
                ayar_rows = conn.execute(
                    "SELECT anahtar, deger FROM ayarlar WHERE anahtar NOT IN ('admin_api_key', 'whitelist_sync_token')"
                ).fetchall()
                conn.close()
                ayarlar = [dict(r) for r in ayar_rows]
                self.send_json_res(200, {
                    "success": True,
                    "ayarlar": ayarlar,
                    "bugun_toplam_saniye": database.bugunku_toplam_sure(),
                    "son_kayitlar": database.son_kayitlari_getir(10),
                    "kuyular": get_state_payload().get("kuyular", [])
                })
                return

            elif clean_path == "/api/admin/guvenlik/banlar":
                self.send_json_res(200, {
                    "success": True,
                    "fail2ban": {
                        "nginx_limit_req": get_fail2ban_jail_status("nginx-limit-req"),
                        "sshd": get_fail2ban_jail_status("sshd"),
                    },
                    "app_lockouts": database.guvenlik_denemeleri_ozet(100),
                    "whitelist": {
                        "ips": read_current_whitelist_ips(),
                        "client_ip": self.get_client_ip(),
                    },
                })
                return

            elif clean_path == "/api/admin/guvenlik/girisler":
                client_ip = self.get_client_ip()
                try:
                    database.admin_ip_kaydet([client_ip])
                except Exception:
                    pass
                admin_ips = set(database.admin_bilinen_ipler(extra_ips=read_current_whitelist_ips() + [client_ip]))
                ssh_data = get_ssh_login_history(limit=80)
                web_data = database.admin_giris_kayitlari(limit=80)
                for entry in ssh_data.get("logins", []):
                    entry["yonetici_ip"] = str(entry.get("ip_adresi", "")).strip() in admin_ips
                for entry in web_data.get("logins", []):
                    entry["yonetici_ip"] = str(entry.get("ip_adresi", "")).strip() in admin_ips
                self.send_json_res(200, {
                    "success": True,
                    "ssh": ssh_data,
                    "web": web_data,
                    "admin_ips": sorted(admin_ips),
                    "current_admin_ip": client_ip,
                    "timezone": "UTC+3 (TR)",
                })
                return

            self.send_json_res(404, {"success": False, "error": "Bilinmeyen Admin GET rotası."})
            return

        # Statik dosyaları (HTML, CSS, JS, PWA) servis et
        return super().do_GET()

    def do_POST(self):
        try:
            content_length = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            self.send_json_res(400, {"success": False, "error": "Geçersiz Content-Length başlığı."})
            return

        if content_length < 0 or content_length > MAX_BODY_BYTES:
            self.send_json_res(413, {"success": False, "error": "İstek gövdesi izin verilen sınırı aşıyor."})
            return

        body = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            req_data = json.loads(body.decode("utf-8"))
            if not isinstance(req_data, dict):
                req_data = {}
        except Exception:
            req_data = {}

        clean_path = urlparse(self.path).path
        client_ip = self.get_client_ip()
        user_agent = self.headers.get("User-Agent", "")

        def send_json(status_code, data, token_cookie=None, clear_cookie=False):
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key, X-Admin-API-Key, X-Whitelist-Token")
            is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
            sec_flag = "; Secure" if is_https else ""
            if token_cookie:
                self.send_header("Set-Cookie", f"session_token={token_cookie}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax{sec_flag}")
            elif clear_cookie:
                self.send_header("Set-Cookie", f"session_token=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{sec_flag}")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode("utf-8"))

        # ---------------------------
        # OTOMATİK BEYAZ LİSTE SENKRONİZASYONU (HTTPS + TOKEN)
        # ---------------------------
        if clean_path == "/api/whitelist/sync":
            if database.kontrol_whitelist_engeli(client_ip):
                send_json(429, {"success": False, "error": "Çok fazla hatalı beyaz liste denemesi. 15 dakika bekleyin."})
                return

            wl_token = self.headers.get("X-Whitelist-Token", "").strip()
            ok = database.verify_whitelist_sync_token(wl_token)
            database.kaydet_guvenlik_denemesi('WHITELIST_SYNC', 'whitelist_token', client_ip, basarili=ok)
            if not ok:
                send_json(401, {"success": False, "error": "Geçersiz X-Whitelist-Token."})
                return

            res = sync_admin_whitelist(client_ip)
            send_json(200 if res.get("success") else 500, res)
            return

        # ---------------------------
        # İLETİŞİM / TEKLİF TALEBİ (GENEL)
        # ---------------------------
        elif clean_path == "/api/contact":
            ad_soyad = req_data.get("ad_soyad", "")
            telefon = req_data.get("telefon", "")
            konum = req_data.get("konum", "")
            kuyu_sayisi = req_data.get("kuyu_sayisi", "1")
            res = database.iletisim_talebi_kaydet(ad_soyad, telefon, konum, kuyu_sayisi, client_ip)
            status_code = 200 if res.get("success") else (429 if res.get("rate_limited") else 400)
            send_json(status_code, res)
            return

        # ---------------------------
        # KİMLİK DOĞRULAMA (AUTH) API
        # ---------------------------
        elif clean_path == "/api/auth/send-otp":
            if not REGISTRATION_ENABLED:
                send_json(503, {"success": False, "error": "Yeni kullanıcı kaydı şu an geçici olarak devre dışıdır."})
                return

            telefon = req_data.get("telefon", "")
            telefon_norm = database.normalize_phone(telefon)
            if len(telefon_norm) < 10 or len(telefon_norm) > 11:
                send_json(400, {"success": False, "error": "Lütfen geçerli bir telefon numarası girin (Örn: 05XX XXX XX XX)."})
                return

            # Zaten kayıtlı mı?
            conn = database.get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM kullanicilar WHERE telefon = ?", (telefon_norm,))
            var_mi = cursor.fetchone()
            conn.close()
            if var_mi:
                send_json(400, {"success": False, "error": "Bu telefon numarası zaten kayıtlı. Giriş yapabilir veya şifrenizi kurtarabilirsiniz."})
                return

            basarili, mesaj, kod = sms_service.kod_gonder(telefon_norm)
            resp = {"success": basarili, "message": mesaj}
            if not sms_service.NETGSM_CONFIG["aktif"] and os.environ.get("AGRO_DEMO_OTP") == "1":
                resp["demo_kod"] = kod
            send_json(200 if basarili else 400, resp)
            return

        elif clean_path == "/api/auth/register":
            if not REGISTRATION_ENABLED:
                send_json(503, {"success": False, "error": "Yeni kullanıcı kaydı şu an geçici olarak devre dışıdır."})
                return

            ad_soyad = req_data.get("ad_soyad", "")
            telefon = req_data.get("telefon", "")
            sifre = req_data.get("sifre", "")
            dogrulama_kodu = req_data.get("dogrulama_kodu", "")

            telefon_norm = database.normalize_phone(telefon)

            # SMS Kod Kontrolü (Zorunlu)
            kod_gecerli, kod_mesaj = sms_service.kod_dogrula(telefon_norm, dogrulama_kodu)
            if not kod_gecerli:
                send_json(400, {"success": False, "error": kod_mesaj})
                return

            res = database.kullanici_olustur(ad_soyad, telefon, sifre)
            if res.get("success"):
                giris_res = database.kullanici_giris(telefon, sifre, client_ip, user_agent)
                token = giris_res.get("token")
                res["token"] = token
                res["user"] = giris_res.get("user")
                send_json(200, res, token_cookie=token)
            else:
                send_json(400, res)
            return

        elif clean_path == "/api/auth/login":
            telefon = req_data.get("telefon", "")
            sifre = req_data.get("sifre", "")

            res = database.kullanici_giris(telefon, sifre, client_ip, user_agent)
            status_code = 200 if res.get("success") else (429 if res.get("locked") else 400)
            token = res.get("token") if res.get("success") else None
            send_json(status_code, res, token_cookie=token)
            return

        elif clean_path == "/api/auth/recover":
            eski_telefon = req_data.get("eski_telefon", "")
            kurtarma_kodu = req_data.get("kurtarma_kodu", "")
            yeni_telefon = req_data.get("yeni_telefon", "")
            yeni_sifre = req_data.get("yeni_sifre", "")

            res = database.kullanici_kurtar(eski_telefon, kurtarma_kodu, yeni_telefon, yeni_sifre, client_ip)
            status_code = 200 if res.get("success") else 400
            token = res.get("token") if res.get("success") else None
            send_json(status_code, res, token_cookie=token)
            return

        elif clean_path == "/api/auth/logout":
            token = self.get_auth_token()
            if token:
                database.oturum_kapat(token)
            send_json(200, {"success": True}, clear_cookie=True)
            return

        # ---------------------------
        # KUYU KONTROLÜ (YETKİ KORUMALI)
        # ---------------------------
        elif clean_path == "/api/control":
            user = self.get_current_user()
            if database.toplam_kullanici_sayisi() > 0 and not user:
                send_json(401, {"success": False, "error": "Kuyu kontrolü için giriş yapmalısınız."})
                return

            action = str(req_data.get("action") or "").upper().strip()
            if action not in ("START", "STOP"):
                send_json(400, {"success": False, "error": "Geçersiz kontrol komutu. (START veya STOP olmalıdır)"})
                return

            try:
                kuyu_id = int(req_data.get("kuyu_id", 1))
            except (ValueError, TypeError):
                send_json(400, {"success": False, "error": "Geçersiz kuyu_id değeri."})
                return

            if action == "START":
                raw_dur = req_data.get("duration_minutes")
                if raw_dur is None:
                    raw_dur = req_data.get("duration", 30)
                try:
                    sure_dk = int(raw_dur)
                except (ValueError, TypeError):
                    send_json(400, {"success": False, "error": "Geçersiz sulama süresi."})
                    return
                if sure_dk < 1 or sure_dk > 720:
                    send_json(400, {"success": False, "error": "Sulama süresi 1 ile 720 dakika arasında olmalıdır."})
                    return
            else:
                sure_dk = 0

            tetikleyen = user["ad_soyad"] if user else "WEB_PANEL"
            
            with state_lock:
                target_kuyu = next((k for k in kuyular if k["id"] == kuyu_id), None)
                if not target_kuyu:
                    send_json(404, {"success": False, "error": f"#{kuyu_id} numaralı kuyu bulunamadı."})
                    return

                if action == "START":
                    # Zaten çalışıyorsa önceki kaydı kapat ki yetim 'CALISIYOR' kaydı kalmasın
                    if target_kuyu["pompa_acik"] and target_kuyu["aktif_log_id"]:
                        eski_gecen = (target_kuyu["toplam_sure_dakika"] * 60) - target_kuyu["kalan_saniye"]
                        eski_log_id = target_kuyu["aktif_log_id"]
                        threading.Thread(
                            target=database.log_sulama_bitir,
                            args=(eski_log_id, max(0, eski_gecen), f"{tetikleyen} (SÜRE YENİLENDİ - {target_kuyu['kuyu_adi']})"),
                            daemon=True
                        ).start()

                    target_kuyu["pompa_acik"] = True
                    target_kuyu["toplam_sure_dakika"] = sure_dk
                    target_kuyu["kalan_saniye"] = sure_dk * 60
                    if target_kuyu["simulator_modu"]:
                        target_kuyu["akim"] = 14.8
                    log_id = database.log_sulama_baslat(
                        sure_dk,
                        tetikleyen=f"{tetikleyen} ({target_kuyu['kuyu_adi']})",
                        kuyu_id=target_kuyu["id"]
                    )
                    target_kuyu["aktif_log_id"] = log_id

                elif action == "STOP":
                    gecen_sn = (target_kuyu["toplam_sure_dakika"] * 60) - target_kuyu["kalan_saniye"]
                    target_kuyu["pompa_acik"] = False
                    target_kuyu["kalan_saniye"] = 0
                    target_kuyu["akim"] = 0.0
                    log_id = target_kuyu["aktif_log_id"]
                    target_kuyu["aktif_log_id"] = None
                    if log_id:
                        durduran = f"{tetikleyen} (DURDURDU - {target_kuyu['kuyu_adi']})"
                        threading.Thread(
                            target=database.log_sulama_bitir,
                            args=(log_id, max(0, gecen_sn), durduran),
                            daemon=True
                        ).start()

                kuyu_kopya = dict(target_kuyu)

            broadcast_state()
            send_json(200, {"success": True, "durum": get_state_payload(), "kuyu": kuyu_kopya})
            return

        elif clean_path == "/api/simulator/toggle":
            user = self.get_current_user()
            if database.toplam_kullanici_sayisi() > 0 and not user:
                send_json(401, {"success": False, "error": "Simülatör kontrolü için giriş yapmalısınız."})
                return

            raw_kuyu_id = req_data.get("kuyu_id")
            kuyu_id = None
            if raw_kuyu_id is not None and raw_kuyu_id != "":
                try:
                    kuyu_id = int(raw_kuyu_id)
                except (ValueError, TypeError):
                    send_json(400, {"success": False, "error": "Geçersiz kuyu_id değeri."})
                    return

            with state_lock:
                if kuyu_id is not None:
                    k = next((x for x in kuyular if x["id"] == kuyu_id), None)
                    if not k:
                        send_json(404, {"success": False, "error": f"#{kuyu_id} numaralı kuyu bulunamadı."})
                        return
                    k["simulator_modu"] = not k["simulator_modu"]
                    if not k["simulator_modu"]:
                        k["kuyu_cevrimici"] = False
                    durum = k["simulator_modu"]
                else:
                    yeni_durum = not kuyular[0]["simulator_modu"]
                    for k in kuyular:
                        k["simulator_modu"] = yeni_durum
                        if not yeni_durum:
                            k["kuyu_cevrimici"] = False
                    durum = yeni_durum

            broadcast_state()
            send_json(200, {"success": True, "simulator_modu": durum, "durum": get_state_payload()})
            return

        elif clean_path == "/api/esp32/heartbeat":
            try:
                kuyu_id = int(req_data.get("kuyu_id", 1))
            except (ValueError, TypeError):
                send_json(400, {"success": False, "error": "Geçersiz kuyu_id değeri."})
                return

            with state_lock:
                target_kuyu = next((k for k in kuyular if k["id"] == kuyu_id), None)
                if not target_kuyu:
                    send_json(404, {"success": False, "error": f"#{kuyu_id} numaralı kuyu bulunamadı."})
                    return

                target_kuyu["kuyu_cevrimici"] = True
                target_kuyu["son_gorulme"] = time.time()
                if "voltaj" in req_data:
                    target_kuyu["voltaj"] = req_data["voltaj"]
                if "sinyal_gucu" in req_data:
                    target_kuyu["sinyal_gucu"] = req_data["sinyal_gucu"]
                if "akim" in req_data:
                    target_kuyu["akim"] = req_data["akim"]
                    
                cevap = {
                    "kuyu_id": target_kuyu["id"],
                    "pompa_acik": target_kuyu["pompa_acik"],
                    "kalan_saniye": target_kuyu["kalan_saniye"]
                }
            broadcast_state()
            send_json(200, cevap)
            return

        # ---------------------------
        # ADMIN ENVANTER & ÜRÜN API (POST)
        # ---------------------------
        elif clean_path.startswith("/api/admin/"):
            if not self.check_admin_auth():
                send_json(401, {"success": False, "error": "Yetkisiz erişim. Geçerli bir X-Admin-Key başlığı gereklidir."})
                return

            action = str(req_data.get("action", "")).upper().strip()

            def parse_int_id(val, field_name):
                try:
                    return int(val), None
                except (ValueError, TypeError):
                    return None, f"Geçersiz {field_name} değeri."

            if clean_path in ["/api/admin/urunler/ekle"] or (clean_path == "/api/admin/urunler" and action == "EKLE"):
                res = database.urun_ekle(
                    req_data.get("kod", ""),
                    req_data.get("ad", ""),
                    req_data.get("kategori", "Donanım"),
                    req_data.get("fiyat", 0.0),
                    req_data.get("stok", 0),
                    req_data.get("kritik_stok", 5),
                    req_data.get("aciklama", "")
                )
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path in ["/api/admin/urunler/guncelle"] or (clean_path == "/api/admin/urunler" and action == "GUNCELLE"):
                urun_id = req_data.get("urun_id")
                if not urun_id:
                    send_json(400, {"success": False, "error": "urun_id zorunludur."})
                    return
                uid, err = parse_int_id(urun_id, "urun_id")
                if err:
                    send_json(400, {"success": False, "error": err})
                    return
                res = database.urun_guncelle(
                    uid,
                    req_data.get("ad"),
                    req_data.get("kategori"),
                    req_data.get("fiyat"),
                    req_data.get("kritik_stok"),
                    req_data.get("aciklama")
                )
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path in ["/api/admin/urunler/stok"] or (clean_path == "/api/admin/urunler" and action == "STOK"):
                urun_id = req_data.get("urun_id")
                miktar = req_data.get("miktar")
                if not urun_id or miktar is None:
                    send_json(400, {"success": False, "error": "urun_id ve miktar zorunludur."})
                    return
                uid, err = parse_int_id(urun_id, "urun_id")
                if err:
                    send_json(400, {"success": False, "error": err})
                    return
                res = database.urun_stok_guncelle(
                    uid,
                    miktar,
                    req_data.get("islem_turu", "GIRIS"),
                    req_data.get("aciklama", "")
                )
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path in ["/api/admin/urunler/sil"] or (clean_path == "/api/admin/urunler" and action == "SIL"):
                urun_id = req_data.get("urun_id")
                if not urun_id:
                    send_json(400, {"success": False, "error": "urun_id zorunludur."})
                    return
                uid, err = parse_int_id(urun_id, "urun_id")
                if err:
                    send_json(400, {"success": False, "error": err})
                    return
                res = database.urun_sil(uid)
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path == "/api/admin/kullanicilar/ekle":
                res = database.kullanici_olustur(
                    req_data.get("ad_soyad", ""),
                    req_data.get("telefon", ""),
                    req_data.get("sifre", "")
                )
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path == "/api/admin/kullanicilar/sifre":
                kullanici_id = req_data.get("kullanici_id")
                yeni_sifre = str(req_data.get("yeni_sifre", ""))
                uid, err = parse_int_id(kullanici_id, "kullanici_id")
                if err or len(yeni_sifre) < 4:
                    send_json(400, {"success": False, "error": "Geçerli bir kullanici_id ve en az 4 karakterli yeni_sifre gereklidir."})
                    return
                ok = database.admin_sifre_guncelle(uid, yeni_sifre)
                if ok:
                    send_json(200, {"success": True})
                else:
                    send_json(404, {"success": False, "error": "Kullanıcı bulunamadı veya şifre güncellenemedi."})
                return

            elif clean_path == "/api/admin/kullanicilar/telefon":
                kullanici_id = req_data.get("kullanici_id")
                yeni_telefon = str(req_data.get("yeni_telefon", ""))
                uid, err = parse_int_id(kullanici_id, "kullanici_id")
                if err or not yeni_telefon:
                    send_json(400, {"success": False, "error": "Geçerli bir kullanici_id ve yeni_telefon zorunludur."})
                    return
                res = database.admin_telefon_guncelle(uid, yeni_telefon)
                send_json(200 if res.get("success") else 400, res)
                return

            elif clean_path == "/api/admin/kullanicilar/kurtarma-yenile":
                kullanici_id = req_data.get("kullanici_id")
                uid, err = parse_int_id(kullanici_id, "kullanici_id")
                if err:
                    send_json(400, {"success": False, "error": err})
                    return
                yeni_kod = database.admin_kurtarma_kodu_yenile(uid)
                if yeni_kod:
                    send_json(200, {"success": True, "yeni_kurtarma_kodu": yeni_kod})
                else:
                    send_json(404, {"success": False, "error": "Kullanıcı bulunamadı."})
                return

            elif clean_path == "/api/admin/kullanicilar/sil":
                kullanici_id = req_data.get("kullanici_id")
                uid, err = parse_int_id(kullanici_id, "kullanici_id")
                if err:
                    send_json(400, {"success": False, "error": err})
                    return
                ok = database.admin_kullanici_sil(uid)
                if ok:
                    send_json(200, {"success": True})
                else:
                    send_json(404, {"success": False, "error": "Kullanıcı bulunamadı."})
                return

            elif clean_path == "/api/admin/guvenlik/unban":
                ip_raw = str(req_data.get("ip", "")).strip()
                kaynak = str(req_data.get("kaynak", "all")).strip().lower()
                try:
                    clean_ip = str(ipaddress.ip_address(ip_raw))
                except ValueError:
                    send_json(400, {"success": False, "error": "Geçersiz IP adresi."})
                    return

                if kaynak not in ("nginx-limit-req", "sshd", "app", "all"):
                    send_json(400, {"success": False, "error": "Geçersiz kaynak parametresi."})
                    return

                sonuclar = {}
                if kaynak in ("nginx-limit-req", "all"):
                    ok, msg = run_fail2ban_ip_action("nginx-limit-req", "unbanip", clean_ip)
                    sonuclar["nginx-limit-req"] = {"ok": ok, "detail": msg}
                if kaynak in ("sshd", "all"):
                    ok, msg = run_fail2ban_ip_action("sshd", "unbanip", clean_ip)
                    sonuclar["sshd"] = {"ok": ok, "detail": msg}
                if kaynak in ("app", "all"):
                    silinen = database.guvenlik_denemeleri_temizle(clean_ip)
                    sonuclar["app"] = {"ok": True, "deleted": silinen}

                send_json(200, {"success": True, "ip": clean_ip, "sonuclar": sonuclar})
                return

            elif clean_path == "/api/admin/guvenlik/ban":
                ip_raw = str(req_data.get("ip", "")).strip()
                jail = str(req_data.get("jail", "nginx-limit-req")).strip()
                try:
                    clean_ip = str(ipaddress.ip_address(ip_raw))
                except ValueError:
                    send_json(400, {"success": False, "error": "Geçersiz IP adresi."})
                    return

                if jail not in ALLOWED_FAIL2BAN_JAILS:
                    send_json(400, {"success": False, "error": "Geçersiz Fail2Ban jail adı."})
                    return

                if clean_ip in (set(SERVER_STATIC_WHITELIST) | {client_ip}):
                    send_json(400, {"success": False, "error": "Sunucu, localhost veya kendi IP adresiniz banlanamaz."})
                    return

                ok, msg = run_fail2ban_ip_action(jail, "banip", clean_ip)
                send_json(200 if ok else 500, {"success": ok, "ip": clean_ip, "jail": jail, "detail": msg})
                return

            send_json(404, {"success": False, "error": "Bilinmeyen Admin POST rotası."})
            return

        send_json(404, {"success": False, "error": "İstenen API uç noktası bulunamadı."})

def get_local_ip():
    """Cihazın yerel ağ IP adresini tespit eder (uzaktan erişim bilgisi için)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def run_server():
    database.init_db()
    # Emniyet zamanlayıcısını başlat
    t = threading.Thread(target=timer_worker, daemon=True)
    t.start()
    
    server_address = (HOST, PORT)
    httpd = ThreadingHTTPServer(server_address, KuyuHandler)
    
    local_url = f"http://localhost:{PORT}"
    local_ip = get_local_ip()
    network_url = f"http://{local_ip}:{PORT}"

    print("============================================================")
    print("🌱 AKILLI KUYU SULAMA SİSTEMİ AKTİF!")
    print(f"🔗 Tarayıcı Linki (PC):     {local_url}")
    print(f"📱 Telefon / Yerel Ağ:      {network_url}")
    print(f"⚡ Kontrol Paneli:          {local_url}/dashboard.html")
    print(">> Düşük Bellek Kullanımı:  Sadece ~15 MB RAM!")
    if os.environ.get("NO_BROWSER") != "1" and (sys.platform == "win32" or os.environ.get("DISPLAY")):
        print(f">> Varsayılan tarayıcı otomatik açılıyor: {local_url}")
        print("============================================================")

        # Varsayılan tarayıcıda sunucu adresini otomatik aç
        def open_browser():
            time.sleep(0.6)
            webbrowser.open(local_url)

        threading.Thread(target=open_browser, daemon=True).start()
    else:
        print(">> Headless Sunucu Modu (Tarayıcı açma devre dışı)")
        print("============================================================")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nSunucu kapatıldı.")

if __name__ == "__main__":
    if "--rotate-keys" in sys.argv:
        database.init_db()
        keys = database.rotate_security_tokens()
        print("=== YENI GUVENLIK ANAHTARLARI OLUSTURULDU ===")
        print(f"admin_api_key       : {keys['admin_api_key']}")
        print(f"whitelist_sync_token: {keys['whitelist_sync_token']}")
        sys.exit(0)
    if "--show-keys" in sys.argv:
        database.init_db()
        adm_key = database.get_admin_api_key()
        wl_tok = database.get_whitelist_sync_token()
        print("=== IOT SULAMA YONETIM ANAHTARLARI ===")
        print(f"admin_api_key       : {adm_key}")
        print(f"whitelist_sync_token: {wl_tok}")
        print("\nadmin_config.json ornegi:")
        print(json.dumps({
            "server_url": f"http://{SERVER_PUBLIC_IP}" if SERVER_PUBLIC_IP else "http://127.0.0.1:8080",
            "admin_api_key": adm_key,
            "whitelist_sync_token": wl_tok,
            "auto_sync_interval_sec": 20,
            "minimize_to_tray": True,
        }, indent=2, ensure_ascii=False))
        sys.exit(0)
    run_server()
