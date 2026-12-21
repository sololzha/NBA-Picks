const day = document.querySelector('#day');
const sort = document.querySelector('#sort');
const margin = document.querySelector('#margin');
const games = document.querySelector('#games');
const combo = document.querySelector('#combo');
const status = document.querySelector('#status');
const percent = new Intl.NumberFormat('fr-FR', {style: 'percent', maximumFractionDigits: 1});
const date = new Intl.DateTimeFormat('fr-FR', {weekday: 'short', day: 'numeric', month: 'long', timeZone: 'UTC'});
const hour = new Intl.DateTimeFormat('fr-FR', {weekday: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Paris'});
let payload;
let lastToday;
let statusFilter = 'all';
const STATUS_LABELS = { all: 'Tous', upcoming: 'À venir', live: 'En cours', done: 'Terminés' };

function cardStatus(row) {
  return row.dataset.status || 'upcoming';
}

function applyStatusFilter() {
  const cards = Array.from(document.querySelectorAll('#games .match-row'));
  const counts = { all: cards.length, upcoming: 0, live: 0, done: 0 };
  cards.forEach((card) => {
    const st = cardStatus(card);
    if (counts[st] !== undefined) counts[st] += 1;
    card.hidden = statusFilter !== 'all' && st !== statusFilter;
  });

  document.querySelectorAll('.status-chip[data-filter]').forEach((btn) => {
    const key = btn.dataset.filter || 'all';
    btn.setAttribute('aria-pressed', String(key === statusFilter));
    const label = STATUS_LABELS[key] || btn.textContent.replace(/\s*\(\d+\)$/, '');
    btn.textContent = `${label} (${counts[key] ?? 0})`;
  });

  let empty = document.querySelector('#games .games-empty[data-filter-empty]');
  const visible = cards.filter((c) => !c.hidden).length;
  if (cards.length > 0 && visible === 0) {
    if (!empty) {
      empty = node('p', 'Aucun match dans cette catégorie pour cette journée.', 'games-empty');
      empty.dataset.filterEmpty = 'true';
      games.append(empty);
    }
  } else if (empty) {
    empty.remove();
  }
}

function initStatusFilters() {
  document.querySelectorAll('.status-chip[data-filter]').forEach((btn) => {
    if (btn.dataset.bound === 'true') return;
    btn.dataset.bound = 'true';
    btn.addEventListener('click', () => {
      statusFilter = btn.dataset.filter || 'all';
      applyStatusFilter();
    });
  });
  const gamesEl = document.querySelector('#games');
  if (gamesEl && gamesEl.dataset.filterObserved !== 'true') {
    gamesEl.dataset.filterObserved = 'true';
    new MutationObserver(() => {
      clearTimeout(gamesEl._filterTimer);
      gamesEl._filterTimer = setTimeout(applyStatusFilter, 0);
    }).observe(gamesEl, { childList: true });
  }
}
if (['0', '5', '10'].includes(localStorage.getItem('nba-total-margin'))) {
  margin.value = localStorage.getItem('nba-total-margin');
}
const nbaDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' });

const TEAM_ABBR = {
  'Atlanta Hawks':'atl','Boston Celtics':'bos','Brooklyn Nets':'bkn','Charlotte Hornets':'cha','Chicago Bulls':'chi','Cleveland Cavaliers':'cle',
  'Dallas Mavericks':'dal','Denver Nuggets':'den','Detroit Pistons':'det','Golden State Warriors':'gs','Houston Rockets':'hou','Indiana Pacers':'ind',
  'LA Clippers':'lac','Los Angeles Clippers':'lac','Los Angeles Lakers':'lal','Memphis Grizzlies':'mem','Miami Heat':'mia','Milwaukee Bucks':'mil',
  'Minnesota Timberwolves':'min','New Orleans Pelicans':'no','New York Knicks':'ny','Oklahoma City Thunder':'okc','Orlando Magic':'orl','Philadelphia 76ers':'phi',
  'Phoenix Suns':'phx','Portland Trail Blazers':'por','Sacramento Kings':'sac','San Antonio Spurs':'sa','Toronto Raptors':'tor','Utah Jazz':'uta','Washington Wizards':'wsh'
};
const TEAM_CODE = Object.fromEntries(Object.entries(TEAM_ABBR).map(([name, abbr]) => [name, abbr.toUpperCase() === 'NO' ? 'NOP' : abbr.toUpperCase()]));

function logoUrl(name) {
  const abbr = TEAM_ABBR[name];
  return abbr ? `https://a.espncdn.com/i/teamlogos/nba/500/${abbr}.png` : null;
}
function codeFor(name) { return TEAM_CODE[name] || (name || '?').split(' ').map(w => w[0]).join('').slice(0,3).toUpperCase(); }
function teamFallback(name, className) {
  const code = codeFor(name);
  const el = document.createElement('span');
  el.className = `team-fallback ${className || ''}`.trim();
  el.textContent = code;
  el.setAttribute('role', 'img');
  el.setAttribute('aria-label', name || code);
  el.title = name || code;
  return el;
}

function teamLogo(name, className) {
  const url = logoUrl(name);
  const code = codeFor(name);
  if (!url) return teamFallback(name, className);
  const img = document.createElement('img');
  img.className = className || '';
  img.alt = name || '';
  img.loading = 'lazy';
  img.src = url;
  img.onerror = () => {
    const badge = teamFallback(name, className);
    img.replaceWith(badge);
  };
  return img;
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null && text !== '') element.textContent = text;
  if (className) element.className = className;
  return element;
}

function pickResult(game, selection, score, market) {
  if (!score || !Number.isFinite(score.home) || !Number.isFinite(score.away)) return null;
  if (!selection) return null;
  if (market === 'winner') {
    const winner = score.home > score.away ? game.home_team : (score.away > score.home ? game.away_team : null);
    if (!winner) return 'push';
    return winner === selection ? 'won' : 'lost';
  }
  const line = Number(selection.line);
  if (!Number.isFinite(line)) return null;
  const difference = score.home + score.away - line;
  if (difference === 0) return 'push';
  const over = String(selection.selection || '').trim().toLowerCase().startsWith('over');
  return (difference > 0) === over ? 'won' : 'lost';
}

const simModal = document.getElementById('sim-modal');
const simTitle = document.getElementById('sim-title');
const simBody = document.getElementById('sim-body');
let simRequestId = 0;

function openSimModal() {
  if (!simModal) return;
  simModal.hidden = false;
  simModal.setAttribute('aria-hidden', 'false');
  document.body.classList.add('modal-open');
}
function closeSimModal() {
  if (!simModal) return;
  simModal.hidden = true;
  simModal.setAttribute('aria-hidden', 'true');
  document.body.classList.remove('modal-open');
  simRequestId += 1; // ignore late responses
}
simModal?.addEventListener('click', (e) => {
  if (e.target.closest('[data-close-modal]')) closeSimModal();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && simModal && !simModal.hidden) closeSimModal();
});

