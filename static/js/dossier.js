const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const api = async url => { const r = await fetch(url); if (!r.ok) throw new Error((await r.json()).error || r.statusText); return r.json(); };
const linkFor = (type,id,label) => `<a href="/dossier/${type}/${encodeURIComponent(id)}">${esc(label)}</a>`;
const paperLink = (doi,label) => linkFor('paper',doi,label || doi);

async function loadOverview(){
  const o=await api('/api/dossier/overview');
  document.getElementById('overview').innerHTML=Object.entries(o).map(([k,v])=>`<div class="metric"><strong>${v}</strong>${esc(k)}</div>`).join('');
}

function card(title,body){return `<section class="card"><h3>${esc(title)}</h3>${body}</section>`}
function renderSearch(data){
  const groups=[];
  if(data.works.length) groups.push(card('Papers',data.works.map(w=>`<p>${paperLink(w.doi,w.title||w.doi)} <span class="muted">${esc(w.publication_year||'')}</span></p>`).join('')));
  if(data.persons.length) groups.push(card('Authors',data.persons.map(p=>`<p>${linkFor('author',p.person_id,p.display_name)}</p>`).join('')));
  if(data.organizations.length) groups.push(card('Institutions',data.organizations.map(o=>`<p>${linkFor('institution',o.organization_id,o.display_name)} <span class="muted">${esc(o.country_code||'')}</span></p>`).join('')));
  const el=document.getElementById('results');el.hidden=false;el.innerHTML=`<h2>Search results</h2><div class="results-grid">${groups.join('')||'<p>No matches in this imported slice.</p>'}</div>`;
}

function outcomeBadges(r){return ['attempt_type','outcome','outcome_replication','outcome_computation','outcome_robustness'].filter(k=>r[k]).map(k=>`<span class="badge">${esc(k.replace('outcome_',''))}: ${esc(r[k])}</span>`).join('')}
function relationship(r){return `<div class="relationship"><div>${r.original_doi?paperLink(r.original_doi,r.original_title||r.original_doi):'Unknown original'} → ${r.report_doi?paperLink(r.report_doi,r.report_title||r.report_doi):'Unknown report'}</div><div>${outcomeBadges(r)}</div>${r.evidence_quote?`<p class="muted">${esc(r.evidence_quote)}</p>`:''}<small>FLoRA relationship ${esc(r.relationship_id)} · source label ${esc(r.source_label||'not supplied')}</small></div>`}

function renderPaper(d){
  const e=d.entity;
  const authors=d.authors.map(a=>`<div class="relationship">${linkFor('author',a.person_id,a.display_name)} ${a.orcid?`<span class="muted">ORCID ${esc(a.orcid)}</span>`:''}<div>${a.organizations.map(o=>linkFor('institution',o.organization_id,o.display_name)).join(' · ')||'<span class="muted">No resolved affiliation in this source</span>'}</div></div>`).join('');
  const assertions=d.assertions.map(a=>`<tr><td>${esc(a.source_name)}</td><td>${esc(a.field_name)}</td><td>${esc(a.retrieved_at)}</td></tr>`).join('');
  return `<header class="entity-head"><p class="eyebrow">Paper / DOI dossier</p><h1>${esc(e.title||e.doi)}</h1><p>${esc(e.doi)} · ${esc(e.publication_year||'year unknown')} · ${esc(e.venue||'venue unknown')}</p></header><div class="warning">Denominator: ${d.denominator} FLoRA relationships in the imported slice. Citations (${esc(e.cited_by_count??'not available')}) and online attention are context, not evidence of rigor.</div><div class="card-grid"><section class="panel"><h2>Evidence relationships</h2>${d.relationships.map(relationship).join('')||'<p>No linked relationships.</p>'}</section><section class="panel"><h2>Authors and work-time affiliations</h2>${authors||'<p>No resolved authors.</p>'}</section><section class="panel"><h2>Metadata profile</h2><dl><dt>OpenAlex</dt><dd>${esc(e.openalex_id||'unresolved')}</dd><dt>Open access</dt><dd>${e.is_open_access?'yes':'no/unknown'}</dd><dt>Metadata status</dt><dd>${esc(e.metadata_status)}</dd></dl><h3>Provenance</h3><table class="source-table"><tr><th>Source</th><th>Assertion</th><th>Retrieved</th></tr>${assertions}</table></section></div>`;
}

function renderAuthor(d){const e=d.entity;return `<header class="entity-head"><p class="eyebrow">Author dossier</p><h1>${esc(e.display_name)}</h1><p>Resolution: ${esc(e.resolution_method)} (${Math.round(e.resolution_confidence*100)}% confidence)</p></header><div class="warning">Denominator: ${d.denominator} distinct FLoRA relationships touched by this author's papers in the imported slice. This is not a ranking of the person.</div><div class="card-grid"><section class="panel"><h2>Evidence roles</h2>${d.evidence_roles.map(r=>`<p><strong>${esc(r.relationship_count)}</strong> ${esc(r.evidence_role)}</p>`).join('')}</section><section class="panel"><h2>Papers</h2>${d.works.map(w=>`<p>${paperLink(w.doi,w.title||w.doi)} <span class="muted">${esc(w.publication_year||'')}</span></p>`).join('')}</section><section class="panel"><h2>Affiliations observed on these works</h2>${d.organizations.map(o=>`<p>${linkFor('institution',o.organization_id,o.display_name)} · ${esc(o.work_count)} work(s) · ${esc(o.first_year||'?')}–${esc(o.last_year||'?')}</p>`).join('')||'<p>No resolved institutions.</p>'}</section></div>`}

function renderInstitution(d){const e=d.entity;return `<header class="entity-head"><p class="eyebrow">Institution dossier</p><h1>${esc(e.display_name)}</h1><p>${esc(e.country_code||'country unknown')} · resolution ${esc(e.resolution_method)}</p></header><div class="warning">Denominator: ${d.denominator} distinct FLoRA relationships attached through work-time affiliations in this imported slice. Present affiliation must not be projected backward.</div><div class="card-grid"><section class="panel"><h2>People</h2>${d.people.map(p=>`<p>${linkFor('author',p.person_id,p.display_name)} · ${esc(p.work_count)} work(s)</p>`).join('')}</section><section class="panel"><h2>Papers</h2>${d.works.map(w=>`<p>${paperLink(w.doi,w.title||w.doi)} <span class="muted">${esc(w.publication_year||'')}</span></p>`).join('')}</section></div>`}

async function loadDossier(type,id){const d=await api(`/api/dossier/${type}/${encodeURIComponent(id)}`);const el=document.getElementById('dossier');el.hidden=false;el.innerHTML=type==='paper'?renderPaper(d):type==='author'?renderAuthor(d):renderInstitution(d);}
document.getElementById('search-form').addEventListener('submit',async e=>{e.preventDefault();const q=document.getElementById('search').value.trim();if(q)renderSearch(await api('/api/dossier/search?q='+encodeURIComponent(q)));});
loadOverview().catch(console.error);
const {entityType,entityId}=document.body.dataset;if(entityType&&entityId)loadDossier(entityType,entityId).catch(err=>{const el=document.getElementById('dossier');el.hidden=false;el.innerHTML=`<p class="warning">${esc(err.message)}</p>`});
