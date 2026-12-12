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
    fields.configured.textContent = view.configured ? '已保存' : '未保存';
    fields.base.textContent = view.base_url || '—';
    fields.model.textContent = view.model || '—';
    fields.key.textContent = view.key_mask || '未保存 Key';
    fields.updated.textContent = view.updated_at || '—';
    fields.env.textContent = view.env_ready ? 'LLM_* 已注入' : '尚未注入进程环境';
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
