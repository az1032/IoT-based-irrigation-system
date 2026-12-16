// IoT Sulama - Kuyu Yönetim Paneli İstemci Mantığı
let latestState = null;
let selectedWellId = null;
let selectedDuration = 30;
let deferredPrompt = null;
let historyTimer = null;

// DOM Elemanları - Sol Menü & Kuyu Listesi
const sidebarWellsList = document.getElementById('sidebar-wells-list');
const wellCountBadge = document.getElementById('well-count-badge');
const totalIrrigationToday = document.getElementById('total-irrigation-today');

// DOM Elemanları - Sağ Çalışma Penceresi
const emptyWellState = document.getElementById('empty-well-state');
const activeWellControls = document.getElementById('active-well-controls');
const activeWellDot = document.getElementById('active-well-dot');
const activeWellStatusText = document.getElementById('active-well-status-text');
const activeWellIdBadge = document.getElementById('active-well-id-badge');
const activeWellName = document.getElementById('active-well-name');
const activeWellLocation = document.getElementById('active-well-location');
const countdownDisplay = document.getElementById('countdown-display');
const pumpVisual = document.getElementById('pump-visual');
const coreIconContainer = document.getElementById('core-icon-container');
const chips = document.querySelectorAll('.chip');
const masterBtn = document.getElementById('master-btn');
const btnIcon = document.getElementById('btn-icon');
const btnLabel = document.getElementById('btn-label');
const valVoltage = document.getElementById('val-voltage');
const valCurrent = document.getElementById('val-current');
const valSignal = document.getElementById('val-signal');
const valWater = document.getElementById('val-water');
const historyList = document.getElementById('history-list');

// Üst Menü & Global Göstergeler (Sağ En Üstte Kullanıcı Profili)
const globalStatusDot = document.getElementById('global-status-dot');
const globalStatusText = document.getElementById('global-status-text');
const simToggleBtn = document.getElementById('sim-toggle-btn');
const simText = document.getElementById('sim-text');
const userDisplayName = document.getElementById('user-display-name');
const userPhone = document.getElementById('user-phone');
const userAvatar = document.getElementById('user-avatar');
const btnLogout = document.getElementById('btn-logout');

// PWA Yükleme Bannerı
const pwaBanner = document.getElementById('pwa-banner');
const pwaInstallBtn = document.getElementById('pwa-install-btn');

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// 1. Önbellek ve Servis Çalışanı Sıfırlayıcı
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations().then(regs => {
    for (let reg of regs) reg.unregister();
  });
}
if ('caches' in window) {
  caches.keys().then(names => {
    for (let name of names) caches.delete(name);
  });
}

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPrompt = e;
  if (pwaBanner) pwaBanner.classList.remove('hidden');
});

if (pwaInstallBtn) {
  pwaInstallBtn.addEventListener('click', async () => {
    if (deferredPrompt) {
      deferredPrompt.prompt();
      const { outcome } = await deferredPrompt.userChoice;
      if (outcome === 'accepted' && pwaBanner) {
        pwaBanner.classList.add('hidden');
      }
      deferredPrompt = null;
    }
  });
}