function simPill(text, strongText, cls) {
  const p = node('span', text + ' ', 'sim-pill' + (cls ? ' ' + cls : ''));
  p.append(node('strong', strongText));
  return p;
}

function renderSimulationModal(game, data) {
  simTitle.replaceChildren(
    teamLogo(game.away_team), node('span', game.away_team), node('span', 'vs', 'sim-vs'), teamLogo(game.home_team), node('span', game.home_team)
  );
  simBody.replaceChildren();

  const hero = node('div', '', 'sim-hero');
  const scoreLine = node('div', '', 'sim-score-line');
  const away = node('div', '', 'sim-team-score'); away.append(node('span', codeFor(game.away_team), 'sim-team-abbr'), node('strong', String(data.projected_score.away)));
  const home = node('div', '', 'sim-team-score'); home.append(node('span', codeFor(game.home_team), 'sim-team-abbr'), node('strong', String(data.projected_score.home)));
  scoreLine.append(away, node('span', '–', 'sim-score-sep'), home);
  const badges = node('div', '', 'sim-badges');
  badges.append(simPill('Total projeté :', `${data.projected_score.total} pts`, 'is-dark'));
  const margin = data.projected_score.margin_home;
  badges.append(simPill('Marge estimée (dom.) :', `${margin > 0 ? '+' : ''}${margin} pts`));
  if (Number.isFinite(data.total.reference_line) && Number.isFinite(data.total.over_probability_sim)) {
    badges.append(simPill(`Over ${data.total.reference_line} (sim.) :`, percent.format(data.total.over_probability_sim), 'is-volt'));
  }
  hero.append(scoreLine, badges);
  simBody.append(hero);

  const winSection = node('div', '', 'sim-section');
  winSection.append(node('div', 'Probabilité de victoire simulée', 'sim-section-title'));
  const winGrid = node('div', '', 'sim-win-grid');
  const homeFav = data.win_probability.home >= data.win_probability.away;
  const awayBox = node('div', '', 'sim-stat-box' + (!homeFav ? ' is-fav' : ''));
  awayBox.append(node('span', game.away_team), node('strong', percent.format(data.win_probability.away)));
  const homeBox = node('div', '', 'sim-stat-box' + (homeFav ? ' is-fav' : ''));
  homeBox.append(node('span', game.home_team), node('strong', percent.format(data.win_probability.home)));
  winGrid.append(awayBox, homeBox);
  winSection.append(winGrid);
  simBody.append(winSection);

  const rangeSection = node('div', '', 'sim-section');
  rangeSection.append(node('div', 'Fourchettes de points (p10 – p90) & Total (p10 / p50 / p90)', 'sim-section-title'));
  const ranges = node('div', '', 'sim-ranges-grid');
  const r1 = node('div', '', 'sim-range-card'); r1.append(node('span', game.away_team), node('strong', `${data.score_ranges.away.p10} – ${data.score_ranges.away.p90}`), node('small', 'pts probables'));
  const r2 = node('div', '', 'sim-range-card'); r2.append(node('span', game.home_team), node('strong', `${data.score_ranges.home.p10} – ${data.score_ranges.home.p90}`), node('small', 'pts probables'));
  const r3 = node('div', '', 'sim-range-card is-highlight'); r3.append(node('span', 'Total simulé'), node('strong', `${data.total.p10} / ${data.total.p50} / ${data.total.p90}`), node('small', 'p10 / médiane p50 / p90'));
  ranges.append(r1, r2, r3);
  rangeSection.append(ranges);
  simBody.append(rangeSection);

  const zones = (data.most_likely_score_bands || []).slice(0, 3);
  if (zones.length) {
    const zSection = node('div', '', 'sim-section');
    zSection.append(node('div', 'Zones de score les plus fréquentes', 'sim-section-title'));
    const zWrap = node('div', '', 'sim-zones');
    for (const z of zones) {
      const chip = node('div', '', 'sim-zone-chip');
      chip.append(node('span', z.band), node('strong', percent.format(z.probability)));
      zWrap.append(chip);
    }
    zSection.append(zWrap);
    simBody.append(zSection);
  }

  simBody.append(node('p', data.players_note || 'Simulation effectuée au niveau équipe (score total et probabilités).', 'sim-footnote'));
}

