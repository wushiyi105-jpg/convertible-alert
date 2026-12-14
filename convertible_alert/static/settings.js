(function () {
  const message = document.getElementById('message');
  const fields = {
    configured: document.getElementById('s-configured'),
    base: document.getElementById('s-base'),
    model: document.getElementById('s-model'),
    key: document.getElementById('s-key'),
    updated: document.getElementById('s-updated'),
    env: document.getElementById('s-env'),
  };
  function note(text, kind) {
    message.className = 'notice' + (kind ? ' ' + kind : '');
    message.textContent = text;
  }
  function render(view) {
    const effective = view.effective_configured || view.configured;
    fields.configured.textContent = effective
      ? (view.configured ? '已保存（应用数据库）' : '外部环境已配置')
      : '未配置';
    const sourceLabel = { env: '（外部环境）', app: '（应用数据库）', mixed: '（混合来源）' };
    fields.base.textContent = (view.effective_base_url || view.base_url || '—')
      + (view.base_url_source === 'env' ? sourceLabel.env : '');
    fields.model.textContent = (view.effective_model || view.model || '—')
      + (view.model_source === 'env' ? sourceLabel.env : '');
    if (view.key_source === 'env') {
      fields.key.textContent = (view.effective_key_mask || '环境 Key') + '（外部环境）';
    } else {
      fields.key.textContent = view.key_mask || '未保存 Key';
    }
    fields.updated.textContent = view.updated_at || '—';
    const envNames = (view.env_fields || []).join('、');
    fields.env.textContent = envNames
      ? `环境优先：${envNames}（每次调用实时读取）`
      : (effective ? '应用数据库设置（每次调用实时读取）' : '未配置');
    document.getElementById('base-url').value = view.base_url || '';
    document.getElementById('model').value = view.model || '';
  }
  async function load() {
    try { render(await CA.api('/api/settings')); note('已读取当前设置。'); }
    catch (error) { note('读取失败：' + error.message, 'error'); }
  }
  document.getElementById('save').addEventListener('click', async () => {
    try {
      const view = await CA.api('/api/settings', {
        base_url: document.getElementById('base-url').value,
        model: document.getElementById('model').value,
        api_key: document.getElementById('api-key').value,
      });
      document.getElementById('api-key').value = '';
      render(view);
      note('已保存；Key 只显示末四位掩码。', 'ok');
    } catch (error) { note('保存失败：' + error.message, 'error'); }
  });
  document.getElementById('probe').addEventListener('click', async () => {
    note('正在探测模型端点…');
    try {
      const result = await CA.api('/api/settings/probe', {});
      note(result.ok ? `连接正常：${result.model} @ ${result.host}` :
        `探测失败：${result.reason}`, result.ok ? 'ok' : 'error');
    } catch (error) { note('探测失败：' + error.message, 'error'); }
  });
  document.getElementById('clear').addEventListener('click', async () => {
    try {
      render(await CA.api('/api/settings/clear', {}));
      note('已清除 Key；地址与模型名保留。', 'ok');
    } catch (error) { note('清除失败：' + error.message, 'error'); }
  });
  load();
})();
