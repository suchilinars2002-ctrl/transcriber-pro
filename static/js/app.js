/* === Transcriber Pro v2 — Frontend === */

const API = '';
let currentView = 'transcripts';
let currentTranscriptId = null;
let currentTranscriptData = null;
let pollInterval = null;
let allSpeakers = [];
let allFolders = [];
let activeFolderId = null; // null = all
let searchQuery = '';
let searchTimeout = null;
let globalStats = { total_transcripts: 0, total_duration: 0 };
let lastItemsJSON = '';

// === Init ===
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.nav-btn').forEach(btn => {
        btn.addEventListener('click', () => switchView(btn.dataset.view));
    });
    document.getElementById('uploadBtn').addEventListener('click', () => openModal('uploadModal'));
    setupUpload();
    setupEnroll();
    renderSidebar();
    renderTranscripts();

    // Close export menu on outside click
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.export-wrap')) {
            document.querySelectorAll('.export-menu').forEach(m => m.classList.remove('open'));
        }
    });
});

// === Navigation ===
function switchView(view) {
    currentView = view;
    currentTranscriptId = null;
    currentTranscriptData = null;
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.view === view));
    const sidebar = document.getElementById('sidebar');
    if (view === 'transcripts') {
        sidebar.style.display = '';
        renderSidebar();
        renderTranscripts();
    } else if (view === 'speakers') {
        sidebar.style.display = 'none';
        renderSpeakers();
    }
}

// === Sidebar ===
async function renderSidebar() {
    const sidebar = document.getElementById('sidebar');
    try {
        const data = await api('/api/folders');
        allFolders = data.items || [];
    } catch (e) {
        allFolders = [];
    }

    const totalInFolders = allFolders.reduce((s, f) => s + f.count, 0);

    const foldersHTML = allFolders.map(f => `
        <button class="sidebar-item ${activeFolderId === f.id ? 'active' : ''}"
                onclick="selectFolder(${f.id})" data-folder-id="${f.id}">
            <span class="item-icon"><span class="folder-dot" style="background:${f.color}"></span></span>
            <span>${esc(f.name)}</span>
            <span class="item-count">${f.count}</span>
            <span class="folder-actions">
                <button onclick="event.stopPropagation();renameFolder(${f.id},'${esc(f.name).replace(/'/g, "\\'")}')" title="Переименовать">&#9998;</button>
                <button onclick="event.stopPropagation();deleteFolder(${f.id})" title="Удалить">&times;</button>
            </span>
        </button>`).join('');

    sidebar.innerHTML = `
        <div class="sidebar-search">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
            <input type="text" placeholder="Поиск..." value="${esc(searchQuery)}" oninput="onSearch(this.value)">
        </div>
        <div class="sidebar-stats">
            <div class="stat-card">
                <div class="stat-value">${globalStats.total_transcripts}</div>
                <div class="stat-label">записей</div>
            </div>
            <div class="stat-card">
                <div class="stat-value">${formatDurationShort(globalStats.total_duration)}</div>
                <div class="stat-label">длительность</div>
            </div>
        </div>
        <button class="sidebar-item ${activeFolderId === null ? 'active' : ''}" onclick="selectFolder(null)">
            <span class="item-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
            </span>
            <span>Все записи</span>
            <span class="item-count">${globalStats.total_transcripts}</span>
        </button>
        <div class="sidebar-section">Папки</div>
        ${foldersHTML}
        <button class="sidebar-add" id="addFolderBtn" onclick="showNewFolderInput()">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            <span id="addFolderLabel">Новая папка</span>
        </button>`;
}

function showNewFolderInput() {
    const btn = document.getElementById('addFolderBtn');
    const label = document.getElementById('addFolderLabel');
    if (btn.querySelector('input')) return;
    label.style.display = 'none';
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.placeholder = 'Название папки...';
    inp.onkeydown = async (e) => {
        if (e.key === 'Enter' && inp.value.trim()) {
            await createFolder(inp.value.trim());
        } else if (e.key === 'Escape') {
            renderSidebar();
        }
    };
    inp.onblur = () => setTimeout(() => renderSidebar(), 150);
    btn.appendChild(inp);
    inp.focus();
}

