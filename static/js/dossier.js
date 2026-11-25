const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const api = async url => { const r = await fetch(url); if (!r.ok) throw new Error((await r.json()).error || r.statusText); return r.json(); };
const linkFor = (type,id,label) => `<a href="/dossier/${type}/${encodeURIComponent(id)}">${esc(label)}</a>`;
const paperLink = (doi,label) => linkFor('paper',doi,label || doi);

async function loadOverview(){
  const o=await api('/api/dossier/overview');
  document.getElementById('overview').innerHTML=Object.entries(o).map(([k,v])=>`<div class="metric"><strong>${v}</strong>${esc(k)}</div>`).join('');
}

function reportLink(entityType,entityId,field,value,source,category){
  const q=new URLSearchParams({entity_type:entityType,entity_id:entityId,field:field||'',value:value==null?'':String(value).slice(0,2000),source:source||'',category:category||'wrong_value'});
  return `<a class="report-link" href="/report-issue?${q}">Report a data issue</a>`;
}
function crosswalkBadges(record,type,id){
  const links=(record.crosswalk||[]).map(l=>{const other=l.left_id===id?`${l.right_type} ${l.right_id}`:`${l.left_type} ${l.left_id}`;return `<span class="badge status-${esc(l.status)}" title="${esc(l.method)} · ${esc(l.reason)} · confidence ${esc(l.confidence)}">${esc(l.link_kind)} ${esc(l.status)}: ${esc(other)}</span>`}).join('');
  const q=(record.quarantine||[]).filter(x=>(x.status==='quarantined'||x.status==='rejected')&&x.reason==='validation_reject').map(x=>`<span class="badge status-rejected">excluded: ${esc(x.rule_ids)}</span>`).join('');
  return (links||q)?`<div>${q}${links}</div>`:'<div><span class="badge">no crosswalk link</span></div>';
}
function coveragePanel(c){
  if(!c) return '';
  const s=c.source_counts,u=c.unique_effect_level_units,r=c.relationship_level,m=c.missing,x=c.excluded.validation_rejected;
  const range=u.range_if_unresolved_candidates_resolved;
  return `<section class="panel coverage"><h2>Coverage and overlap</h2><p class="muted">${esc(c.scope)}</p>
  <div class="metrics"><div class="metric"><strong>${s.flora_relationships}</strong>FLoRA relationships</div><div class="metric"><strong>${s.fred_effects}</strong>FReD effects</div><div class="metric"><strong>${s.observatory_records}</strong>Observatory rows</div><div class="metric"><strong>${u.count}</strong>unique effect-level units (accepted crosswalk)</div></div>
  <dl><dt>Source counts additive?</dt><dd>No — the sources overlap</dd>
  <dt>Unit composition</dt><dd>${u.fred_only} FReD only · ${u.fred_and_observatory} FReD + Observatory · ${u.observatory_only} Observatory only</dd>
  <dt>Range if candidates resolved</dt><dd>${range[0]}–${range[1]} units (${c.unresolved.observatory_records_that_may_duplicate_fred} Observatory rows may duplicate FReD)</dd>
  <dt>Unresolved</dt><dd>${c.unresolved.quarantined_links} quarantined links · ${c.unresolved.records_with_unresolved_same_effect_candidates} records with unresolved candidates</dd>
  <dt>Relationship level</dt><dd>${r.with_effect_level_records} of ${r.flora_relationships} FLoRA relationships have effect-level records; ${r.without_effect_level_records} do not</dd>
  <dt>Excluded (validation reject)</dt><dd>${x.flora_relationship} FLoRA · ${x.fred_effect} FReD · ${x.observatory_record} Observatory</dd>
  <dt>Missing</dt><dd>${m.observatory_records_without_upstream_id} Observatory rows without upstream ID · ${m.effect_level_records_not_in_a_flora_relationship} effect-level records outside FLoRA · DOI side missing: ${Object.entries(m.records_missing_a_doi_side).map(([k,v])=>`${esc(k)} ${v}`).join(', ')}</dd>
  <dt>Validation findings</dt><dd>${c.validation_findings.reject} reject · ${c.validation_findings.flag} flag · ${c.validation_findings.info} info</dd></dl>
  ${c.warnings.map(w=>`<p class="warning">${esc(w)}</p>`).join('')}</section>`;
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
function relationship(r){return `<div class="relationship"><div>${r.original_doi?paperLink(r.original_doi,r.original_title||r.original_doi):'Unknown original'} → ${r.report_doi?paperLink(r.report_doi,r.report_title||r.report_doi):'Unknown report'}</div><div>${outcomeBadges(r)}</div>${r.evidence_quote?`<p class="muted">${esc(r.evidence_quote)}</p>`:''}${crosswalkBadges(r,'flora_relationship',r.relationship_id)}<small>FLoRA relationship ${esc(r.relationship_id)} · source label ${esc(r.source_label||'not supplied')}</small>${reportLink('flora_relationship',r.relationship_id,'outcome',r.outcome,'FLoRA')}</div>`}
function effectRecord(e){return `<div class="relationship"><div><strong>${esc(e.description||e.effect_uid)}</strong></div><div>${e.reported_success?`<span class="badge">source-reported: ${esc(e.reported_success)}</span>`:''}${e.discipline?`<span class="badge">${esc(e.discipline)}</span>`:''}</div><p>Original: n=${esc(e.original_n||'?')}, ${esc(e.original_effect_type||'effect')}=${esc(e.original_effect_value||'?')}, p=${esc(e.original_p_value||'?')}<br>Report: n=${esc(e.report_n||'?')}, ${esc(e.report_effect_type||'effect')}=${esc(e.report_effect_value||'?')}, p=${esc(e.report_p_value||'?')}</p>${crosswalkBadges(e,'fred_effect',e.effect_uid)}<small>FReD permanent effect ID ${esc(e.effect_uid)} (legacy effect_id ${esc(e.effect_id||'n/a')})${e.author_overlap_pct?` · replication-author overlap ${esc(e.author_overlap_pct)}%`:''}</small>${reportLink('fred_effect',e.effect_uid,'reported_success',e.reported_success,'FReD 2026.11.2')}</div>`}
function observatoryRecord(e){return `<div class="relationship"><div><strong>${esc(e.description||e.record_id)}</strong></div><div>${e.result?`<span class="badge">Observatory result: ${esc(e.result)}</span>`:''}${e.replication_type?`<span class="badge">${esc(e.replication_type)}</span>`:''}</div><p>Original: n=${esc(e.original_n||'?')}, ${esc(e.original_effect_type||'effect')}=${esc(e.original_effect_value||'?')}, r=${esc(e.original_effect_r||'?')}<br>Report: n=${esc(e.report_n||'?')}, ${esc(e.report_effect_type||'effect')}=${esc(e.report_effect_value||'?')}, r=${esc(e.report_effect_r||'?')}</p><small>${esc(e.snapshot_version)} row ${esc(e.source_row_number)}${e.upstream_effect_id?` · upstream ${esc(e.upstream_effect_id)}`:''} · validated ${esc(e.validation_status||'not stated')}</small>${crosswalkBadges(e,'observatory_record',e.record_id)}${reportLink('observatory_record',e.record_id,'upstream_effect_id',e.upstream_effect_id,'Observatory '+(e.snapshot_version||''),e.upstream_effect_id?'wrong_crosswalk_match':'missed_crosswalk_match')}</div>`}

function renderPaper(d){
  const e=d.entity;
  const authors=d.authors.map(a=>`<div class="relationship">${linkFor('author',a.person_id,a.display_name)} ${a.orcid?`<span class="muted">ORCID ${esc(a.orcid)}</span>`:''}<div>${a.organizations.map(o=>linkFor('institution',o.organization_id,o.display_name)).join(' · ')||'<span class="muted">No resolved affiliation in this source</span>'}</div></div>`).join('');
  const assertions=d.assertions.map(a=>`<tr><td>${esc(a.source_name)}</td><td>${esc(a.field_name)}</td><td>${esc(a.retrieved_at)}</td></tr>`).join('');
  return `<header class="entity-head"><p class="eyebrow">Paper / DOI dossier</p><h1>${esc(e.title||e.doi)}</h1><p>${esc(e.doi)} · ${esc(e.publication_year||'year unknown')} · ${esc(e.venue||'venue unknown')} · citations ${esc(e.cited_by_count??'not available')} (context, not rigor)${reportLink('paper',e.doi,'metadata',e.title,'OpenAlex/FLoRA/FReD')}</p></header>${coveragePanel(d.coverage)}<div class="card-grid"><section class="panel"><h2>Evidence relationships</h2>${d.relationships.map(relationship).join('')||'<p>No linked FLoRA relationships.</p>'}</section><section class="panel"><h2>FReD effect records</h2>${d.effects.map(effectRecord).join('')||'<p>No linked FReD effect records.</p>'}</section><section class="panel"><h2>Observatory records</h2>${d.observatory_records.map(observatoryRecord).join('')||'<p>No linked Observatory records.</p>'}</section><section class="panel"><h2>Authors and work-time affiliations</h2>${authors||'<p>No resolved authors.</p>'}</section><section class="panel"><h2>Metadata profile</h2><dl><dt>OpenAlex</dt><dd>${esc(e.openalex_id||'unresolved')}</dd><dt>Open access</dt><dd>${e.is_open_access?'yes':'no/unknown'}</dd><dt>Metadata status</dt><dd>${esc(e.metadata_status)}</dd></dl><h3>Provenance</h3><table class="source-table"><tr><th>Source</th><th>Assertion</th><th>Retrieved</th></tr>${assertions}</table></section></div>`;
}

function renderAuthor(d){const e=d.entity;return `<header class="entity-head"><p class="eyebrow">Author dossier</p><h1>${esc(e.display_name)}</h1><p>Resolution: ${esc(e.resolution_method)} (${Math.round(e.resolution_confidence*100)}% confidence)${reportLink('author',e.person_id,'display_name',e.display_name,'OpenAlex','wrong_author_or_affiliation')}</p></header>${coveragePanel(d.coverage)}<div class="card-grid"><section class="panel"><h2>Evidence roles</h2>${d.evidence_roles.map(r=>`<p><strong>${esc(r.relationship_count)}</strong> ${esc(r.evidence_role)}</p>`).join('')}</section><section class="panel"><h2>Papers</h2>${d.works.map(w=>`<p>${paperLink(w.doi,w.title||w.doi)} <span class="muted">${esc(w.publication_year||'')}</span></p>`).join('')}</section><section class="panel"><h2>Affiliations observed on these works</h2>${d.organizations.map(o=>`<p>${linkFor('institution',o.organization_id,o.display_name)} · ${esc(o.work_count)} work(s) · ${esc(o.first_year||'?')}–${esc(o.last_year||'?')}</p>`).join('')||'<p>No resolved institutions.</p>'}</section></div>`}

function renderInstitution(d){const e=d.entity;return `<header class="entity-head"><p class="eyebrow">Institution dossier</p><h1>${esc(e.display_name)}</h1><p>${esc(e.country_code||'country unknown')} · resolution ${esc(e.resolution_method)}${reportLink('institution',e.organization_id,'display_name',e.display_name,'OpenAlex','wrong_author_or_affiliation')}</p></header>${coveragePanel(d.coverage)}<p class="warning">Work-time affiliations only; present affiliation must not be projected backward.</p><div class="card-grid"><section class="panel"><h2>People</h2>${d.people.map(p=>`<p>${linkFor('author',p.person_id,p.display_name)} · ${esc(p.work_count)} work(s)</p>`).join('')}</section><section class="panel"><h2>Papers</h2>${d.works.map(w=>`<p>${paperLink(w.doi,w.title||w.doi)} <span class="muted">${esc(w.publication_year||'')}</span></p>`).join('')}</section></div>`}

async function loadDossier(type,id){const d=await api(`/api/dossier/${type}/${encodeURIComponent(id)}`);const el=document.getElementById('dossier');el.hidden=false;el.innerHTML=type==='paper'?renderPaper(d):type==='author'?renderAuthor(d):renderInstitution(d);}
document.getElementById('search-form').addEventListener('submit',async e=>{e.preventDefault();const q=document.getElementById('search').value.trim();if(q)renderSearch(await api('/api/dossier/search?q='+encodeURIComponent(q)));});
loadOverview().catch(console.error);
const {entityType,entityId}=document.body.dataset;if(entityType&&entityId)loadDossier(entityType,entityId).catch(err=>{const el=document.getElementById('dossier');el.hidden=false;el.innerHTML=`<p class="warning">${esc(err.message)}</p>`});
