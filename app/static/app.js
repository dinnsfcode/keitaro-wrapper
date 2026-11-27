'use strict';
const $ = (selector, root = document) => root.querySelector(selector);
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone = value => structuredClone(value);
const state = {config:null, catalogs:null, campaigns:[], campaign:null, streams:[], drafts:new Map(), busy:false, more:false};
const signature = offers => JSON.stringify(offers.filter(o => !o.removed).map(o => ({offer_id:o.offer_id,share:o.share,state:o.state,pinned:o.pinned})));
const dirty = draft => signature(draft.offers) !== signature(draft.baseline);
const anyDirty = () => [...state.drafts.values()].some(dirty);
const offerName = id => state.catalogs.offers.find(o => Number(o.id) === Number(id))?.name || `Оффер #${id}`;

async function api(path, options = {}) {
  const response = await fetch('/api' + path, {headers:{'Content-Type':'application/json'}, ...options});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail) ? result.detail.map(e => `${e.loc?.slice(1).join('.') || 'Поле'}: ${e.msg}`).join('; ') : result.detail;
    throw new Error(detail || `Не удалось выполнить запрос (${response.status}). Проверьте запуск сервера и миграции.`);
  }
  return result;
}
function notice(message, error = false) {
  const el = $('#notice'); el.textContent = message; el.classList.toggle('error', error); el.hidden = false;
}
async function task(fn) {
  if (state.busy) return;
  state.busy = true; $('#notice').hidden = true; document.body.classList.add('busy'); document.body.setAttribute('aria-busy','true');
  const controls = [...document.querySelectorAll('button,input,select')].map(el => [el,el.disabled]);
  controls.forEach(([el]) => el.disabled = true);
  try { await fn(); } catch (error) { notice(error.message, true); }
  finally { state.busy = false; document.body.classList.remove('busy'); document.body.removeAttribute('aria-busy'); controls.forEach(([el,disabled]) => { if (el.isConnected) el.disabled = disabled; }); }
}
function options(items, selected) {
  return items.map(item => `<option value="${Number(item.id)}" ${Number(item.id) === Number(selected) ? 'selected' : ''}>${escapeHTML(item.name || item.domain || item.url || `#${item.id}`)} · #${Number(item.id)}</option>`).join('');
}
function showCreate() { if (!state.catalogs) { notice('Справочники не загружены. Проверьте подключение и обновите страницу.', true); return; } $('#create-panel').hidden = false; $('#campaign-name').focus(); }
function fillForm() {
  $('#campaign-name').value = state.config.prefix;
  $('#prefix-hint').textContent = `Обязательный префикс: ${state.config.prefix}`;
  $('#create-offer').innerHTML = options(state.catalogs.offers);
  $('#domain').innerHTML = options(state.catalogs.domains,1813);
  $('#group').innerHTML = options(state.catalogs.groups,10332);
  $('#source').innerHTML = options(state.catalogs.traffic_sources,836);
}
async function loadCampaigns(append = false) {
  const data = await api(`/campaigns?offset=${append ? state.campaigns.length : 0}&limit=50`);
  state.campaigns = append ? state.campaigns.concat(data) : data;
  state.more = data.length === 50; renderList();
}
function renderList() {
  const query = $('#campaign-search').value.toLowerCase().trim();
  const items = state.campaigns.filter(c => `${c.name} ${c.id}`.toLowerCase().includes(query));
  $('#campaign-list').innerHTML = items.length ? items.map(c => `<button class="campaign-item ${state.campaign?.id === c.id ? 'selected' : ''}" data-campaign="${Number(c.id)}"><strong>${escapeHTML(c.name)}</strong><span class="campaign-meta">#${Number(c.id)} · ${c.state === 'disabled' ? 'Выключена' : 'Кампания'}</span></button>`).join('') : `<p class="empty-small">${query ? 'Ничего не найдено.' : 'Кампаний пока нет.'}</p>`;
  $('#load-more').hidden = !state.more;
}
function fromRemote(stream, previous) {
  const old = previous?.offers || [];
  const offers = (stream.offers || []).map(o => ({offer_id:Number(o.offer_id),share:Number(o.share),state:o.state || 'active',removed:false,pinned:old.find(x => x.offer_id === Number(o.offer_id))?.pinned || false}));
  const ids = new Set(offers.map(o => o.offer_id));
  const forgotten = previous?.forgotten || new Set();
  // Session-only tombstones, including removals observed during a refresh.
  const removed = old.filter(o => !ids.has(o.offer_id) && !forgotten.has(o.offer_id)).map(o => ({...o,removed:true,pinned:false,share:0}));
  const all = offers.concat(removed);
  return {stream,offers:all,baseline:clone(all),revision:stream.revision,forgotten};
}
async function selectCampaign(id, refresh = false) {
  if (anyDirty() && !confirm(refresh ? 'Загрузить данные из Keitaro и отменить несохранённые изменения?' : 'Перейти к другой кампании и отменить несохранённые изменения?')) return;
  const campaign = await api(`/campaigns/${id}`);
  const streams = await api(`/campaigns/${id}/streams`);
  const previous = refresh ? state.drafts : new Map();
  const next = new Map();
  let corrected = false;
  for (const stream of streams) {
    if (stream.schema !== 'landings') continue;
    const draft = fromRemote(stream, previous.get(stream.id));
    const active = draft.offers.filter(o => !o.removed && o.state === 'active');
    if (active.length && active.reduce((sum,o) => sum+o.share,0) !== 100) {
      try { draft.offers = (await api('/draft/calculate',{method:'POST',body:JSON.stringify({offers:draft.offers})})).offers; corrected = true; }
      catch (error) { notice(error.message,true); }
    }
    next.set(stream.id,draft);
  }
  state.campaign = campaign; state.streams = streams; state.drafts = next;
  renderList(); renderEditor();
  if (corrected) notice('Полученные доли пересчитаны до 100%. Проверьте результат и сохраните изменения.');
}
function renderEditor() {
  if (!state.campaign) return;
  const c = state.campaign;
  const url = state.config.admin_url ? state.config.admin_url.replace(/\/$/,'') + '/#!/campaign.editor/' + Number(c.id) : null;
  $('#editor-panel').innerHTML = `<div class="editor-top"><h2>${escapeHTML(c.name)}</h2><small>#${Number(c.id)} · Потоков: ${state.streams.length}</small><div class="editor-tools"><button id="refresh-campaign" class="secondary">Обновить</button>${url ? `<a href="${escapeHTML(url)}" target="_blank" rel="noopener noreferrer">Открыть в Keitaro</a>` : ''}</div></div>${state.streams.map(stream => stream.schema === 'landings' ? renderDraft(state.drafts.get(stream.id)) : renderFlow(stream)).join('')}<p class="session-note">Удалённые строки и закрепления действуют только в текущем сеансе.</p>`;
}
function renderFlow(stream) {
  const country = (stream.filters || []).find(f => f.name === 'country');
  const payload = Array.isArray(country?.payload) ? country.payload.join(', ') : country?.payload;
  return `<div class="flow-card"><span class="flow-label">Поток ${Number(stream.position || 1)} · ${escapeHTML(stream.type)}</span><strong>${escapeHTML(stream.name)}</strong><span class="muted">${payload ? `Страна: ${escapeHTML(payload)} · ` : ''}${escapeHTML(stream.action_payload || 'Поток без офферов')}</span></div>`;
}
function renderDraft(draft) {
  const active = draft.offers.filter(o => !o.removed && o.state === 'active');
  const total = active.reduce((sum,o) => sum+o.share,0);
  const available = state.catalogs.offers.filter(o => !draft.offers.some(x => x.offer_id === Number(o.id)));
  return `<section class="offer-section ${dirty(draft) ? 'dirty' : ''}" data-stream="${Number(draft.stream.id)}"><div class="stream-heading"><div><h3>${escapeHTML(draft.stream.name)}</h3><small>Поток #${Number(draft.stream.id)} · Активных офферов: ${active.length}</small></div><span class="total">${total}% / 100%</span></div><table class="offer-table"><thead><tr><th>Оффер</th><th>Доля трафика</th><th>Действия</th></tr></thead><tbody>${draft.offers.map(o => renderOffer(o)).join('')}</tbody></table>${draft.offers.length ? '' : '<p class="empty-small">В потоке нет офферов. Добавьте оффер.</p>'}<div class="add-offer"><label>Поиск оффера<input type="search" class="offer-search" placeholder="Название или ID"></label><label>Оффер<select class="offer-select">${available.length ? options(available) : '<option value="">Все офферы уже в списке</option>'}</select></label><button data-action="add" ${available.length ? '' : 'disabled'}>Добавить</button></div>${dirty(draft) ? `<div class="save-bar"><p>Изменения не сохранены.</p><div class="save-actions"><button class="primary" data-action="save">Сохранить</button><button data-action="cancel">Отменить</button></div></div>` : ''}</section>`;
}
function renderOffer(o) {
  return `<tr data-offer="${o.offer_id}" class="${o.removed ? 'removed' : ''}"><td><span class="offer-name">${escapeHTML(offerName(o.offer_id))}</span><span class="offer-id">#${o.offer_id}${o.removed ? ' · убран из потока' : o.state !== 'active' ? ' · выключен в Keitaro' : ''}</span></td><td><div class="share-control"><input class="share-input" aria-label="Доля оффера ${o.offer_id}" type="number" min="1" max="100" step="1" value="${o.share}" ${o.pinned && !o.removed ? '' : 'readonly'}><span>%</span>${!o.removed && o.state === 'active' ? `<button class="pin ${o.pinned ? 'pinned' : ''}" data-action="pin" aria-pressed="${o.pinned}" title="Закреплённая доля не меняется при пересчёте">${o.pinned ? 'Закреплено' : 'Закрепить'}</button>` : ''}</div></td><td><div class="row-actions">${o.removed ? '<button data-action="restore">Вернуть</button><button class="forget-button" data-action="forget" title="Удалить строку из текущего сеанса. Оффер останется в каталоге.">Удалить строку</button>' : '<button class="remove-button" data-action="remove">Убрать</button>'}</div></td></tr>`;
}
async function recalculate(draft, candidate) {
  const result = await api('/draft/calculate',{method:'POST',body:JSON.stringify({offers:candidate})});
  draft.offers = result.offers; renderEditor();
}
async function editorAction(button) {
  if (button.id === 'refresh-campaign') return selectCampaign(state.campaign.id,true);
  const section = button.closest('[data-stream]');
  if (!section) return;
  const draft = state.drafts.get(Number(section.dataset.stream));
  const id = Number(button.closest('[data-offer]')?.dataset.offer);
  const candidate = clone(draft.offers);
  const offer = candidate.find(o => o.offer_id === id);
  switch (button.dataset.action) {
    case 'add': {
      const selected = Number($('.offer-select',section).value);
      if (!selected) return;
      candidate.push({offer_id:selected,share:0,pinned:false,removed:false,state:'active'});
      await recalculate(draft,candidate); break;
    }
    case 'remove': offer.removed = true; offer.share = 0; offer.pinned = false; await recalculate(draft,candidate); break;
    case 'restore': offer.removed = false; offer.pinned = false; offer.state = 'active'; await recalculate(draft,candidate); break;
    case 'pin': offer.pinned = !offer.pinned; await recalculate(draft,candidate); break;
    case 'forget': draft.forgotten.add(id); draft.offers = candidate.filter(o => o.offer_id !== id); renderEditor(); break;
    case 'cancel': draft.offers = clone(draft.baseline).filter(o => !o.removed || !draft.forgotten.has(o.offer_id)); renderEditor(); break;
    case 'save': {
      const saved = await api(`/campaigns/${state.campaign.id}/streams/${draft.stream.id}/offers`, {method:'PUT',body:JSON.stringify({offers:draft.offers,revision:draft.revision})});
      const next = fromRemote(saved,draft); state.drafts.set(saved.id,next);
      state.streams = state.streams.map(s => s.id === saved.id ? saved : s);
      renderEditor(); notice('Сохранено.'); break;
    }
  }
}
async function loadOperations() {
  const operations = await api('/operations');
  $('#operations-list').innerHTML = operations.length ? operations.map(o => `<div class="operation ${o.status === 'error' ? 'error' : ''}"><strong>${o.status === 'success' ? '' : 'Ошибка: '}${o.action === 'create_campaign' ? 'Создание кампании' : 'Изменение офферов'}${o.campaign_id ? ` #${o.campaign_id}` : ''}</strong><p>${escapeHTML(o.detail)}</p><small>${escapeHTML(new Date(o.created_at.endsWith('Z') || /[+-]\d\d:\d\d$/.test(o.created_at) ? o.created_at : o.created_at+'Z').toLocaleString('ru-RU'))}</small></div>`).join('') : '<p class="empty-small">Пока нет операций.</p>';
}
$('#new-campaign').onclick = showCreate;

$('#close-create').onclick = () => $('#create-panel').hidden = true;
$('#campaign-search').oninput = renderList;
$('#reload-list').onclick = () => task(() => loadCampaigns());
$('#load-more').onclick = () => task(() => loadCampaigns(true));
$('#campaign-list').onclick = event => { const button = event.target.closest('[data-campaign]'); if (button) task(() => selectCampaign(Number(button.dataset.campaign))); };
$('#editor-panel').onclick = event => { const button = event.target.closest('button'); if (button) task(() => editorAction(button)); };
$('#editor-panel').oninput = event => {
  if (!event.target.matches('.offer-search')) return;
  const section = event.target.closest('[data-stream]'); const draft = state.drafts.get(Number(section.dataset.stream));
  const query = event.target.value.toLowerCase().trim();
  const available = state.catalogs.offers.filter(o => !draft.offers.some(x => x.offer_id === Number(o.id)) && `${o.name} ${o.id}`.toLowerCase().includes(query));
  $('.offer-select',section).innerHTML = available.length ? options(available) : '<option value="">Ничего не найдено</option>';
  $('[data-action="add"]',section).disabled = !available.length;
};
$('#editor-panel').onchange = event => {
  if (!event.target.matches('.share-input')) return;
  const section = event.target.closest('[data-stream]'); const draft = state.drafts.get(Number(section.dataset.stream));
  const id = Number(event.target.closest('[data-offer]').dataset.offer); const candidate = clone(draft.offers);
  const value = Number(event.target.value);
  if (!Number.isInteger(value) || value < 1 || value > 100) { notice('Доля должна быть целым числом от 1 до 100.',true); renderEditor(); return; }
  candidate.find(o => o.offer_id === id).share = value;
  task(async () => { try { await recalculate(draft,candidate); } catch (error) { renderEditor(); throw error; } });
};
$('#create-form').onsubmit = event => {
  event.preventDefault();
  if (anyDirty() && !confirm('Создать новую кампанию и отменить несохранённые правки текущей?')) return;
  const data = Object.fromEntries(new FormData(event.target));
  for (const key of ['offer_id','domain_id','group_id','traffic_source_id']) data[key] = Number(data[key]);
  data.name = data.name.trim(); data.country = data.country.trim().toUpperCase();
  task(async () => {
    const campaign = await api('/campaigns',{method:'POST',body:JSON.stringify(data)});
    state.drafts.clear(); $('#create-panel').hidden = true;
    await loadCampaigns(); await selectCampaign(campaign.id);
    notice(`Кампания «${campaign.name}» создана.`);
  });
};
for (const nav of document.querySelectorAll('[data-page]')) nav.onclick = () => {
  document.querySelectorAll('[data-page]').forEach(el => el.classList.toggle('active',el === nav));
  $('#campaigns-page').hidden = nav.dataset.page !== 'campaigns'; $('#operations-page').hidden = nav.dataset.page !== 'operations';

  if (nav.dataset.page === 'operations') task(loadOperations);
};
$('#reload-operations').onclick = () => task(loadOperations);
window.addEventListener('beforeunload',event => { if (anyDirty()) { event.preventDefault(); event.returnValue = ''; } });
task(async () => {
  state.config = await api('/config');
  if (!state.config.enabled) {
    $('#campaign-list').innerHTML = '<p class="empty-small">Подключение не настроено.</p>';
    throw new Error('Укажите KEITARO_API_KEY в .env и перезапустите сервер.');
  }
  try {
    state.catalogs = await api('/catalogs'); fillForm(); await loadCampaigns();
  } catch (error) {
    $('#campaign-list').innerHTML = '<p class="empty-small">Не удалось загрузить данные.</p>';
    throw error;
  }
});