async function showSimulation(game, button) {
  const requestId = ++simRequestId;
  const originalLabel = button?.textContent || 'Simuler le match';
  if (button) { button.disabled = true; button.textContent = 'Simulation…'; }
  simTitle.replaceChildren(node('span', `${game.away_team} vs ${game.home_team}`));
  simBody.replaceChildren(node('div', 'Chargement de la simulation…', 'sim-loading'));
  openSimModal();
  try {
    const data = await getJson(`/api/simulate/${encodeURIComponent(game.game_id)}`);
    if (requestId !== simRequestId) return;
    renderSimulationModal(game, data);
  } catch (e) {
    if (requestId !== simRequestId) return;
    simBody.replaceChildren(node('div', 'Simulation indisponible pour ce match.', 'sim-loading'));
  } finally {
    if (button) { button.disabled = false; button.textContent = originalLabel; }
  }
}

function probClass(p) {
  if (!Number.isFinite(p)) return '';
  const pct = p * 100;
  if (pct >= 80) return ' is-high';
  if (pct < 58) return ' is-low';
  return '';
}

function infoRow(key, value) {
  const row = node('div', '', 'info-row');
  row.append(node('span', key, 'info-key'));
  const val = node('span', '', 'info-val');
  if (value instanceof Node) val.append(value);
  else if (Array.isArray(value)) val.append(...value);
  else val.textContent = value ?? '';
  row.append(val);
  return row;
}

