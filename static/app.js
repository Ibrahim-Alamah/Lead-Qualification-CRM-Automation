/**
 * LeadIQ AI - Frontend Interactive Controller
 */

document.addEventListener('DOMContentLoaded', () => {
  // Elements
  const form = document.getElementById('qualify-form');
  const messageInput = document.getElementById('lead-message');
  const channelSelect = document.getElementById('channel-select');
  const submitBtn = document.getElementById('submit-btn');
  const clearBtn = document.getElementById('clear-btn');
  const charCounter = document.getElementById('char-counter');
  const presetsContainer = document.getElementById('presets-container');

  const emptyState = document.getElementById('empty-state');
  const resultsContent = document.getElementById('results-content');
  const providerLabel = document.getElementById('active-provider-label');

  // Result display fields
  const resScore = document.getElementById('res-score');
  const resPriority = document.getElementById('res-priority');
  const resIntent = document.getElementById('res-intent');
  const resRationale = document.getElementById('res-rationale');
  const resExecMeta = document.getElementById('res-exec-meta');
  const resSummary = document.getElementById('res-summary');
  
  const bantBudget = document.getElementById('bant-budget');
  const bantAuthority = document.getElementById('bant-authority');
  const bantNeed = document.getElementById('bant-need');
  const bantTimeline = document.getElementById('bant-timeline');

  const detName = document.getElementById('det-name');
  const detCompany = document.getElementById('det-company');
  const detEmail = document.getElementById('det-email');
  const detPhone = document.getElementById('det-phone');
  const detService = document.getElementById('det-service');
  const detBudget = document.getElementById('det-budget');

  const resReply = document.getElementById('res-reply');
  const resJson = document.getElementById('res-json');

  const copyReplyBtn = document.getElementById('copy-reply-btn');
  const copyJsonBtn = document.getElementById('copy-json-btn');
  const syncCrmBtn = document.getElementById('sync-crm-btn');
  const crmTargetSelect = document.getElementById('crm-target-select');
  const crmSyncStatus = document.getElementById('crm-sync-status');

  let currentLeadResult = null;
  let sampleLeads = [];

  // 1. Initial Health & Diagnostics Fetch
  async function checkHealth() {
    try {
      const res = await fetch('/api/health');
      if (res.ok) {
        const data = await res.json();
        const prov = data.engine?.active_provider_name || 'Active';
        const keys = data.engine?.total_gemini_keys || 0;
        providerLabel.textContent = `${prov} (${keys} key${keys === 1 ? '' : 's'})`;
      } else {
        providerLabel.textContent = 'API Ready';
      }
    } catch (err) {
      providerLabel.textContent = 'Offline / Standalone';
    }
  }

  // 2. Fetch Sample Leads
  async function loadPresets() {
    try {
      const res = await fetch('/api/samples');
      if (res.ok) {
        sampleLeads = await res.json();
        renderPresets();
      }
    } catch (e) {
      console.error('Failed to load samples:', e);
      presetsContainer.innerHTML = '<span style="color:#64748b;font-size:0.8rem;">Presets unavailable</span>';
    }
  }

  function renderPresets() {
    presetsContainer.innerHTML = '';
    sampleLeads.forEach((sample, idx) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'preset-chip';
      
      let icon = '⚡';
      if (sample.expected_priority === 'High') icon = '🔥';
      if (sample.category === 'Partnership') icon = '🤝';
      if (sample.category === 'Technical Support') icon = '🛠️';
      if (sample.category.includes('Spam')) icon = '❌';

      chip.innerHTML = `${icon} <span>${sample.title}</span>`;
      chip.addEventListener('click', () => selectPreset(sample, chip));
      presetsContainer.appendChild(chip);
    });
  }

  function selectPreset(sample, chipElement) {
    document.querySelectorAll('.preset-chip').forEach(c => c.classList.remove('active'));
    chipElement.classList.add('active');

    messageInput.value = sample.message;
    if (sample.channel) {
      channelSelect.value = sample.channel;
    }
    updateCharCount();
  }

  // 3. Char Count
  function updateCharCount() {
    charCounter.textContent = `${messageInput.value.length} chars`;
  }
  messageInput.addEventListener('input', updateCharCount);

  // 4. Form Submission
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const message = messageInput.value.trim();
    if (!message) return;

    // Loading State
    setLoading(true);
    crmSyncStatus.style.display = 'none';

    try {
      const response = await fetch('/api/qualify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: message,
          channel: channelSelect.value
        })
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || 'Failed to qualify lead');
      }

      currentLeadResult = await response.json();
      displayResults(currentLeadResult);

    } catch (err) {
      alert(`Qualification error: ${err.message}`);
    } finally {
      setLoading(false);
    }
  });

  function setLoading(isLoading) {
    submitBtn.disabled = isLoading;
    const btnText = submitBtn.querySelector('.btn-text');
    const spinner = submitBtn.querySelector('.btn-spinner');
    if (isLoading) {
      btnText.style.display = 'none';
      spinner.style.display = 'inline-block';
    } else {
      btnText.style.display = 'flex';
      spinner.style.display = 'none';
    }
  }

  // 5. Display Results
  function displayResults(data) {
    emptyState.style.display = 'none';
    resultsContent.style.display = 'flex';

    // Animate score counter
    animateNumber(resScore, 0, data.lead_score, 800);

    // Priority badge
    resPriority.textContent = data.priority.toUpperCase();
    resPriority.className = 'priority-badge';
    if (data.priority === 'High') resPriority.classList.add('priority-high');
    else if (data.priority === 'Medium') resPriority.classList.add('priority-medium');
    else resPriority.classList.add('priority-low');

    // Intent & Rationale
    resIntent.textContent = data.intent_category;
    resRationale.textContent = data.scoring_rationale;

    // Execution meta
    const timeMs = data.processing_time_ms ? `${data.processing_time_ms}ms` : 'Instant';
    resExecMeta.innerHTML = `<span>Provider: ${data.ai_provider}</span> • <span>${timeMs}</span>`;

    // Summary
    resSummary.textContent = data.summary;

    // BANT
    const bant = data.bant_breakdown || {};
    bantBudget.textContent = bant.budget_fit || 'Unknown';
    bantAuthority.textContent = bant.authority_fit || 'Unknown';
    bantNeed.textContent = bant.need_clarity || 'Moderate';
    bantTimeline.textContent = bant.timeline_urgency || 'Exploratory';

    // Extracted Details
    const ext = data.extracted_details || {};
    detName.textContent = ext.name || 'Not detected';
    detCompany.textContent = ext.company || 'Not detected';
    detEmail.textContent = ext.email || 'Not provided';
    detPhone.textContent = ext.phone || 'Not provided';
    detService.textContent = ext.service_requested || 'General Inquiry';
    detBudget.textContent = ext.budget_range || 'Not specified';

    // Reply draft
    resReply.textContent = data.suggested_reply;

    // JSON Viewer
    resJson.textContent = JSON.stringify(data, null, 2);
  }

  function animateNumber(element, start, end, duration) {
    let startTimestamp = null;
    const step = (timestamp) => {
      if (!startTimestamp) startTimestamp = timestamp;
      const progress = Math.min((timestamp - startTimestamp) / duration, 1);
      element.textContent = Math.floor(progress * (end - start) + start);
      if (progress < 1) {
        window.requestAnimationFrame(step);
      } else {
        element.textContent = end;
      }
    };
    window.requestAnimationFrame(step);
  }

  // 6. Copy Buttons
  copyReplyBtn.addEventListener('click', async () => {
    if (!currentLeadResult?.suggested_reply) return;
    await navigator.clipboard.writeText(currentLeadResult.suggested_reply);
    const span = copyReplyBtn.querySelector('span');
    const original = span.textContent;
    span.textContent = 'Copied!';
    setTimeout(() => { span.textContent = original; }, 2000);
  });

  copyJsonBtn.addEventListener('click', async () => {
    if (!currentLeadResult) return;
    await navigator.clipboard.writeText(JSON.stringify(currentLeadResult, null, 2));
    copyJsonBtn.textContent = 'Copied JSON!';
    setTimeout(() => { copyJsonBtn.textContent = 'Copy JSON'; }, 2000);
  });

  // 7. CRM Sync Simulation
  syncCrmBtn.addEventListener('click', async () => {
    if (!currentLeadResult) return;
    const target = crmTargetSelect.value;
    syncCrmBtn.disabled = true;
    syncCrmBtn.textContent = 'Syncing...';

    try {
      const res = await fetch('/api/crm/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lead_result: currentLeadResult,
          crm_destination: target
        })
      });

      if (!res.ok) throw new Error('Sync failed');
      const syncData = await res.json();

      crmSyncStatus.style.display = 'block';
      crmSyncStatus.innerHTML = `
        <strong>⚡ Successfully Synced to ${syncData.target_crm}!</strong><br>
        • Contact ID: <code>${syncData.crm_contact_id}</code>
        ${syncData.crm_deal_id ? `• Deal ID: <code>${syncData.crm_deal_id}</code>` : ''}<br>
        <span style="font-size:0.75rem;opacity:0.8;">Timestamp: ${syncData.synced_at}</span>
      `;
    } catch (e) {
      alert(`CRM Sync Error: ${e.message}`);
    } finally {
      syncCrmBtn.disabled = false;
      syncCrmBtn.textContent = 'Simulate CRM Sync';
    }
  });

  // 8. Clear Button
  clearBtn.addEventListener('click', () => {
    messageInput.value = '';
    updateCharCount();
    document.querySelectorAll('.preset-chip').forEach(c => c.classList.remove('active'));
    emptyState.style.display = 'block';
    resultsContent.style.display = 'none';
    currentLeadResult = null;
  });

  // Init
  checkHealth();
  loadPresets();
});