async function createFolder(name) {
    await api('/api/folders', 'POST', { name });
    toast(`Папка "${name}" создана`, 'success');
    await renderSidebar();
}

async function renameFolder(id, currentName) {
    const name = prompt('Новое название папки:', currentName);
    if (!name || name === currentName) return;
    await api(`/api/folders/${id}`, 'PUT', { name });
    toast('Папка переименована', 'success');
    await renderSidebar();
    renderTranscripts();
}

async function deleteFolder(id) {
    if (!confirm('Удалить папку? Записи из неё перейдут в общий список.')) return;
    await api(`/api/folders/${id}`, 'DELETE');
    if (activeFolderId === id) activeFolderId = null;
    toast('Папка удалена', 'success');
    await renderSidebar();
    renderTranscripts();
}

function selectFolder(folderId) {
    activeFolderId = folderId;
    renderSidebar();
    renderTranscripts();
}

function onSearch(val) {
    searchQuery = val;
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => renderTranscripts(), 300);
}

// === Transcripts List ===
async function renderTranscripts(isPolling = false) {
    const app = document.getElementById('app');
    if (!isPolling) {
        app.innerHTML = '<div class="loading"><div class="spinner"></div><p>Загрузка...</p></div>';
        lastItemsJSON = '';
    }

    try {
        let url = '/api/transcripts?limit=50';
        if (activeFolderId !== null) url += `&folder_id=${activeFolderId}`;
        if (searchQuery) url += `&search=${encodeURIComponent(searchQuery)}`;

        const data = await api(url);
        globalStats = data.stats || globalStats;
        updateSidebarStats();

        // Skip re-render if nothing changed (prevents flickering)
        const newJSON = JSON.stringify(data.items.map(i => ({ id: i.id, status: i.status, title: i.title })));
        if (isPolling && newJSON === lastItemsJSON) {
            // Schedule next poll if still processing
            schedulePoll(data.items);
            return;
        }
        lastItemsJSON = newJSON;

        if (data.items.length === 0) {
            const msg = searchQuery ? 'Ничего не найдено' : activeFolderId !== null ? 'Папка пуста' : 'Нет транскрипций';
            const sub = searchQuery ? 'Попробуйте другой запрос' : 'Загрузите аудиофайл для начала работы';
            app.innerHTML = `
                <div class="empty-state">
                    <svg class="empty-icon" width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>
                    <h3>${msg}</h3>
                    <p>${sub}</p>
                </div>`;
            return;
        }

        app.innerHTML = `<div class="cards-grid">${data.items.map(cardHTML).join('')}</div>`;
        app.querySelectorAll('.t-card').forEach(card => {
            card.addEventListener('click', (e) => {
                if (e.target.closest('.card-folder-menu')) return;
                renderTranscriptDetail(+card.dataset.id);
            });
        });

        schedulePoll(data.items);
    } catch (e) {
        if (!isPolling) {
            app.innerHTML = `<div class="empty-state"><h3>Ошибка загрузки</h3><p>${e.message}</p></div>`;
        }
    }
}

function schedulePoll(items) {
    clearInterval(pollInterval);
    const hasProcessing = items.some(t => t.status === 'processing');
    if (hasProcessing) {
        pollInterval = setInterval(() => {
            if (currentView === 'transcripts' && !currentTranscriptId) renderTranscripts(true);
            else clearInterval(pollInterval);
        }, 4000);
    }
}

function updateSidebarStats() {
    const statValues = document.querySelectorAll('.stat-value');
    if (statValues.length >= 2) {
        statValues[0].textContent = globalStats.total_transcripts;
        statValues[1].textContent = formatDurationShort(globalStats.total_duration);
    }
    // Update "all" count
    const allItem = document.querySelector('.sidebar-item[onclick="selectFolder(null)"] .item-count');
    if (allItem) allItem.textContent = globalStats.total_transcripts;
}

