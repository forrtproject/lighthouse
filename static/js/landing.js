'use strict';

const root = document.documentElement;
let darkMode = root.dataset.theme === 'dark';
function applyTheme() {
  root.dataset.theme = darkMode ? 'dark' : 'light';
  try { localStorage.setItem('theme', darkMode ? 'dark' : 'light'); } catch (_) {}
  document.getElementById('icon-sun').style.display = darkMode ? 'none' : 'block';
  document.getElementById('icon-moon').style.display = darkMode ? 'block' : 'none';
}
applyTheme();
document.getElementById('theme-toggle').addEventListener('click', () => { darkMode = !darkMode; applyTheme(); });

const fmt = n => Number(n || 0).toLocaleString('en');
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));

function normalizeDoi(value) {
  let text = String(value || '').trim();
  text = text.replace(/^doi\s*:\s*/i, '');
  text = text.replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, '');
  text = text.split(/[?#]/, 1)[0].trim();
  text = text.replace(/[\s\]\[{}<>"']+$/g, '').replace(/[.,;:]+$/g, '');
  if (!/^10\.\d{4,9}\/[\S]+$/i.test(text)) return null;
  return text.toLowerCase();
}

function openDoi(raw) {
  const doi = normalizeDoi(raw);
  if (!doi) return false;
  window.location.assign('/dossier/paper/' + encodeURIComponent(doi));
  return true;
}

const searchForm = document.getElementById('universal-search');
const searchInput = document.getElementById('universal-q');
const searchHelp = document.getElementById('search-help');
searchForm.addEventListener('submit', async event => {
  event.preventDefault();
  const query = searchInput.value.trim();
  if (!query) return;
  if (openDoi(query)) return;
  searchHelp.classList.remove('error');
  searchHelp.textContent = 'Searching the connected records…';
  try {
    const response = await fetch('/api/dossier/search?q=' + encodeURIComponent(query));
    if (!response.ok) throw new Error('Search unavailable');
    const data = await response.json();
    if (data.exact_match?.doi) return openDoi(data.exact_match.doi);
    if (data.works?.length) return openDoi(data.works[0].doi);
    if (data.persons?.length) return window.location.assign('/dossier/author/' + encodeURIComponent(data.persons[0].person_id));
    if (data.organizations?.length) return window.location.assign('/dossier/institution/' + encodeURIComponent(data.organizations[0].organization_id));
    searchHelp.textContent = 'No connected record found yet. Try a complete DOI, title, person or institution.';
    searchHelp.classList.add('error');
  } catch (_) {
    searchHelp.textContent = 'Search is temporarily unavailable. You can still open the evidence map.';
    searchHelp.classList.add('error');
  }
});
document.querySelector('[data-demo-doi]').addEventListener('click', event => openDoi(event.currentTarget.dataset.demoDoi));

const entityViews = {
  effect: {
    kicker: 'EFFECT VIEW · FACIAL FEEDBACK',
    question: 'Across independent tests, under which conditions does the effect appear?',
    explanation: 'Separate replication outcomes from study conditions, precision and independence. A mixed pattern is information—not a verdict to hide inside an average.',
    links: [['Original paper','/dossier/paper/10.1037%2F0022-3514.54.5.768'],['Fritz Strack','/dossier/author/A5078574152'],['University of Mannheim','/dossier/institution/I177802217']],
    metrics: [['2','linked reports'],['1 / 1','successful / failed'],['16','lab-level records'],['3','source systems']]
  },
  paper: {
    kicker: 'PAPER VIEW · 10.1037/0022-3514.54.5.768',
    question: 'Which claims in this paper have been tested again—and by which evidence?',
    explanation: 'Paper-level evidence keeps bibliographic facts, authorship, citations, linked effects and integrity events separate. A paper may contain several claims with different evidence trails.',
    links: [['Open paper dossier','/dossier/paper/10.1037%2F0022-3514.54.5.768'],['Effect view','#evidence'],['Correct this record','/report-issue?entity_type=paper&entity_id=10.1037%2F0022-3514.54.5.768']],
    metrics: [['1988','publication year'],['3','resolved authors'],['2,221','OpenAlex citations'],['2','linked FLoRA reports']]
  },
  researcher: {
    kicker: 'RESEARCHER VIEW · IMPORTED SCOPE',
    question: 'Which parts of a researcher’s work have replication evidence—and where is coverage absent?',
    explanation: 'This view describes the imported evidence portfolio, not a person’s quality or complete career. It shows coverage, roles and independence without ranking researchers.',
    links: [['Open researcher dossier','/dossier/author/A5078574152'],['Original paper','/dossier/paper/10.1037%2F0022-3514.54.5.768'],['Work-time institution','/dossier/institution/I177802217']],
    metrics: [['1','imported authored work'],['2','replication links'],['16','effect-level records'],['0','rejected records']]
  },
  institution: {
    kicker: 'INSTITUTION VIEW · WORK-TIME AFFILIATIONS',
    question: 'What evidence is connected to work produced at an institution—and how complete is that map?',
    explanation: 'Affiliations are tied to works, not assigned permanently to people. The view exposes data coverage and collaboration opportunities; it is not an institutional league table.',
    links: [['Open institution dossier','/dossier/institution/I177802217'],['Connected researcher','/dossier/author/A5078574152'],['Correct affiliation','/report-issue?entity_type=institution&entity_id=I177802217']],
    metrics: [['1','work-time affiliated work'],['1','resolved person'],['2','replication links'],['16','linked lab records']]
  },
  field: {
    kicker: 'FIELD VIEW · SOCIAL PSYCHOLOGY PATH',
    question: 'Where is replication coverage dense, where is it thin, and what should be tested next?',
    explanation: 'Field views aggregate comparable units and preserve denominators. They reveal blind spots, method concentrations and opportunities for coordinated replication.',
    links: [['Open psychology map','/explore?field=Psychology'],['Browse all dossiers','/dossiers'],['See source coverage','#sources']],
    metrics: [['1','original in this path'],['2','linked reports'],['16','lab records'],['5+','future evidence dimensions']]
  }
};

function renderEntity(key) {
  const view = entityViews[key];
  document.getElementById('entity-kicker').textContent = view.kicker;
  document.getElementById('entity-question').textContent = view.question;
  document.getElementById('entity-explanation').textContent = view.explanation;
  document.getElementById('entity-links').innerHTML = view.links.map(([label, href]) => `<a href="${esc(href)}">${esc(label)}</a>`).join('');
  document.getElementById('entity-metrics').innerHTML = view.metrics.map(([value, label]) => `<div><b>${esc(value)}</b><span>${esc(label)}</span><em>Observed in imported scope</em></div>`).join('');
}
document.querySelectorAll('.entity-tab').forEach((tab, index, tabs) => {
  tab.addEventListener('click', () => {
    tabs.forEach(item => { item.classList.remove('active'); item.setAttribute('aria-selected','false'); });
    tab.classList.add('active'); tab.setAttribute('aria-selected','true'); renderEntity(tab.dataset.entity);
  });
  tab.addEventListener('keydown', event => {
    if (!['ArrowLeft','ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const next = (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    tabs[next].focus(); tabs[next].click();
  });
});
renderEntity('effect');

async function loadDashboard() {
  try {
    const response = await fetch('/api/dashboard');
    if (!response.ok) throw new Error('Dashboard data unavailable');
    const data = await response.json();
    const portfolio = data.portfolio || {};
    const alt = data.altmetric || {};
    const values = {
      works: portfolio.works,
      relationships: portfolio.relationships,
      effects: portfolio.effects,
      altmetric: alt.tracked_outputs,
      attention: alt.outputs_with_attention,
      mentions: alt.total_mentions,
    };
    Object.entries(values).forEach(([key, value]) => {
      if (value == null) return;
      document.querySelectorAll(`[data-stat="${key}"]`).forEach(node => node.textContent = fmt(value));
    });
    if (alt.coverage_percent != null) document.querySelector('[data-stat="coverage"]').textContent = alt.coverage_percent + '%';
    if (!alt.available) {
      document.getElementById('top-outputs').innerHTML = '<li class="loading">Altmetric export is not loaded in this checkout; the rest of the dashboard remains observed.</li>';
      return;
    }
    const totals = Object.entries(alt.source_totals || {}).filter(([,value]) => value > 0).sort((a,b) => b[1]-a[1]).slice(0,6);
    const max = Math.max(...totals.map(([,value]) => value), 1);
    document.getElementById('attention-bars').innerHTML = totals.map(([label,value]) => `<div class="coverage-bar"><span>${esc(label)}</span><div><i style="width:${Math.max(2,value/max*100)}%"></i></div><span>${fmt(value)}</span></div>`).join('');
    document.getElementById('top-outputs').innerHTML = (alt.top_outputs || []).map(item => `<li><div><strong>${esc(item.title)}</strong><small>${esc(item.journal || item.doi)}</small></div><b>${fmt(item.score)}</b></li>`).join('');
  } catch (error) {
    console.error(error);
    document.getElementById('top-outputs').innerHTML = '<li class="loading">Live portfolio summary could not be loaded.</li>';
  }
}
loadDashboard();