function warnNode(text) {
  const frag = document.createDocumentFragment();
  frag.append(node('span', text, 'warn-pill'));
  return frag;
}

function marketValue(quote) {
  if (!quote) return null;
  const frag = document.createDocumentFragment();
  frag.append(document.createTextNode(`${quote.selection} · `));
  frag.append(node('span', `@${quote.price}`, 'odds-chip'));
  frag.append(document.createTextNode(` (${percent.format(quote.probability)})`));
  return frag;
}

function rosterWarning(game) {
  const reasons = [game.no_bet_reason, game.risk_note, game.total?.market_signal?.risk_note, game.total?.market_signal?.warning];
  return reasons.some(r => typeof r === 'string' && /effectif incertain|bless|injur/i.test(r));
}

function shortTeam(name) {
  if (!name) return '—';
  const parts = String(name).trim().split(/\s+/);
  return parts[parts.length - 1];
}

function makePickBox(market, label, probability, reason, result) {
  const valid = Number.isFinite(probability);
  const classes = ['pick-box'];
  if (valid) classes.push(...probClass(probability).trim().split(/\s+/).filter(Boolean));
  else classes.push('is-unavailable');
  if (result) classes.push('is-' + result);

  const box = node('button', '', classes.join(' '));
  box.type = 'button';
  box.disabled = true;
  box.dataset.market = market;
  if (reason && !result) box.title = reason;

  const top = node('span', '', 'pick-box-top');
  const check = node('span', result === 'lost' ? '✗' : (result === 'push' ? '=' : '✓'), 'pick-box-check');
  check.setAttribute('aria-hidden', 'true');
  top.append(node('span', label, 'pick-box-label'), check);
  box.append(top);
  box.append(node('strong', valid ? percent.format(probability) : '—', 'pick-box-prob'));

  const bar = node('span', '', 'pick-box-bar');
  const fill = node('i');
  if (valid) fill.style.width = `${Math.max(0, Math.min(100, probability * 100)).toFixed(1)}%`;
  bar.append(fill);
  box.append(bar);

  if (result) {
    const verdict = result === 'won' ? 'passé' : (result === 'lost' ? 'raté' : 'remboursé');
    box.setAttribute('aria-label', `${label} : ${verdict}`);
  }
  return box;
}

function buildRow(game, history, reference, score) {
  const row = node('article', '', 'match-row');
  const start = new Date(game.start_time || '');
  const time = Number.isFinite(start.getTime()) ? hour.format(start) : 'Horaire à confirmer';
  const isLive = !!(game.status && /en cours/i.test(game.status));
  const isDone = !!(game.status && /termin|final/i.test(game.status));
  row.dataset.status = isDone ? 'done' : isLive ? 'live' : 'upcoming';
  if (isDone) row.classList.add('is-done');

  const top = node('div', '', 'row-top');
  const meta = node('div', '', 'row-meta');
  meta.append(node('span', 'NBA', 'row-league'), node('span', '·', 'row-dot'));
  if (isLive) meta.append(node('span', 'EN DIRECT', 'live-badge'));
  else meta.append(node('span', time.replace(/^.*? /, ''), 'row-time'));
  if (rosterWarning(game)) meta.append(node('span', 'Effectif incertain', 'warn-pill'));

  const simBtn = node('button', 'Simuler ↗', 'row-sim-trigger sim-btn');
  simBtn.type = 'button';
  simBtn.title = 'Simuler le match';
  simBtn.setAttribute('aria-label', 'Simuler le match');
  simBtn.addEventListener('click', (e) => { e.stopPropagation(); showSimulation(game, simBtn); });
  top.append(meta, simBtn);

  const main = node('div', '', 'row-main');
  const matchup = node('div', '', 'row-matchup');
  matchup.setAttribute('role', 'button');
  matchup.tabIndex = 0;
  matchup.setAttribute('aria-label', `Voir la simulation : ${game.away_team} contre ${game.home_team}`);

  const home = node('div', '', 'row-team is-home');
  home.append(teamLogo(game.home_team), node('span', game.home_team));
  const away = node('div', '', 'row-team is-away');
  away.append(teamLogo(game.away_team), node('span', game.away_team));

  const hasScore = score && Number.isFinite(score.home) && Number.isFinite(score.away);
  const center = hasScore
    ? node('span', `${score.home} - ${score.away}`, 'row-score-pill')
    : node('span', 'vs', 'row-center-badge');
  matchup.append(home, center, away);

  const openSim = () => showSimulation(game, simBtn);
  matchup.addEventListener('click', openSim);
  matchup.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSim(); }
  });

  const picks = node('div', '', 'row-picks');
  const winnerResult = history ? pickResult(game, game.pick, score, 'winner') : null;
  picks.append(makePickBox('winner', `Vainqueur · ${shortTeam(game.pick)}`, game.pick_probability, game.no_bet_reason, winnerResult));

  const totalSelection = reference?.selection ? reference : null;
  const totalResult = history ? pickResult(game, totalSelection, score, 'total') : null;
  const totalLabel = totalSelection ? totalSelection.selection : 'Over / Under · —';
  picks.append(makePickBox('total', totalLabel, reference?.probability, game.no_bet_reason, totalResult));

  main.append(matchup, picks);
  row.append(top, main);
  return row;
}