function cardHTML(t) {
    const badge = t.status === 'processing' ? '<span class="badge badge-processing">Обработка...</span>'
        : t.status === 'error' ? '<span class="badge badge-error">Ошибка</span>'
        : '<span class="badge badge-completed">Готово</span>';
    const dur = t.duration ? formatDuration(t.duration) : '';
    const date = t.created_at ? new Date(t.created_at).toLocaleDateString('ru-RU', {day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}) : '';

    // Folder badge
    let folderBadge = '';
    if (t.folder_id && activeFolderId === null) {
        const f = allFolders.find(f => f.id === t.folder_id);
        if (f) folderBadge = `<span style="display:inline-flex;align-items:center;gap:3px"><span class="folder-dot" style="background:${f.color};width:6px;height:6px"></span>${esc(f.name)}</span>`;
    }

    return `
        <div class="t-card" data-id="${t.id}">
            <div class="t-card-title">${esc(t.title || t.original_filename)}</div>
            <div class="t-card-meta">
                ${badge}
                ${dur ? `<span>${dur}</span>` : ''}
                <span>${t.speakers_count || 0} спикеров</span>
                ${t.confidence ? `<span>${Math.round(t.confidence * 100)}%</span>` : ''}
                ${folderBadge}
                <span>${date}</span>
            </div>
        </div>`;
}

