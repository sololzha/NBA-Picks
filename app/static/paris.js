const $ = id => document.getElementById(id);
const pct = new Intl.NumberFormat('fr-FR', {style:'percent', minimumFractionDigits:1, maximumFractionDigits:1, signDisplay:'exceptZero'});
const share = new Intl.NumberFormat('fr-FR', {style:'percent', maximumFractionDigits:0});
const num = new Intl.NumberFormat('fr-FR', {minimumFractionDigits:2, maximumFractionDigits:2});
const units = new Intl.NumberFormat('fr-FR', {minimumFractionDigits:2, maximumFractionDigits:2, signDisplay:'exceptZero'});
const when = new Intl.DateTimeFormat('fr-FR', {weekday:'short', day:'numeric', month:'short', hour:'2-digit', minute:'2-digit', timeZone:'Europe/Paris'});
// Sur le site publié, les données viennent du dernier relevé enregistré par GitHub.
const PUBLISHED = !['127.0.0.1', 'localhost'].includes(location.hostname);
const DATA_URL = PUBLISHED ? 'https://raw.githubusercontent.com/sololzha/NBA-Picks/main/data/paris.json' : '/api/paris';
const known = value => value !== null && value !== undefined;
let data, checked;

function cell(row, text, cls, note) {
  const td = document.createElement('td');
  td.textContent = text;
  if (cls) td.className = cls;
  if (note) { const small = document.createElement('small'); small.textContent = note; td.append(small); }
  row.append(td);
}
function fill(body, rows, columns, empty) {
  body.replaceChildren(...rows);
  if (!rows.length) { const row = document.createElement('tr'); cell(row, empty, 'muted'); row.firstChild.colSpan = columns; body.append(row); }
}
async function call(url, body) {
  const response = await fetch(url, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {cache:'no-store'});
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Vérifie les cotes saisies.');
  return payload;
}
function render() {
  const {sync} = data;
  $('status').textContent = !sync.has_key
    ? 'Relevé automatique inactif : clé The Odds API absente.'
    : [sync.last_success ? `Cotes relevées ${when.format(new Date(sync.last_success))}` : 'Premier relevé en attente', sync.message, sync.remaining ? `${Number(sync.remaining)} relevés restants ce mois-ci` : null].filter(Boolean).join(' · ');
  if (!sync.last_success || Date.now() - Date.parse(sync.last_success) > 24 * 3600000) $('status').textContent = `Relevé en retard : ${$('status').textContent}`;
  $('refresh').hidden = PUBLISHED || !sync.has_key;
  $('manual').hidden = PUBLISHED;

  const auto = data.summaries.auto, manual = data.summaries.manuel;
  $('conclusion').textContent = auto.conclusion.text;
  const range = item => item && known(item.low) ? ` (${pct.format(item.low)} à ${pct.format(item.high)})` : '';
  const facts = [['Paris automatiques réglés', `${auto.settled} / ${data.rules.final_check}`],
    ['Gagnés', auto.settled ? share.format(auto.won / auto.settled) : '–'],
    ['Résultat fictif, mise de 1', auto.settled ? units.format(auto.profit) : '–'],
    ['ROI', auto.roi ? pct.format(auto.roi.mean) + range(auto.roi) : '–'],
    ['CLV', auto.clv ? pct.format(auto.clv.mean) + range(auto.clv) : '–'],
    ['Paris manuels', manual.settled ? `${manual.settled} · ROI ${pct.format(manual.roi.mean)}` : String(manual.count)]];
  $('summary').replaceChildren(...facts.map(([name, value]) => {
    const box = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = name; dd.textContent = value; box.append(dt, dd); return box;
  }));

  fill($('games'), data.games.filter(game => new Date(game.start_time) > new Date()).map(game => {
    const row = document.createElement('tr'), best = game.best;
    cell(row, game.match, '', when.format(new Date(game.start_time)));
    if (!best) { for (const text of ['–', '–', '–', '–', game.reference ? 'Pas de cote française' : 'Pas de cote Pinnacle']) cell(row, text, 'muted'); return row; }
    cell(row, best.selection, '', best.book);
    cell(row, num.format(best.odds));
    cell(row, num.format(best.target_odds));
    cell(row, pct.format(best.edge));
    // Le verdict vaut pour l'heure du relevé, affichée en haut de page.
    if (!game.fresh) cell(row, 'Cotes trop anciennes', 'muted');
    else cell(row, best.text, best.code === 'oui' ? 'value-yes' : 'value-no');
    return row;
  }), 6, 'Aucun match dans les prochaines 24 h.');

  fill($('bets'), data.bets.map(bet => {
    const row = document.createElement('tr');
    cell(row, bet.match, '', bet.start_time ? when.format(new Date(bet.start_time)) : '');
    cell(row, bet.selection); cell(row, bet.book); cell(row, num.format(bet.odds)); cell(row, bet.origin);
    cell(row, bet.outcome, bet.outcome === 'gagné' ? 'value-yes' : bet.outcome === 'perdu' ? 'value-no' : 'muted');
    cell(row, known(bet.profit) ? units.format(bet.profit) : '–'); cell(row, known(bet.clv) ? pct.format(bet.clv) : '–');
    return row;
  }), 8, 'Aucun pari fictif pour le moment.');

  const selected = $('game').value;
  $('game').replaceChildren(...data.games.map(game => new Option(game.match, game.game_id)));
  if (data.games.some(game => game.game_id === selected)) $('game').value = selected;
  else pickGame();
}
function pickGame() {
  const game = data.games.find(item => item.game_id === $('game').value);
  resetCheck();
  if (!game) return;
  $('side').options[0].text = game.home; $('side').options[1].text = game.away;
  $('ref-home-label').textContent = `Pinnacle ${game.home}`; $('ref-away-label').textContent = `Pinnacle ${game.away}`;
  const reference = game.fresh ? game.reference : null;
  $('ref-home').value = reference ? num.format(reference.home) : ''; $('ref-away').value = reference ? num.format(reference.away) : '';
}
function resetCheck() { checked = null; $('add').hidden = true; $('answer').textContent = ''; $('answer').className = 'value-answer'; }
const read = id => Number($(id).value.trim().replace(',', '.'));