function render() {
  if (!payload) return;
  const history = day.value === payload.yesterday;
  const totalPick = game => {
    const reference = game.total?.reference;
    return game.total?.references?.[margin.value] ?? (reference && Number(margin.value) === (reference.margin_points ?? 0) ? reference : null);
  };
  const metric = sort.value === 'total' ? game => totalPick(game)?.probability ?? -1 : game => game.pick_probability;
  const now = Date.now();
  const slate = payload.games.filter(game => game.date === day.value).map(game =>
    !game.status && Date.parse(game.start_time) - now > 24 * 3600000
      ? {...game, outside_window: true} : game);
  const ranked = slate.filter(game => game.pick && game.total).sort((a, b) => metric(b) - metric(a));
  status.textContent = `${slate.length} match${slate.length === 1 ? '' : 's'} · horaires de Paris`;
  const generated = history ? NaN : Date.parse(payload.generated_at);
  if (Number.isFinite(generated)) {
    status.textContent += ` · picks recalculés ${hour.format(generated)}`;
    if (Date.now() - generated > 5 * 60000) status.textContent += ' · actualisation en retard';
  }

  combo.replaceChildren();
  const comboData = !history ? (payload.safe_combos?.[day.value]?.ultra_safe || payload.safe_combos?.[day.value]?.safe || null) : null;
  if (comboData) {
    const card = node('section', '', 'combo-card' + (comboData.degraded ? ' is-degraded' : ''));
    const header = node('div', '', 'combo-header');
    header.append(node('h2', comboData.label || 'Combiné ultra safe'));
    header.append(node('span', comboData.degraded ? 'À titre indicatif' : 'Le plus prudent', 'combo-badge' + (comboData.degraded ? ' is-warn' : '')));
    if (comboData.degraded) header.append(node('span', (comboData.warning_reasons||[]).includes('started') ? '⚠️ Hors pré-match' : '⚠️ Risque élevé', 'warn-pill'));
    card.append(header);
    card.append(node('p', comboData.note || 'Les meilleurs picks disponibles pour cette journée.'));
    if (comboData.warning) {
      const alert = node('div', comboData.warning, 'combo-alert');
      card.append(alert);
    }
    const legs = node('div', '', 'combo-legs');
    for (const leg of comboData.legs || []) {
      const row = node('div', '', 'combo-leg');
      const left = node('div', '', 'combo-leg-team');
      left.append(teamLogo(leg.pick, 'leg-logo'));
      const meta = node('div');
      meta.append(node('strong', leg.pick));
      const legTime = leg.start_time ? hour.format(new Date(leg.start_time)) : '';
      const legStatus = leg.status === 'live' ? ' · En cours' : (leg.status === 'done' ? ' · Terminé' : '');
      meta.append(node('span', `${leg.match}${legTime ? ' · ' + legTime : ''}${legStatus}`));
      left.append(meta);
      row.append(left, node('span', percent.format(leg.probability), 'probability' + probClass(leg.probability)));
      legs.append(row);
    }
    card.append(legs);
    const foot = node('div', '', 'combo-footer');
    foot.append(node('div', `Probabilité combinée estimée : ${percent.format(comboData.combined_probability)}`, 'combo-total'));
    foot.append(node('div', 'Estimation modèle, pas une garantie.', 'combo-note'));
    card.append(foot);

    combo.append(card);
  }

  games.replaceChildren();
  for (const game of [...ranked, ...slate.filter(game => !game.pick || !game.total)]) {
    const reference = totalPick(game);
    const score = game.final_score;
    games.append(buildRow(game, history, reference, score));
  }
  if (!slate.length) games.append(node('p', 'Aucun match programmé pour cette journée.', 'empty'));
  initStatusFilters();
  applyStatusFilter();
}