// === Transcript Detail ===
async function renderTranscriptDetail(id) {
    currentTranscriptId = id;
    const app = document.getElementById('app');
    app.innerHTML = '<div class="loading"><div class="spinner"></div></div>';

    try {
        const t = await api(`/api/transcripts/${id}`);
        currentTranscriptData = t;
        await loadSpeakers();

        const mappingsHTML = (t.speaker_mappings || []).map(m => {
            const color = spkColor(m.dg_speaker);
            const label = m.speaker_label || `Спикер ${m.dg_speaker + 1}`;
            const confText = m.confidence > 0 ? `${Math.round(m.confidence * 100)}%` : '';
            const action = m.speaker_id ? 'Изменить' : 'Назначить';
            return `
                <div class="mapping-row" onclick="openAssignModal(${id}, ${m.dg_speaker})">
                    <div class="mapping-dot" style="background:${color}"></div>
                    <div class="mapping-label">${esc(label)}</div>
                    ${confText ? `<div class="mapping-conf">${confText}</div>` : ''}
                    <div class="mapping-action">${action}</div>
                </div>`;
        }).join('');

        // Build speaker label lookup
        const labelMap = {};
        (t.speaker_mappings || []).forEach(m => {
            labelMap[m.dg_speaker] = m.speaker_label || `Спикер ${m.dg_speaker + 1}`;
        });

        // Unique dg_speakers for reassignment
        const dgSpeakers = [...new Set((t.segments || []).map(s => s.dg_speaker))].sort();

        const segmentsHTML = (t.segments || []).map(s => {
            const color = spkColor(s.dg_speaker);
            const label = labelMap[s.dg_speaker] || `Спикер ${s.dg_speaker + 1}`;
            const time = `${formatTime(s.start_time)} — ${formatTime(s.end_time)}`;
            return `
                <div class="segment" style="border-left-color:${color}">
                    <div class="seg-left">
                        <div class="seg-speaker" style="color:${color};cursor:pointer" title="Переназначить спикера"
                             onclick="openSegReassign(event, ${id}, ${s.id}, ${s.dg_speaker})">${esc(label)} &#9662;</div>
                        <div class="seg-time">${time}</div>
                    </div>
                    <div class="seg-text">${esc(s.text)}</div>
                </div>`;
        }).join('');

        // Folder selector
        const currentFolder = allFolders.find(f => f.id === t.folder_id);
        const folderLabel = currentFolder ? currentFolder.name : 'Без папки';
        const folderOptions = [
            `<button onclick="moveTranscript(${id}, null)" class="${!t.folder_id ? 'active' : ''}">Без папки</button>`,
            ...allFolders.map(f => `<button onclick="moveTranscript(${id}, ${f.id})" class="${t.folder_id === f.id ? 'active' : ''}"><span class="folder-dot" style="background:${f.color}"></span> ${esc(f.name)}</button>`)
        ].join('');

        app.innerHTML = `
            <button class="detail-back" onclick="backToList()">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="15 18 9 12 15 6"/></svg>
                Назад к списку
            </button>
            <div class="detail-title-row">
                <input class="detail-title" value="${esc(t.title || t.original_filename)}"
                    onchange="updateTitle(${id}, this.value)">
            </div>
            <div class="detail-meta">
                <span>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
                    ${formatDuration(t.duration)}
                </span>
                <span>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg>
                    ${t.speakers_count} спикеров
                </span>
                ${t.confidence ? `<span>Точность: ${Math.round(t.confidence * 100)}%</span>` : ''}
                <span>${(t.language || '').toUpperCase()}</span>
            </div>
            <div class="detail-actions">
                <div class="export-wrap">
                    <button class="btn btn-sm" onclick="toggleFolderMenu(event)">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
                        ${esc(folderLabel)}
                    </button>
                    <div class="export-menu" id="folderMenu">
                        ${folderOptions}
                    </div>
                </div>
                <button class="btn btn-sm" onclick="copyTranscript(${id})">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
                    Копировать
                </button>
                <div class="export-wrap">
                    <button class="btn btn-sm" onclick="toggleExportMenu(event)">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                        Скачать
                    </button>
                    <div class="export-menu" id="exportMenu">
                        <button onclick="exportTranscript(${id}, 'docx')">
                            <span class="fmt-badge fmt-docx">DOCX</span> Word документ
                        </button>
                        <button onclick="exportTranscript(${id}, 'pdf')">
                            <span class="fmt-badge fmt-pdf">PDF</span> PDF документ
                        </button>
                        <button onclick="exportTranscript(${id}, 'txt')">
                            <span class="fmt-badge fmt-txt">TXT</span> Текстовый файл
                        </button>
                    </div>
                </div>
                <button class="btn btn-sm btn-danger" onclick="deleteTranscript(${id})">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                    Удалить
                </button>
            </div>
            ${mappingsHTML ? `<div class="speaker-panel"><h3>Спикеры</h3>${mappingsHTML}</div>` : ''}
            <div class="segments">${segmentsHTML}</div>`;

        // Poll if processing
        if (t.status === 'processing') {
            clearInterval(pollInterval);
            pollInterval = setInterval(() => {
                if (currentTranscriptId === id) renderTranscriptDetail(id);
                else clearInterval(pollInterval);
            }, 3000);
        }
    } catch (e) {
        app.innerHTML = `<div class="empty-state"><h3>Ошибка</h3><p>${e.message}</p></div>`;
    }
}

function backToList() {
    currentTranscriptId = null;
    currentTranscriptData = null;
    clearInterval(pollInterval);
    renderTranscripts();
}

async function updateTitle(id, title) {
    await api(`/api/transcripts/${id}`, 'PUT', { title });
}

async function copyTranscript(id) {
    const t = currentTranscriptData || await api(`/api/transcripts/${id}`);
    const labelMap = {};
    (t.speaker_mappings || []).forEach(m => {
        labelMap[m.dg_speaker] = m.speaker_label || `Спикер ${m.dg_speaker + 1}`;
    });
    const text = (t.segments || []).map(s => {
        const label = labelMap[s.dg_speaker] || `Спикер ${s.dg_speaker + 1}`;
        return `[${formatTime(s.start_time)}] ${label}: ${s.text}`;
    }).join('\n\n');
    await navigator.clipboard.writeText(text);
    toast('Текст скопирован', 'success');
}