async function load() {
  try { data = await call(DATA_URL); render(); }
  catch { $('status').textContent = 'Impossible de charger les paris fictifs.'; }
}
$('game').addEventListener('change', pickGame);
$('check').addEventListener('input', event => { if (event.target.id !== 'game') resetCheck(); });
$('check').addEventListener('submit', async event => {
  event.preventDefault(); resetCheck();
  const body = {game_id:$('game').value, side:$('side').value, odds:read('odds'), reference_home:read('ref-home'), reference_away:read('ref-away')};
  try {
    const result = await call('/api/paris/verifier', body);
    $('answer').textContent = `${result.text} Avantage ${pct.format(result.edge)}, cote à atteindre : ${num.format(result.target_odds)}.`;
    $('answer').classList.add(result.code === 'oui' ? 'value-yes' : 'value-no');
    if (result.code === 'oui') { checked = body; $('add').hidden = false; }
  } catch (error) { $('answer').textContent = error.message; }
});
$('add').addEventListener('click', async () => {
  try { await call('/api/paris/ajouter', checked); resetCheck(); $('answer').textContent = 'Pari fictif ajouté au journal.'; await load(); }
  catch (error) { $('answer').textContent = error.message; }
});
$('refresh').addEventListener('click', async () => {
  $('refresh').disabled = true;
  let message;
  try { message = (await call('/api/paris/relever', {})).message; } catch { message = 'Relevé impossible pour le moment.'; }
  await load(); $('status').textContent = message; $('refresh').disabled = false;
});
fetch('/static/strategies.json').then(response => response.json()).then(report => {
  $('backtest-note').textContent = report.note;
  fill($('backtest'), report.rows.map(item => {
    const row = document.createElement('tr');
    cell(row, item.name); cell(row, item.count.toLocaleString('fr-FR')); cell(row, share.format(item.win));
    cell(row, pct.format(item.before)); cell(row, pct.format(item.roi), item.high < 0 ? 'value-no' : ''); cell(row, `${pct.format(item.low)} à ${pct.format(item.high)}`);
    return row;
  }), 6, 'Backtest indisponible.');
}).catch(() => { $('backtest-note').textContent = 'Backtest indisponible.'; });
load();
setInterval(load, 60000);