async function refresh() {
  try {
    const data = await getJson('/api/picks');
    payload = Array.isArray(data.games) && Array.isArray(data.dates) ? data : await legacyBoard(data);
    if (!payload.backtest?.totals_by_margin) {
      const snapshot = await getJson('/static/daily-backtest.json').catch(() => null);
      if (snapshot?.totals_by_margin) payload.backtest = snapshot;
    }
    const previous = day.value;
    day.replaceChildren(...payload.dates.map(value => {
      const dayLabel = date.format(new Date(value + 'T00:00:00Z'));
      const option = node('option', value === payload.yesterday ? `Historique — veille (${dayLabel})` : dayLabel);
      option.value = value;
      return option;
    }));
    day.value = previous && previous !== lastToday && payload.dates.includes(previous) ? previous : payload.today;
    lastToday = payload.today;
    render();
  } catch {
    status.textContent = 'Données indisponibles. Nouvelle tentative dans une minute.';
  }
}


async function getJson(path) {
  const response = await fetch(path, {cache: 'no-store'});
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function legacyBoard(data) {
  if (!Array.isArray(data.picks)) throw new Error('Format de prévisions inconnu');
  const [calendar, backtest] = await Promise.all([
    getJson('/api/calendar'),
    getJson('/static/daily-backtest.json').catch(() => ({}))
  ]);
  const now = new Date();
  const parts = Object.fromEntries(nbaDay.formatToParts(now).map(part => [part.type, part.value]));
  const midnight = Date.UTC(parts.year, Number(parts.month) - 1, parts.day);
  const dates = Array.from({length: 8}, (_, index) => new Date(midnight + index * 86400000).toISOString().slice(0, 10));
  const picks = new Map(data.picks.filter(pick => pick.model === 'daily_strategy').map(pick => [pick.game_id, pick]));
  const games = calendar.games.filter(game => dates.includes(game.date)).map(game => {
    const start = Date.parse(game.start_time);
    const status = game.home_points != null ? 'Terminé' : start <= now ? "Coup d'envoi passé" : null;
    const outside_window = !status && start - now > 24 * 3600000;
    const prediction = picks.get(game.game_id);
    const total = prediction?.total;
    const fresh = quote => {
      const age = now - Date.parse(quote?.captured_at);
      return age >= 0 && age <= 4 * 3600000;
    };
    return {
      ...prediction, ...game, status, outside_window,
      moneyline_quote: fresh(prediction?.moneyline_quote) ? prediction.moneyline_quote : null,
      total: total?.market_signal && !fresh(total.market_signal) && total.reference
        ? {...total, market_signal: null, display_pick: total.reference.selection,
           pick_probability: total.reference.probability}
        : total
    };
  });
  return {today: dates[0], dates, games, backtest, generated_at: data.generated_at};
}

day.addEventListener('change', render);
sort.addEventListener('change', render);
margin.addEventListener('change', () => {
  localStorage.setItem('nba-total-margin', margin.value);
  render();
});
refresh();
setInterval(refresh, 60000);