async function deleteTranscript(id) {
    if (!confirm('Удалить транскрипцию?')) return;
    await api(`/api/transcripts/${id}`, 'DELETE');
    toast('Удалено', 'success');
    backToList();
}

// === Segment Reassignment ===
function openSegReassign(event, transcriptId, segmentId, currentDg) {
    event.stopPropagation();
    // Remove any existing popup
    document.querySelectorAll('.seg-reassign-popup').forEach(p => p.remove());

    const t = currentTranscriptData;
    if (!t) return;

    const labelMap = {};
    (t.speaker_mappings || []).forEach(m => {
        labelMap[m.dg_speaker] = m.speaker_label || `Спикер ${m.dg_speaker + 1}`;
    });
    const dgSpeakers = [...new Set((t.segments || []).map(s => s.dg_speaker))].sort();

    const options = dgSpeakers.filter(dg => dg !== currentDg).map(dg => {
        const color = spkColor(dg);
        const label = labelMap[dg] || `Спикер ${dg + 1}`;
        return `<button onclick="reassignSegment(${transcriptId}, ${segmentId}, ${dg})" style="color:${color}">
            <span class="mapping-dot" style="background:${color};width:8px;height:8px;border-radius:50%;display:inline-block"></span>
            ${esc(label)}
        </button>`;
    }).join('');

    const popup = document.createElement('div');
    popup.className = 'seg-reassign-popup export-menu open';
    popup.innerHTML = options;
    popup.style.cssText = 'position:absolute;z-index:50;';

    const target = event.currentTarget;
    target.style.position = 'relative';
    target.appendChild(popup);

    // Close on outside click
    const close = (e) => {
        if (!popup.contains(e.target)) {
            popup.remove();
            document.removeEventListener('click', close);
        }
    };
    setTimeout(() => document.addEventListener('click', close), 0);
}

async function reassignSegment(transcriptId, segmentId, targetDg) {
    document.querySelectorAll('.seg-reassign-popup').forEach(p => p.remove());
    await api(`/api/transcripts/${transcriptId}/reassign-segment`, 'POST', {
        segment_id: segmentId,
        target_dg_speaker: targetDg,
    });
    toast('Сегмент переназначен', 'success');
    renderTranscriptDetail(transcriptId);
}

async function moveTranscript(id, folderId) {
    document.getElementById('folderMenu').classList.remove('open');
    await api(`/api/transcripts/${id}/move`, 'POST', { folder_id: folderId });
    const f = allFolders.find(f => f.id === folderId);
    toast(folderId ? `Перемещено в "${f?.name}"` : 'Убрано из папки', 'success');
    renderSidebar();
    renderTranscriptDetail(id);
}

// === Export ===
function toggleExportMenu(e) {
    e.stopPropagation();
    closeAllMenus();
    document.getElementById('exportMenu').classList.toggle('open');
}

function toggleFolderMenu(e) {
    e.stopPropagation();
    closeAllMenus();
    document.getElementById('folderMenu').classList.toggle('open');
}

function closeAllMenus() {
    document.querySelectorAll('.export-menu').forEach(m => m.classList.remove('open'));
}

