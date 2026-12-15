const issueEsc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));

document.getElementById('issue-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const payload = Object.fromEntries(new FormData(form).entries());
  const out = document.getElementById('issue-result');
  out.hidden = false;
  try {
    const response = await fetch('/api/report-issue', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    if (!response.ok) {
      out.innerHTML = `<h2>Not saved</h2><ul>${(body.errors || [body.error]).map(e => `<li>${issueEsc(e)}</li>`).join('')}</ul>`;
      return;
    }
    out.innerHTML = `<h2>Saved locally</h2><p>Report <strong>${issueEsc(body.report_id)}</strong> is pending maintainer review. It was not sent to any external service.</p><pre>${issueEsc(JSON.stringify(body, null, 2))}</pre>`;
    form.reset();
  } catch (err) {
    out.innerHTML = `<p class="warning">${issueEsc(err.message)}</p>`;
  }
});