// 2. Auth Başlık Yardımcısı
function getAuthHeaders() {
  const token = localStorage.getItem('agro_token');
  const headers = { 'Content-Type': 'application/json' };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

// 3. Titreşim (Haptic Feedback)
function vibrate(ms) {
  if (navigator.vibrate) {
    navigator.vibrate(ms);
  }
}

// 4. Zaman Formatlayıcı (Saniye -> SS:DD:SN)
function formatTime(totalSeconds) {
  const sec = Math.max(0, parseInt(totalSeconds, 10) || 0);
  const hours = Math.floor(sec / 3600);
  const minutes = Math.floor((sec % 3600) / 60);
  const seconds = sec % 60;
  return [
    hours.toString().padStart(2, '0'),
    minutes.toString().padStart(2, '0'),
    seconds.toString().padStart(2, '0')
  ].join(':');
}

// 5. SOL MENÜDE KAYITLI KUYULARI RENDER ET
function renderSidebarWells(kuyular) {
  if (!sidebarWellsList) return;
  if (!kuyular || kuyular.length === 0) {
    sidebarWellsList.innerHTML = `
      <div class="py-12 text-center text-slate-500 text-xs">
        Kullanıcıya ait kayıtlı kuyu bulunamadı.
      </div>
    `;
    return;
  }

  if (wellCountBadge) {
    wellCountBadge.textContent = `${kuyular.length} Kuyu Kayıtlı`;
  }

  sidebarWellsList.innerHTML = kuyular.map((kuyu) => {
    const isRunning = !!kuyu.pompa_acik;
    const isOnline = kuyu.kuyu_cevrimici !== false;
    const isSelected = selectedWellId === kuyu.id;

    let badgeClass = '';
    let badgeDotClass = '';
    let badgeText = '';

    if (!isOnline) {
      badgeClass = 'bg-red-500/10 text-red-400 border border-red-500/30';
      badgeDotClass = 'bg-red-500';
      badgeText = 'Çevrimdışı';
    } else if (isRunning) {
      badgeClass = 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/50 animate-pulse';
      badgeDotClass = 'bg-emerald-400 shadow-[0_0_8px_#34d399]';
      badgeText = 'Çalışıyor';
    } else {
      badgeClass = 'bg-slate-800 text-slate-300 border border-slate-700/80';
      badgeDotClass = 'bg-slate-400';
      badgeText = 'Beklemede';
    }

    const kalanMetin = formatTime(kuyu.kalan_saniye || 0);
    const activeClass = isSelected ? 'active' : '';
    const runningClass = isRunning ? 'running' : '';
    const wellId = parseInt(kuyu.id, 10) || 1;
    const wellName = escapeHtml(kuyu.kuyu_adi);
    const wellLoc = escapeHtml(kuyu.konum || 'Ana Saha');
    const wellWater = escapeHtml(kuyu.su_seviyesi || 'NORMAL');
    const wellVolt = escapeHtml(kuyu.voltaj ?? 220);
    const wellSignal = escapeHtml(kuyu.sinyal_gucu ?? 88);

    return `
      <div 
        class="sidebar-well-item ${activeClass} ${runningClass} group"
        onclick="selectWell(${wellId})"
      >
        ${isRunning ? '<div class="absolute -right-8 -top-8 w-28 h-28 rounded-full bg-emerald-500/10 blur-2xl pointer-events-none"></div>' : ''}

        <div class="flex items-center justify-between gap-2 mb-2">
          <span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold ${badgeClass}">
            <span class="w-2 h-2 rounded-full ${badgeDotClass}"></span>
            <span>${badgeText}</span>
          </span>
          <span class="text-[10px] font-mono font-bold text-slate-400 bg-slate-800 px-2 py-0.5 rounded-md border border-slate-700/60">
            #${wellId}
          </span>
        </div>

        <h3 class="text-sm font-black text-white group-hover:text-emerald-400 transition-colors tracking-tight">
          ${wellName}
        </h3>
        <p class="text-[11px] text-slate-400 font-medium mt-0.5">
          ${wellLoc}
        </p>

        ${isRunning ? `
          <div class="mt-2.5 p-2 rounded-xl bg-emerald-950/50 border border-emerald-500/40 flex items-center justify-between text-xs">
            <span class="text-[10px] font-bold text-emerald-400 uppercase tracking-wider flex items-center gap-1">
              <svg class="w-3.5 h-3.5 animate-spin text-emerald-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <line x1="12" y1="2" x2="12" y2="6"></line>
                <line x1="12" y1="18" x2="12" y2="22"></line>
                <line x1="4.93" y1="4.93" x2="7.76" y2="7.76"></line>
                <line x1="16.24" y1="16.24" x2="19.07" y2="19.07"></line>
                <line x1="2" y1="12" x2="6" y2="12"></line>
                <line x1="18" y1="12" x2="22" y2="12"></line>
              </svg>
              Sulama
            </span>
            <span class="font-mono font-black text-white text-xs">${kalanMetin}</span>
          </div>
        ` : ''}

        <div class="grid grid-cols-2 gap-1.5 mt-3 pt-2.5 border-t border-slate-800/80 text-[10px]">
          <div class="flex items-center gap-1.5 text-slate-400">
            <span class="text-amber-400 font-bold">V:</span>
            <span class="font-bold text-slate-200">${wellVolt}V</span>
          </div>
          <div class="flex items-center gap-1.5 text-slate-400">
            <span class="text-emerald-400 font-bold">A:</span>
            <span class="font-bold text-slate-200">${(Number(kuyu.akim) || 0).toFixed(1)}A</span>
          </div>
          <div class="flex items-center gap-1.5 text-slate-400">
            <span class="text-sky-400 font-bold">GSM:</span>
            <span class="font-bold text-slate-200">%${wellSignal}</span>
          </div>
          <div class="flex items-center gap-1.5 text-slate-400">
            <span class="text-emerald-400 font-bold">Su:</span>
            <span class="font-bold text-emerald-400">${wellWater}</span>
          </div>
        </div>

        <div class="mt-2 text-right">
          <span class="text-[10px] font-bold ${isSelected ? 'text-emerald-400' : 'text-slate-500 group-hover:text-slate-300'} transition-colors inline-flex items-center gap-1">
            <span>${isSelected ? 'Seçili Kuyu ✓' : 'Yönetim İçin Seç →'}</span>
          </span>
        </div>
      </div>
    `;
  }).join('');
}

// 6. KUYU SEÇİM FONKSİYONU
window.selectWell = function(wellId) {
  vibrate(15);
  selectedWellId = wellId;

  if (emptyWellState) emptyWellState.classList.add('hidden');
  if (activeWellControls) activeWellControls.classList.remove('hidden');

  if (latestState && latestState.kuyular) {
    renderSidebarWells(latestState.kuyular);
    const activeKuyu = latestState.kuyular.find(k => k.id === selectedWellId);
    if (activeKuyu) {
      updateSimulatorBadge(activeKuyu.simulator_modu);
    }
  }

  updateActiveWellUI();
  loadHistory();
};

// 7. SAĞ ÇALIŞMA PENCERESİNİ GÜNCELLE
function updateActiveWellUI() {
  if (!selectedWellId || !latestState) return;
  const kuyular = latestState.kuyular || [latestState];
  const kuyu = kuyular.find(k => k.id === selectedWellId);
  if (!kuyu) return;

  const isRunning = !!kuyu.pompa_acik;
  const isOnline = kuyu.kuyu_cevrimici !== false;

  if (activeWellName) activeWellName.textContent = kuyu.kuyu_adi;
  if (activeWellLocation) activeWellLocation.textContent = `${kuyu.konum || 'Ana Saha'} • Derinlik: ${kuyu.derinlik || '100m'}`;
  if (activeWellIdBadge) activeWellIdBadge.textContent = `#${kuyu.id}`;

  if (activeWellDot && activeWellStatusText) {
    if (!isOnline) {
      activeWellDot.className = 'dot dot-offline';
      activeWellStatusText.textContent = 'ÇEVRİMDIŞI / SİNYAL YOK';
      activeWellStatusText.className = 'text-xs font-bold text-red-400 uppercase tracking-wider';
    } else if (isRunning) {
      activeWellDot.className = 'dot dot-pumping';
      activeWellStatusText.textContent = 'SULAMA DEVAM EDİYOR';
      activeWellStatusText.className = 'text-xs font-bold text-sky-400 uppercase tracking-wider';
    } else {
      activeWellDot.className = 'dot dot-online';
      activeWellStatusText.textContent = 'KUYU HAZIR / BEKLEMEDE';
      activeWellStatusText.className = 'text-xs font-bold text-emerald-400 uppercase tracking-wider';
    }
  }

  if (isRunning) {
    if (countdownDisplay) countdownDisplay.textContent = formatTime(kuyu.kalan_saniye || 0);
    if (pumpVisual) pumpVisual.className = 'pump-visual running';
    if (coreIconContainer) coreIconContainer.className = 'flex items-center justify-center text-white';

    chips.forEach(c => {
      c.disabled = true;
    });

    if (masterBtn) {
      masterBtn.className = 'master-btn btn-stop';
      if (btnLabel) btnLabel.textContent = 'SULAMAYI DURDUR';
      if (btnIcon) {
        btnIcon.innerHTML = `
          <svg class="w-6 h-6 fill-current" viewBox="0 0 24 24">
            <rect x="6" y="6" width="12" height="12" rx="2"></rect>
          </svg>
        `;
      }
    }
  } else {
    if (countdownDisplay) countdownDisplay.textContent = formatTime(selectedDuration * 60);
    if (pumpVisual) pumpVisual.className = 'pump-visual idle';
    if (coreIconContainer) coreIconContainer.className = 'flex items-center justify-center text-sky-400';

    chips.forEach(c => {
      c.disabled = false;
      const chipMin = parseInt(c.dataset.min, 10);
      if (chipMin === selectedDuration) {
        c.classList.add('active');
      } else {
        c.classList.remove('active');
      }
    });

    if (masterBtn) {
      masterBtn.className = 'master-btn btn-start';
      if (btnLabel) btnLabel.textContent = 'SULAMAYI BAŞLAT';
      if (btnIcon) {
        btnIcon.innerHTML = `
          <svg class="w-6 h-6 fill-none stroke-current" viewBox="0 0 24 24" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon>
          </svg>
        `;
      }
    }
  }

  if (valVoltage) valVoltage.textContent = `${kuyu.voltaj ?? 220} V`;
  if (valCurrent) valCurrent.textContent = `${(Number(kuyu.akim) || 0).toFixed(1)} A`;
  if (valSignal) valSignal.textContent = `%${kuyu.sinyal_gucu ?? 88}`;
  if (valWater) {
    valWater.textContent = kuyu.su_seviyesi || 'NORMAL';
    valWater.className = (kuyu.su_seviyesi === 'NORMAL') 
      ? 'text-sm font-black text-emerald-400 block' 
      : 'text-sm font-black text-red-400 block';
  }
}

// 8. SÜRE SEÇİM ÇİPLERİ
chips.forEach(chip => {
  chip.addEventListener('click', () => {
    vibrate(10);
    chips.forEach(c => c.classList.remove('active'));
    chip.classList.add('active');
    selectedDuration = parseInt(chip.dataset.min, 10);

    if (selectedWellId && latestState && latestState.kuyular) {
      const kuyu = latestState.kuyular.find(k => k.id === selectedWellId);
      if (kuyu && !kuyu.pompa_acik && countdownDisplay) {
        countdownDisplay.textContent = formatTime(selectedDuration * 60);
      }
    }
  });
});

// 9. ANA BAŞLAT / DURDUR MASTER BUTONU
if (masterBtn) {
  masterBtn.addEventListener('click', async () => {
    if (!selectedWellId) {
      alert('Lütfen önce soldaki listeden işlem yapmak istediğiniz bir kuyuyu seçiniz.');
      return;
    }

    vibrate(30);
    const kuyu = (latestState?.kuyular || []).find(k => k.id === selectedWellId);
    const isCurrentlyRunning = !!kuyu?.pompa_acik;

    masterBtn.disabled = true;

    try {
      if (!isCurrentlyRunning) {
        const res = await fetch('/api/control', {
          method: 'POST',
          headers: getAuthHeaders(),
          body: JSON.stringify({ 
            action: 'START',
            duration: selectedDuration,
            kuyu_id: selectedWellId
          })
        });
        const data = await res.json();
        if (!res.ok) {
          if (res.status === 401) {
            alert(data.error || 'Bu işlem için oturum açmalısınız.');
            window.location.href = '/login.html';
            return;
          }
          alert(data.error || 'Sulama başlatılamadı.');
          return;
        }
      } else {
        if (confirm(`${kuyu?.kuyu_adi || 'Seçili kuyu'} için sulamayı durdurmak istediğinize emin misiniz?`)) {
          const res = await fetch('/api/control', {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify({ 
              action: 'STOP',
              kuyu_id: selectedWellId
            })
          });
          const data = await res.json();
          if (!res.ok) {
            if (res.status === 401) {
              alert(data.error || 'Bu işlem için oturum açmalısınız.');
              window.location.href = '/login.html';
              return;
            }
            alert(data.error || 'Sulama durdurulamadı.');
            return;
          }
        }
      }
      loadHistory();
    } catch (err) {
      alert('Komut iletilemedi. Lütfen internet bağlantınızı kontrol ediniz.');
    } finally {
      masterBtn.disabled = false;
    }
  });
}

// 10. SİMÜLASYON MODU TUŞU
if (simToggleBtn) {
  simToggleBtn.addEventListener('click', async () => {
    vibrate(20);
    try {
      const res = await fetch('/api/simulator/toggle', { 
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ kuyu_id: selectedWellId })
      });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 401) {
          alert(data.error || 'Bu işlem için oturum açmalısınız.');
          window.location.href = '/login.html';
          return;
        }
        alert(data.error || 'Simülasyon modu değiştirilemedi.');
        return;
      }
      updateSimulatorBadge(data.simulator_modu);
    } catch (e) {
      console.error('Simülasyon modu değiştirilemedi:', e);
    }
  });
}