function exportTranscript(id, fmt) {
    closeAllMenus();
    const url = `${API}/api/transcripts/${id}/export/${fmt}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast(`Экспорт ${fmt.toUpperCase()}`, 'success');
}

// === Assign Speaker Modal ===
async function openAssignModal(transcriptId, dgSpeaker) {
    await loadSpeakers();
    const t = currentTranscriptData || await api(`/api/transcripts/${transcriptId}`);
    const mapping = (t.speaker_mappings || []).find(m => m.dg_speaker === dgSpeaker);

    // Pick 3 representative segments: beginning, middle, end
    // Prefer longer segments (more text = more recognizable)
    const spkSegments = (t.segments || []).filter(s => s.dg_speaker === dgSpeaker);
    let samplesHTML = '';
    if (spkSegments.length > 0) {
        // Sort by text length descending, then pick from different parts
        const sorted = [...spkSegments].sort((a, b) => b.text.length - a.text.length);
        let picks = [];
        if (spkSegments.length <= 3) {
            picks = spkSegments;
        } else {
            // Pick from beginning, middle, end — prefer longer segments
            const third = Math.floor(spkSegments.length / 3);
            const fromStart = [...spkSegments.slice(0, third)].sort((a, b) => b.text.length - a.text.length)[0];
            const fromMid = [...spkSegments.slice(third, third * 2)].sort((a, b) => b.text.length - a.text.length)[0];
            const fromEnd = [...spkSegments.slice(third * 2)].sort((a, b) => b.text.length - a.text.length)[0];
            picks = [fromStart, fromMid, fromEnd].filter(Boolean);
        }

        const items = picks.map(s => {
            const time = `${formatTime(s.start_time)} — ${formatTime(s.end_time)}`;
            const text = s.text.length > 150 ? s.text.substring(0, 150) + '...' : s.text;
            const clipUrl = `/api/transcripts/${transcriptId}/clip?start=${s.start_time}&end=${s.end_time}`;
            return `<div class="sample-item">
                <audio controls style="width:100%;height:32px" src="${clipUrl}"></audio>
                <div class="phrase"><em>[${time}]</em> ${esc(text)}</div>
            </div>`;
        }).join('');
        samplesHTML = `<div class="assign-sample-phrases">${items}</div>`;
    }

    const speakerOptions = allSpeakers.map(s => `
        <div class="assign-option ${mapping?.speaker_id === s.id ? 'active' : ''}"
             onclick="assignSpeaker(${transcriptId}, ${dgSpeaker}, ${s.id})">
            <div class="speaker-avatar" style="width:36px;height:36px;font-size:15px">${s.name.charAt(0).toUpperCase()}</div>
            <div>
                <div style="font-weight:600;font-size:14px">${esc(s.name)}</div>
                <div style="font-size:12px;color:var(--text-3)">${s.embeddings_count} образцов</div>
            </div>
        </div>`).join('');

    document.getElementById('assignModalBody').innerHTML = `
        <p style="margin-bottom:12px;color:var(--text-2);font-size:14px">Спикер ${dgSpeaker + 1} в этой записи</p>
        ${samplesHTML}
        <div class="assign-options">
            ${speakerOptions}
            <div class="assign-new" id="assignNewBlock">
                <div onclick="document.getElementById('newSpeakerInput').style.display='block';document.getElementById('newSpeakerInput').focus()">+ Новый спикер</div>
                <input type="text" id="newSpeakerInput" placeholder="Имя нового спикера" style="display:none"
                    onkeydown="if(event.key==='Enter')assignNewSpeaker(${transcriptId},${dgSpeaker},this.value)">
            </div>
            ${mapping?.speaker_id ? `
                <div class="assign-option" style="color:var(--danger);justify-content:center;font-size:13px"
                     onclick="assignSpeaker(${transcriptId}, ${dgSpeaker}, null)">
                    Снять назначение
                </div>` : ''}
        </div>`;

    openModal('assignModal');
}

async function assignSpeaker(transcriptId, dgSpeaker, speakerId) {
    await api(`/api/transcripts/${transcriptId}/assign-speaker`, 'POST', {
        dg_speaker: dgSpeaker,
        speaker_id: speakerId,
    });
    closeModal('assignModal');
    toast('Спикер назначен', 'success');
    renderTranscriptDetail(transcriptId);
}

async function assignNewSpeaker(transcriptId, dgSpeaker, name) {
    if (!name.trim()) return;
    await api(`/api/transcripts/${transcriptId}/assign-speaker`, 'POST', {
        dg_speaker: dgSpeaker,
        new_speaker_name: name.trim(),
    });
    closeModal('assignModal');
    toast(`Спикер "${name.trim()}" создан и назначен`, 'success');
    renderTranscriptDetail(transcriptId);
}

// === Speakers List ===
async function renderSpeakers() {
    const app = document.getElementById('app');
    app.innerHTML = '<div class="loading"><div class="spinner"></div></div>';

    try {
        await loadSpeakers();
        if (allSpeakers.length === 0) {
            app.innerHTML = `
                <div class="empty-state">
                    <svg class="empty-icon" width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
                    <h3>Нет сохранённых спикеров</h3>
                    <p>Спикеры появятся автоматически при назначении имён в транскрипциях,
                    или добавьте вручную через образец голоса</p>
                    <button class="btn btn-accent" style="margin-top:16px" onclick="openModal('enrollModal')">+ Добавить спикера</button>
                </div>`;
            return;
        }

        const cardsHTML = allSpeakers.map(s => `
            <div class="speaker-card">
                <div class="speaker-avatar">${s.name.charAt(0).toUpperCase()}</div>
                <div class="speaker-info">
                    <div class="speaker-name">${esc(s.name)}</div>
                    <div class="speaker-stats">${s.embeddings_count} образцов голоса · ${s.appearances} появлений</div>
                </div>
                <div class="speaker-actions">
                    <button class="btn btn-sm btn-ghost" onclick="renameSpeaker(${s.id},'${esc(s.name).replace(/'/g, "\\'")}')" >Изменить</button>
                    <button class="btn btn-sm btn-danger" onclick="deleteSpeaker(${s.id})">Удалить</button>
                </div>
            </div>`).join('');

        app.innerHTML = `
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:20px">
                <h2>Спикеры (${allSpeakers.length})</h2>
                <button class="btn btn-accent" onclick="openModal('enrollModal')">+ Добавить спикера</button>
            </div>
            <div class="cards-grid">${cardsHTML}</div>`;
    } catch (e) {
        app.innerHTML = `<div class="empty-state"><h3>Ошибка</h3><p>${e.message}</p></div>`;
    }
}

async function renameSpeaker(id, currentName) {
    const name = prompt('Новое имя спикера:', currentName);
    if (!name || name === currentName) return;
    await api(`/api/speakers/${id}`, 'PUT', { name });
    toast('Имя обновлено', 'success');
    renderSpeakers();
}

async function deleteSpeaker(id) {
    if (!confirm('Удалить спикера? Голосовые образцы будут потеряны.')) return;
    await api(`/api/speakers/${id}`, 'DELETE');
    toast('Спикер удалён', 'success');
    renderSpeakers();
}

async function loadSpeakers() {
    const data = await api('/api/speakers');
    allSpeakers = data.items || [];
}

// === Upload ===
let selectedFile = null;

function setupUpload() {
    const dropzone = document.getElementById('dropzone');
    const fileInput = document.getElementById('fileInput');
    const startBtn = document.getElementById('startUpload');

    dropzone.addEventListener('click', (e) => {
        if (e.target.tagName === 'LABEL') return;
        fileInput.click();
    });
    dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
    dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
    dropzone.addEventListener('drop', e => {
        e.preventDefault();
        dropzone.classList.remove('dragover');
        if (e.dataTransfer.files[0]) selectFile(e.dataTransfer.files[0]);
    });
    fileInput.addEventListener('change', () => { if (fileInput.files[0]) selectFile(fileInput.files[0]); });
    startBtn.addEventListener('click', startUpload);
}

function selectFile(file) {
    selectedFile = file;
    const el = document.getElementById('selectedFile');
    el.style.display = 'flex';
    el.innerHTML = `<span>${esc(file.name)} (${(file.size/1024/1024).toFixed(1)} MB)</span>
        <button class="btn btn-sm" onclick="clearFile()" style="border:none;padding:2px 6px">&#10005;</button>`;
    document.getElementById('dropzone').style.display = 'none';
    document.getElementById('startUpload').disabled = false;
}

