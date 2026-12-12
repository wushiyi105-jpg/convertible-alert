(function (global) {
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
  const pct = (value) => (Number(value) * 100).toFixed(2) + '%';

  async function api(path, body, options) {
    const config = Object.assign({method: 'GET'}, options || {});
    if (body !== undefined) {
      config.method = config.method === 'GET' ? 'POST' : config.method;
      config.headers = {'Content-Type': 'application/json'};
      config.body = JSON.stringify(body);
    }
    const response = await fetch(path, config);
    let data = null;
    try { data = await response.json(); } catch (e) { data = {detail: '响应不是 JSON'}; }
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    return data;
  }

  function bondTable(hard) {
    const bond = hard.bond;
    return `<table class="stack"><tbody>
      <tr><td data-label="发行人">${esc(hard.issuer)}</td>
          <td data-label="转债">${esc(bond.code)} ${esc(bond.name)}</td></tr>
      <tr><td data-label="数据截止">${esc(hard.as_of)}</td>
          <td data-label="到期日">${esc(bond.maturity_date)}（剩余 ${esc(bond.remaining_days)} 天）</td></tr>
      <tr><td data-label="存量规模">${Number(bond.outstanding_yi).toFixed(2)} 亿元</td>
          <td data-label="转股价 / 正股价">${Number(bond.conversion_price).toFixed(2)} / ${Number(bond.stock_price).toFixed(2)} 元</td></tr>
      <tr><td data-label="股价/转股价">${pct(bond.price_ratio)}</td>
          <td data-label="关注点">${hard.focus_points.map((p) => esc(p.label)).join('、')}</td></tr>
    </tbody></table>`;
  }

  function eventsTable(hard) {
    const rows = hard.events.map((event) => `<tr>
      <td data-label="事件"><strong>${esc(event.label)}</strong></td>
      <td data-label="状态"><span class="pill ${event.status === 'triggered' ? 'warn' : 'ok'}">${esc(event.status_label)}</span></td>
      <td data-label="规则与观测">${esc(event.rule)}<br><span class="meta">${esc(event.display)}</span></td>
    </tr>`).join('');
    return `<table class="stack"><thead><tr><th>事件</th><th>状态</th><th>规则与观测</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  }

  function clausesTable(hard) {
    const rows = hard.clauses.map((clause) => `<tr>
      <td data-label="条款"><code>${esc(clause.clause_id)}</code></td>
      <td data-label="标题">${esc(clause.title)}</td>
      <td data-label="要素">${esc(clause.elements.join('、') || '通用兜底')}</td>
      <td data-label="来源">${esc(clause.source_id)}</td>
    </tr>`).join('');
    return `<table class="stack"><thead><tr><th>条款</th><th>标题</th><th>要素</th><th>来源</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  }

  function issueCard(item, index) {
    let body = '';
    if (item.kind === 'mapping') {
      const clauses = (item.clause_details || []).map((clause) => `<div class="clause">
        <div class="title">${esc(clause.clause_id)} · ${esc(clause.title)}</div>
        <div>${esc(clause.text)}</div></div>`).join('');
      body = `<p><strong>映射质量：</strong>${esc(item.mapping_quality)}</p>${clauses}`;
    } else if (item.kind === 'gap') {
      body = `<p><strong>缺口要素：</strong>${esc((item.missing_element_labels || []).join('、'))}</p>`;
    } else {
      body = `<p><strong>涉及条款：</strong>${esc(item.affected_clause_id || '见候选事项')}<br>
        <strong>待核实要素：</strong>${esc((item.missing_element_labels || []).join('、'))}</p>`;
    }
    const evidence = (item.evidence || []).map((e) => `<li><code>${esc(e.ref)}</code>
      ${esc(e.label)}：${esc(e.display)}（${esc(e.source_name)} / ${esc(e.source_version)}）</li>`).join('');
    return `<article class="issue">
      <div class="issue-head">
        <div><h3>${index + 1}. ${esc(item.title)}</h3>
          <div class="meta">${esc(item.issue_id)} · ${esc(item.event_label)} · ${esc(item.focus_label)}</div></div>
        <span class="pill ${item.priority >= 4 ? 'warn' : ''}">优先级 ${item.priority}/5</span>
      </div>
      ${body}
      <p><strong>模型判断：</strong>${esc(item.judgement)}</p>
      <p><strong>需核实：</strong>${esc(item.verification_note)}</p>
      <p><strong>建议动作：</strong>${esc(item.action)}</p>
      <ul class="evidence">${evidence}</ul>
    </article>`;
  }

  function warningBlock(warning) {
    if (!warning) return '';
    return `<h2>预警摘要</h2>
      <p>${esc(warning.summary)}</p>
      <span class="pill ok">已选择 ${warning.selected_count} / ${warning.issue_count} 项</span>
      <span class="pill">映射 ${warning.mapping_count}</span>
      <span class="pill">待补/风险 ${warning.non_mapping_count}</span>
      <h2>按优先级排序的预警事项</h2>
      ${warning.items.map(issueCard).join('')}
      ${warning.deferred_issues && warning.deferred_issues.length ? `<h2>模型未选择的候选事项</h2>
        <p>${warning.deferred_issues.map((id) => `<span class="pill">${esc(id)}</span>`).join('')}</p>` : ''}`;
  }

  function traceBlock(plan) {
    if (!plan) return '';
    const steps = plan.trace.map((step) => {
      if (step.action === 'tool') {
        return `<div class="step"><strong>第 ${step.step} 步 · 工具 ${esc(step.tool)}</strong>
          ${step.ok ? '<span class="pill ok">成功</span>' : '<span class="pill bad">失败</span>'}
          <div class="meta">${esc(step.reason)}</div>
          ${step.ok ? `<div class="meta">观测 SHA：<code>${esc(step.observation_sha256)}</code></div>` : `<div class="meta">${esc(step.error)}</div>`}
        </div>`;
      }
      return `<div class="step"><strong>第 ${step.step} 步 · 输出预警单</strong>
        <span class="pill ok">${esc(step.selected_count)} 项</span>
        <div class="meta">输出 SHA：<code>${esc(step.output_sha256)}</code></div></div>`;
    }).join('');
    return `<h2>规划轨迹</h2>
      <p>协议 ${esc(plan.protocol || 'tool-then-final')} · 工具版本 ${esc(plan.tool_version)} ·
         步数 ${esc(plan.step_count)} / 上限 ${esc(plan.tool_step_limit)}</p>
      <div class="trace">${steps}</div>`;
  }

  function detailView(document) {
    const hard = document.hard_facts;
    return `<p><span class="meta">案例 ${esc(document.case_id)} · 状态 ${esc(document.status)} ·
      模型 ${esc(document.model_run.model)} · run ${esc(document.model_run.run_id)}</span></p>
      <h2>转债硬事实</h2>${bondTable(hard)}
      <h2>触发事件</h2>${eventsTable(hard)}
      <h2>公告条款</h2>${clausesTable(hard)}
      ${warningBlock(document.warning)}
      ${traceBlock(document.plan)}`;
  }

  async function confirm(current) {
    const saved = await api('/api/confirm', {review: current});
    return saved;
  }

  global.CA = {esc, pct, api, bondTable, eventsTable, clausesTable, warningBlock,
    traceBlock, detailView, confirm};
})(window);