function updateSimulatorBadge(isActive) {
  if (!simToggleBtn || !simText) return;
  if (isActive) {
    simToggleBtn.classList.add('active');
    simText.textContent = 'Simülasyon Modu: AÇIK';
  } else {
    simToggleBtn.classList.remove('active');
    simText.textContent = 'Simülasyon Modu: KAPALI';
  }
}

// 11. CANLI SERVER-SENT EVENTS (SSE) BAĞLANTISI
function initSSE() {
  const token = localStorage.getItem('agro_token');
  const sseUrl = token ? `/api/events?t=${encodeURIComponent(token)}` : '/api/events';
  const evtSource = new EventSource(sseUrl);

  evtSource.onmessage = (event) => {
    try {
      const state = JSON.parse(event.data);
      latestState = state;

      const kuyular = state.kuyular || [state];
      renderSidebarWells(kuyular);

      let simModu = state.simulator_modu;
      if (selectedWellId) {
        updateActiveWellUI();
        const activeKuyu = kuyular.find(k => k.id === selectedWellId);
        if (activeKuyu) {
          simModu = activeKuyu.simulator_modu;
        }
      }

      updateSimulatorBadge(simModu);
      if (globalStatusDot) globalStatusDot.className = 'dot dot-online';
      if (globalStatusText) globalStatusText.textContent = 'Bağlantı Canlı';

    } catch (e) {
      console.error('SSE Çözümleme Hatası:', e);
    }
  };

  evtSource.onerror = () => {
    if (globalStatusDot) globalStatusDot.className = 'dot dot-offline';
    if (globalStatusText) globalStatusText.textContent = 'Yeniden Bağlanılıyor...';
  };
}