function clearFile() {
    selectedFile = null;
    document.getElementById('selectedFile').style.display = 'none';
    document.getElementById('dropzone').style.display = 'block';
    document.getElementById('startUpload').disabled = true;
    document.getElementById('fileInput').value = '';
}

async function startUpload() {
    if (!selectedFile) return;
    const lang = document.getElementById('langSelect').value;
    const keywords = document.getElementById('keywordsInput').value.trim();
    const progress = document.getElementById('uploadProgress');
    const fill = document.getElementById('progressFill');
    const status = document.getElementById('uploadStatus');
    const startBtn = document.getElementById('startUpload');

    progress.style.display = 'block';
    startBtn.disabled = true;
    fill.style.width = '30%';
    status.textContent = 'Загрузка файла...';

    const fd = new FormData();
    fd.append('file', selectedFile);
    fd.append('language', lang);
    fd.append('keywords', keywords);
    if (activeFolderId !== null) fd.append('folder_id', activeFolderId);

    try {
        const resp = await fetch(`${API}/api/transcripts`, { method: 'POST', body: fd });
        if (!resp.ok) throw new Error('Upload failed');

        fill.style.width = '100%';
        status.textContent = 'Файл загружен! Транскрибация началась...';
        toast('Транскрибация запущена', 'success');

        setTimeout(() => {
            closeModal('uploadModal');
            resetUploadForm();
            renderSidebar();
            renderTranscripts();
        }, 1500);
    } catch (e) {
        status.textContent = `Ошибка: ${e.message}`;
        fill.style.width = '0%';
        startBtn.disabled = false;
        toast('Ошибка загрузки', 'error');
    }
}