// 12. SULAMA GEÇMİŞİ YÜKLE
async function loadHistory() {
  try {
    const res = await fetch('/api/history', { headers: getAuthHeaders() });
    if (!res.ok) {
      return;
    }
    const data = await res.json();

    if (totalIrrigationToday && data.bugun_toplam_saniye !== undefined) {
      const bugunDk = Math.round(data.bugun_toplam_saniye / 60);
      totalIrrigationToday.textContent = `Bugün Toplam: ${bugunDk} Dk`;
    }

    if (!historyList) return;

    if (!data.kayitlar || data.kayitlar.length === 0) {
      historyList.innerHTML = '<div class="text-center py-4 text-xs text-slate-500">Henüz sulama kaydı bulunmuyor.</div>';
      return;
    }

    const filtrelenmis = selectedWellId 
      ? data.kayitlar.filter(k => !k.kuyu_id || k.kuyu_id === selectedWellId)
      : data.kayitlar;

    if (filtrelenmis.length === 0) {
      historyList.innerHTML = '<div class="text-center py-4 text-xs text-slate-500">Seçili kuyuya ait sulama kaydı bulunmuyor.</div>';
      return;
    }

    historyList.innerHTML = filtrelenmis.map(k => {
      const baslangic = k.baslangic_zamani ? String(k.baslangic_zamani).split(' ') : ['', ''];
      const sureDk = Math.round((k.gerceklesen_sure_sn || 0) / 60);
      const durumMetin = k.durum === 'CALISIYOR' ? 'Devam Ediyor' : 
                         (k.durum && k.durum.includes('DURDURDU')) ? 'Durduruldu' : 'Tamamlandı';
      const saatMetni = escapeHtml(baslangic[1] || '');
      const tarihMetni = escapeHtml(baslangic[0] || '');
      const tetikleyenMetni = escapeHtml(k.tetikleyen || 'Sistem');
      const planDk = escapeHtml(k.istenen_sure_dk ?? 0);
      
      return `
        <div class="history-item">
          <div class="flex flex-col gap-0.5">
            <span class="font-bold text-white text-xs flex items-center gap-1">
              <svg class="w-3 h-3 text-slate-400 inline shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <circle cx="12" cy="12" r="10"></circle>
                <polyline points="12 6 12 12 16 14"></polyline>
              </svg>
              ${saatMetni}
            </span>
            <span class="text-[11px] text-slate-400">${tarihMetni} • ${tetikleyenMetni}</span>
          </div>
          <div class="text-right">
            <span class="font-bold text-emerald-400 text-xs">${sureDk > 0 ? sureDk + ' Dk' : planDk + ' Dk (Plan)'}</span>
            <div class="text-[10px] text-slate-400">${durumMetin}</div>
          </div>
        </div>
      `;
    }).join('');
  } catch (e) {
    console.error('Geçmiş alınamadı:', e);
  }
}