function resetUploadForm() {
    clearFile();
    document.getElementById('uploadProgress').style.display = 'none';
    document.getElementById('progressFill').style.width = '0%';
    document.getElementById('startUpload').disabled = true;
    document.getElementById('keywordsInput').value = '';
}

// === Enroll Speaker ===
function setupEnroll() {
    document.getElementById('enrollSubmit').addEventListener('click', async () => {
        const name = document.getElementById('enrollName').value.trim();
        const file = document.getElementById('enrollFile').files[0];
        if (!name || !file) { toast('Укажите имя и файл', 'error'); return; }

        const fd = new FormData();
        fd.append('name', name);
        fd.append('file', file);

        try {
            document.getElementById('enrollSubmit').disabled = true;
            const resp = await fetch(`${API}/api/speakers/enroll`, { method: 'POST', body: fd });
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                throw new Error(err.detail || 'Enroll failed');
            }
            toast(`Спикер "${name}" добавлен`, 'success');
            closeModal('enrollModal');
            document.getElementById('enrollName').value = '';
            document.getElementById('enrollFile').value = '';
            if (currentView === 'speakers') renderSpeakers();
        } catch (e) {
            toast('Ошибка: ' + e.message, 'error');
        } finally {
            document.getElementById('enrollSubmit').disabled = false;
        }
    });
}

// === Helpers ===
async function api(url, method = 'GET', body = null) {
    const opts = { method, headers: {} };
    if (body) {
        opts.headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(body);
    }
    const resp = await fetch(`${API}${url}`, opts);
    if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
    }
    return resp.json();
}

function openModal(id) { document.getElementById(id).classList.add('active'); }
function closeModal(id) { document.getElementById(id).classList.remove('active'); }

function toast(msg, type = '') {
    const container = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 300); }, 3500);
}

function formatDuration(sec) {
    if (!sec) return '0:00';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
}

function formatDurationShort(sec) {
    if (!sec) return '0м';
    const h = sec / 3600;
    if (h >= 1) return h.toFixed(1) + 'ч';
    const m = Math.round(sec / 60);
    return m + 'м';
}

function formatTime(sec) {
    if (!sec && sec !== 0) return '0:00';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
}

function spkColor(n) {
    const colors = ['#6366f1','#06b6d4','#10b981','#f59e0b','#ef4444','#8b5cf6','#ec4899','#14b8a6'];
    return colors[n % colors.length];
}

function esc(str) {
    if (!str) return '';
    const d = document.createElement('div');
    d.textContent = str;
    return d.innerHTML;
}