// 13. SAĞ EN ÜSTTE PROFİL KONTROLÜ (KULLANICI ADI, TELEFON & ROL)
async function checkAuth() {
  try {
    const urlParams = new URLSearchParams(window.location.search);
    const urlToken = urlParams.get('t') || urlParams.get('token');
    if (urlToken) {
      localStorage.setItem('agro_token', urlToken);
      document.cookie = `session_token=${urlToken}; path=/; max-age=2592000; SameSite=Lax`;
      window.history.replaceState({}, document.title, window.location.pathname);
    }

    const token = localStorage.getItem('agro_token');
    const headers = token ? { 'Authorization': `Bearer ${token}` } : {};
    const res = await fetch('/api/auth/me', { headers });
    const data = await res.json();
    
    if (data.total_users > 0 && !data.authenticated) {
      window.location.href = '/login.html';
      return false;
    }
    
    if (data.user) {
      if (userDisplayName) {
        userDisplayName.textContent = data.user.ad_soyad || 'Kullanıcı';
      }
      if (userPhone) {
        const rolEtiketi = data.user.rol === 'admin' ? 'Yönetici' : 'Kullanıcı';
        userPhone.textContent = `${data.user.telefon} • ${rolEtiketi}`;
      }
      if (userAvatar) {
        const parts = (data.user.ad_soyad || '').trim().split(/\s+/).filter(Boolean);
        const initials = parts.length > 0
          ? (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
          : 'K';
        userAvatar.textContent = initials || 'K';
      }
    }
    return true;
  } catch (e) {
    console.error('Kimlik kontrol hatası:', e);
    return true;
  }
}

// 14. GÜVENLİ ÇIKIŞ YAP
if (btnLogout) {
  btnLogout.addEventListener('click', async () => {
    if (confirm('Oturumunuzu kapatmak istediğinize emin misiniz?')) {
      const token = localStorage.getItem('agro_token');
      try {
        const headers = token ? { 'Authorization': `Bearer ${token}` } : {};
        await fetch('/api/auth/logout', {
          method: 'POST',
          headers
        });
      } catch (e) {}
      localStorage.removeItem('agro_token');
      document.cookie = 'session_token=; path=/; max-age=0; SameSite=Lax';
      window.location.href = '/login.html';
    }
  });
}

// 15. BAŞLAT
(async function bootstrapDashboard() {
  const ok = await checkAuth();
  if (!ok) return;
  initSSE();
  loadHistory();
  if (historyTimer) clearInterval(historyTimer);
  historyTimer = setInterval(loadHistory, 30000);
})();
