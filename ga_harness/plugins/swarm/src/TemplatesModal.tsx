import { useCallback, useEffect, useState, type ChangeEvent } from 'react';
import { T, confirmDialog, errorText, type PluginAPI } from '@gah/sdk';

type TemplateMember = { name: string; role: string; model?: string | null; effort?: string | null };
type TemplateSummary = {
  id: string;
  name: string;
  description: string;
  exported_at: string;
  boss?: { model?: string | null; effort?: string | null };
  member_count: number;
  members: TemplateMember[];
  thread_count: number;
  schedule_count: number;
  reflection_count: number;
  has_rules: boolean;
  file?: string;
};
type ListResponse = { templates: TemplateSummary[]; templates_dir?: string; export_dir?: string };
type ExportResponse = { ok: boolean; template: { id: string; name: string }; json_text: string };
type PluginExportResponse = { ok: boolean; plugin_dir: string; plugin_name: string };
type ApplyResponse = {
  ok: boolean;
  template_name: string;
  applied: {
    members: number; skipped_members: number; threads: number;
    schedules: number; reflections: number; rules_written: boolean; boss_bound: boolean;
  };
  warnings: string[];
};

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch { /* fallback below */ }
  }
  const el = document.createElement('textarea');
  el.value = text;
  el.style.position = 'fixed';
  el.style.opacity = '0';
  document.body.appendChild(el);
  el.select();
  document.execCommand('copy');
  document.body.removeChild(el);
}

function downloadJson(filename: string, text: string): void {
  const blob = new Blob([text], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function TemplatesModal({
  api,
  sessionId,
  memberCount,
  onClose,
}: {
  api: PluginAPI;
  sessionId: string;
  memberCount: number;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<'library' | 'save' | 'import'>('library');
  const [items, setItems] = useState<TemplateSummary[]>([]);
  const [templatesDir, setTemplatesDir] = useState('');
  const [loading, setLoading] = useState(false);
  const [working, setWorking] = useState(false);
  const [status, setStatus] = useState<{ tone: 'ok' | 'warn' | 'err'; text: string } | null>(null);

  // Apply options
  const [applyThreads, setApplyThreads] = useState(true);
  const [applySchedules, setApplySchedules] = useState(true);
  const [applyReflections, setApplyReflections] = useState(false);
  const [applyBossModel, setApplyBossModel] = useState(false);
  const [overwriteRules, setOverwriteRules] = useState(false);
  const [applyMode, setApplyMode] = useState<'merge' | 'replace'>('merge');

  // Save form
  const [saveName, setSaveName] = useState('');
  const [saveDesc, setSaveDesc] = useState('');
  const [incThreads, setIncThreads] = useState(true);
  const [incSchedules, setIncSchedules] = useState(true);
  const [incReflections, setIncReflections] = useState(true);

  // Import form
  const [importJson, setImportJson] = useState('');
  const [importUrl, setImportUrl] = useState('');

  const loadList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.post<ListResponse>('templates', { action: 'list' });
      setItems(res?.templates || []);
      if (res?.templates_dir) setTemplatesDir(res.templates_dir);
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => { void loadList(); }, [loadList]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const handleSave = async () => {
    if (!saveName.trim()) {
      setStatus({ tone: 'err', text: T('请先填写模板名称', 'Please enter a template name') });
      return;
    }
    setWorking(true); setStatus(null);
    try {
      const res = await api.post<ListResponse & { file?: string }>('templates', {
        action: 'save',
        session_id: sessionId,
        name: saveName.trim(),
        description: saveDesc.trim(),
        include_threads: incThreads,
        include_schedules: incSchedules,
        include_reflections: incReflections,
      });
      setItems(res?.templates || []);
      setStatus({ tone: 'ok', text: T(`已保存模板「${saveName.trim()}」`, `Saved template "${saveName.trim()}"`) });
      setTab('library');
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  const handleExport = async (mode: 'copy' | 'download', tplId?: string) => {
    setWorking(true); setStatus(null);
    try {
      const body: Record<string, unknown> = { action: 'export' };
      if (tplId) body.id = tplId;
      else {
        body.session_id = sessionId;
        body.name = saveName.trim() || `swarm-team-${sessionId.slice(0, 6)}`;
        body.description = saveDesc.trim();
        body.include_threads = incThreads;
        body.include_schedules = incSchedules;
        body.include_reflections = incReflections;
      }
      const res = await api.post<ExportResponse>('templates', body);
      if (mode === 'copy') {
        await copyText(res.json_text);
        setStatus({ tone: 'ok', text: T('已复制分享 JSON 到剪贴板（已去除本机路径与历史消息）', 'Copied portable template JSON to clipboard') });
      } else {
        downloadJson(`${res.template.id}.gah-team.json`, res.json_text);
        setStatus({ tone: 'ok', text: T(`已下载 ${res.template.id}.gah-team.json`, `Downloaded ${res.template.id}.gah-team.json`) });
      }
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  const handleExportPlugin = async (tplId?: string) => {
    setWorking(true); setStatus(null);
    try {
      const body: Record<string, unknown> = { action: 'export_plugin' };
      if (tplId) body.id = tplId;
      else {
        body.session_id = sessionId;
        body.name = saveName.trim() || `swarm-team-${sessionId.slice(0, 6)}`;
        body.description = saveDesc.trim();
        body.include_threads = incThreads;
        body.include_schedules = incSchedules;
        body.include_reflections = incReflections;
      }
      const res = await api.post<PluginExportResponse>('templates', body);
      await copyText(res.plugin_dir).catch(() => {});
      setStatus({
        tone: 'ok',
        text: T(
          `已生成市场插件包（路径已复制）：${res.plugin_dir}。推送到公开 GitHub 仓库并添加 topic "ga-harness-plugin" 即可在插件市场分享。`,
          `Generated plugin package (path copied): ${res.plugin_dir}. Push to a public GitHub repo with topic "ga-harness-plugin" to share in the Plugin Market.`,
        ),
      });
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  const handleApply = async (item: TemplateSummary) => {
    if (applyReflections && item.reflection_count > 0) {
      const ok = await confirmDialog({
        title: T('确认启用模板中的监听脚本？', 'Enable monitor scripts from this template?'),
        message: T(
          `模板「${item.name}」包含 ${item.reflection_count} 个 Python 监听脚本，会在本机执行。请确认模板来源可信。`,
          `Template "${item.name}" contains ${item.reflection_count} Python monitor script(s) that execute on this host. Confirm you trust the source.`,
        ),
      });
      if (!ok) return;
    }
    setWorking(true); setStatus(null);
    try {
      const res = await api.post<ApplyResponse>('templates', {
        action: 'apply',
        session_id: sessionId,
        id: item.id,
        mode: applyMode,
        include_threads: applyThreads,
        include_schedules: applySchedules,
        include_reflections: applyReflections,
        apply_boss_model: applyBossModel,
        overwrite_rules: overwriteRules,
      });
      const a = res.applied;
      const summary = T(
        `已套用「${res.template_name}」：新增/更新员工 ${a.members}（跳过 ${a.skipped_members}）、线程 ${a.threads}、定时 ${a.schedules}、监听 ${a.reflections}${a.boss_bound ? '，已切换老板模型' : ''}`,
        `Applied "${res.template_name}": members ${a.members} (skipped ${a.skipped_members}), threads ${a.threads}, schedules ${a.schedules}, monitors ${a.reflections}${a.boss_bound ? ', boss model updated' : ''}`,
      );
      setStatus({
        tone: res.warnings?.length ? 'warn' : 'ok',
        text: res.warnings?.length ? `${summary}；注意：${res.warnings.join('；')}` : summary,
      });
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  const handleDelete = async (item: TemplateSummary) => {
    const ok = await confirmDialog({
      title: T(`删除模板「${item.name}」？`, `Delete template "${item.name}"?`),
      message: T('只删除模板文件，不会影响已经在运行或已套用的团队会话。', 'Deletes only the saved template file. Existing sessions are untouched.'),
    });
    if (!ok) return;
    setWorking(true); setStatus(null);
    try {
      const res = await api.post<ListResponse>('templates', { action: 'delete', id: item.id });
      setItems(res?.templates || []);
      setStatus({ tone: 'ok', text: T(`已删除模板「${item.name}」`, `Deleted "${item.name}"`) });
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  const handleFilePick = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setImportJson(String(reader.result || ''));
      setImportUrl('');
      setStatus({ tone: 'ok', text: T(`已读取文件：${file.name}，点下方「导入到模板库」完成`, `Loaded ${file.name}; click Import to save`) });
    };
    reader.readAsText(file, 'utf-8');
    e.target.value = '';
  };

  const handleImport = async () => {
    if (!importJson.trim() && !importUrl.trim()) {
      setStatus({ tone: 'err', text: T('请粘贴 JSON、选择文件，或输入 https:// 链接', 'Paste JSON, pick a file, or enter an https:// URL') });
      return;
    }
    setWorking(true); setStatus(null);
    try {
      const body: Record<string, unknown> = { action: 'import' };
      if (importJson.trim()) body.json_text = importJson.trim();
      else body.url = importUrl.trim();
      const res = await api.post<ListResponse & { summary?: TemplateSummary }>('templates', body);
      setItems(res?.templates || []);
      setImportJson('');
      setImportUrl('');
      setTab('library');
      const warn = res?.summary?.reflection_count
        ? T(`（含 ${res.summary.reflection_count} 个监听脚本，套用时默认不勾选执行）`, ` (includes ${res.summary.reflection_count} monitor script(s), unchecked by default on apply)`)
        : '';
      setStatus({ tone: res?.summary?.reflection_count ? 'warn' : 'ok', text: T(`已导入模板「${res?.summary?.name || ''}」${warn}`, `Imported "${res?.summary?.name || ''}"${warn}`) });
    } catch (err) {
      setStatus({ tone: 'err', text: errorText(err) });
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="gah-sw-tpl-backdrop" role="dialog" aria-modal="true" aria-label={T('团队模板与分享', 'Team templates & sharing')} onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="gah-sw-tpl-modal">
        <div className="gah-sw-tpl-head">
          <div>
            <h3>{T('团队模板与分享', 'Team templates & sharing')}</h3>
            <p>{T('保存当前团队到本机模板库、在新会话一键套用，或导出 JSON / 插件市场包分享给别人。', 'Save reusable teams locally, apply to any session in one click, or export JSON / plugin market bundles.')}</p>
          </div>
          <button type="button" className="gah-sw-ctrl-btn" onClick={onClose}>{T('关闭', 'Close')}</button>
        </div>

        <div className="gah-sw-tpl-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={tab === 'library'} className={tab === 'library' ? 'active' : ''} onClick={() => setTab('library')}>
            {T(`已保存模板 (${items.length})`, `Saved (${items.length})`)}
          </button>
          <button type="button" role="tab" aria-selected={tab === 'save'} className={tab === 'save' ? 'active' : ''} onClick={() => setTab('save')}>
            {T('保存当前团队', 'Save current team')}
          </button>
          <button type="button" role="tab" aria-selected={tab === 'import'} className={tab === 'import' ? 'active' : ''} onClick={() => setTab('import')}>
            {T('导入分享', 'Import')}
          </button>
        </div>

        {status ? (
          <div className={`gah-sw-tpl-status tone-${status.tone}`} role="status">{status.text}</div>
        ) : null}

        <div className="gah-sw-tpl-body">
          {tab === 'library' ? (
            <>
              <div className="gah-sw-tpl-opts">
                <span className="gah-sw-tpl-opts-label">{T('套用选项：', 'Apply options:')}</span>
                <label><input type="checkbox" checked={applyThreads} onChange={e => setApplyThreads(e.target.checked)} /> {T('任务线程', 'Threads')}</label>
                <label><input type="checkbox" checked={applySchedules} onChange={e => setApplySchedules(e.target.checked)} /> {T('定时任务', 'Schedules')}</label>
                <label><input type="checkbox" checked={applyReflections} onChange={e => setApplyReflections(e.target.checked)} /> {T('监听脚本(Python)', 'Monitors (Python)')}</label>
                <label><input type="checkbox" checked={applyBossModel} onChange={e => setApplyBossModel(e.target.checked)} /> {T('老板模型', 'Boss model')}</label>
                <label><input type="checkbox" checked={overwriteRules} onChange={e => setOverwriteRules(e.target.checked)} /> {T('覆盖 RULES.md', 'Overwrite RULES.md')}</label>
                <select value={applyMode} onChange={e => setApplyMode(e.target.value === 'replace' ? 'replace' : 'merge')} aria-label={T('同名员工策略', 'Duplicate member mode')}>
                  <option value="merge">{T('同名员工：跳过保留', 'Existing: skip')}</option>
                  <option value="replace">{T('同名员工：覆盖更新', 'Existing: replace')}</option>
                </select>
              </div>
              {loading && !items.length ? <p className="gah-sw-tpl-empty">{T('加载中...', 'Loading...')}</p> : null}
              {!loading && !items.length ? (
                <p className="gah-sw-tpl-empty">{T('还没有保存的团队模板。切到「保存当前团队」或「导入分享」添加第一个。', 'No templates saved yet. Save the current team or import one to get started.')}</p>
              ) : null}
              <div className="gah-sw-tpl-list">
                {items.map(item => (
                  <div key={item.id} className="gah-sw-tpl-card">
                    <div className="gah-sw-tpl-card-top">
                      <div>
                        <strong>{item.name}</strong>
                        <span className="gah-sw-tpl-id">{item.id}</span>
                      </div>
                      <span className="gah-sw-tpl-counts">
                        {T(
                          `${item.member_count} 员工 · ${item.thread_count} 线程 · ${item.schedule_count} 定时 · ${item.reflection_count} 监听`,
                          `${item.member_count} members · ${item.thread_count} threads · ${item.schedule_count} sched · ${item.reflection_count} monitors`,
                        )}
                      </span>
                    </div>
                    {item.description ? <p className="gah-sw-tpl-desc">{item.description}</p> : null}
                    <div className="gah-sw-tpl-members">
                      {item.members.map(m => (
                        <span key={m.name} className="gah-sw-tpl-chip">
                          {m.name} · {m.role}{m.model ? ` (${m.model})` : ''}
                        </span>
                      ))}
                    </div>
                    <div className="gah-sw-tpl-actions">
                      <button type="button" className="gah-sw-ctrl-btn gah-sw-tpl-primary" disabled={working} onClick={() => void handleApply(item)}>
                        {T('套用到当前会话', 'Apply to session')}
                      </button>
                      <button type="button" className="gah-sw-ctrl-btn" disabled={working} onClick={() => void handleExport('copy', item.id)}>
                        {T('复制分享', 'Copy JSON')}
                      </button>
                      <button type="button" className="gah-sw-ctrl-btn" disabled={working} onClick={() => void handleExport('download', item.id)}>
                        {T('下载 .json', 'Download')}
                      </button>
                      <button type="button" className="gah-sw-ctrl-btn" disabled={working} onClick={() => void handleExportPlugin(item.id)}>
                        {T('导出市场包', 'Market bundle')}
                      </button>
                      <button type="button" className="gah-sw-ctrl-btn gah-sw-tpl-danger" disabled={working} onClick={() => void handleDelete(item)}>
                        {T('删除', 'Delete')}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
              {templatesDir ? <p className="gah-sw-tpl-foot">{T(`模板库目录：${templatesDir}`, `Template folder: ${templatesDir}`)}</p> : null}
            </>
          ) : null}

          {tab === 'save' ? (
            <div className="gah-sw-tpl-form">
              <label>
                <span>{T('模板名称', 'Template name')}</span>
                <input type="text" value={saveName} onChange={e => setSaveName(e.target.value)} placeholder={T('例如：五哈混剪六人团队', 'e.g. Variety clip 6-member team')} maxLength={80} />
              </label>
              <label>
                <span>{T('简介（可选）', 'Description (optional)')}</span>
                <textarea rows={2} value={saveDesc} onChange={e => setSaveDesc(e.target.value)} placeholder={T('说明适用场景、分工链条与默认模型', 'Describe workflow and recommended models')} maxLength={400} />
              </label>
              <div className="gah-sw-tpl-opts">
                <label><input type="checkbox" checked={incThreads} onChange={e => setIncThreads(e.target.checked)} /> {T('包含任务线程', 'Include threads')}</label>
                <label><input type="checkbox" checked={incSchedules} onChange={e => setIncSchedules(e.target.checked)} /> {T('包含定时任务', 'Include schedules')}</label>
                <label><input type="checkbox" checked={incReflections} onChange={e => setIncReflections(e.target.checked)} /> {T('包含监听脚本', 'Include monitors')}</label>
              </div>
              <p className="gah-sw-tpl-note">
                {T(
                  '导出与保存时会自动剔除历史消息、运行状态、会话 ID 和个人笔记，并把团队目录路径替换成 {{TEAM_DIR}} 占位符，不含任何 API 密钥。',
                  'Chat history, run state, session IDs, personal notes, and local team paths ({{TEAM_DIR}}) are stripped automatically. No API keys are ever included.',
                )}
              </p>
              <div className="gah-sw-tpl-actions">
                <button type="button" className="gah-sw-ctrl-btn gah-sw-tpl-primary" disabled={working || memberCount === 0} onClick={() => void handleSave()}>
                  {T('保存到模板库', 'Save to library')}
                </button>
                <button type="button" className="gah-sw-ctrl-btn" disabled={working || memberCount === 0} onClick={() => void handleExport('copy')}>
                  {T('复制当前团队 JSON', 'Copy JSON')}
                </button>
                <button type="button" className="gah-sw-ctrl-btn" disabled={working || memberCount === 0} onClick={() => void handleExport('download')}>
                  {T('下载 .json', 'Download .json')}
                </button>
                <button type="button" className="gah-sw-ctrl-btn" disabled={working || memberCount === 0} onClick={() => void handleExportPlugin()}>
                  {T('导出插件市场包', 'Export market bundle')}
                </button>
              </div>
              {memberCount === 0 ? <p className="gah-sw-tpl-note">{T('当前会话还没有员工，无法保存。', 'Hire at least one employee before saving.')}</p> : null}
            </div>
          ) : null}

          {tab === 'import' ? (
            <div className="gah-sw-tpl-form">
              <label>
                <span>{T('方式一：从 GitHub 仓库或 https:// JSON 链接导入', 'Option 1: Import from GitHub repo or https:// JSON URL')}</span>
                <input type="url" value={importUrl} onChange={e => setImportUrl(e.target.value)} placeholder="https://github.com/owner/repo" />
              </label>
              <label>
                <span>{T('方式二：粘贴分享 JSON 或上传 .json 文件', 'Option 2: Paste JSON or upload a .json file')}</span>
                <div className="gah-sw-tpl-upload-row">
                  <input type="file" accept=".json,application/json" onChange={handleFilePick} />
                </div>
                <textarea rows={7} value={importJson} onChange={e => setImportJson(e.target.value)} placeholder='{"format":"gah-swarm-template","version":1,...}' />
              </label>
              <p className="gah-sw-tpl-note">
                {T(
                  '和「插件市场」配合方式：点「导出市场包」会生成包含 plugin.toml、main.py、team-template.json 和 README.md 的目录；推送到公开 GitHub 仓库并加上 topic "ga-harness-plugin"，别人就能在「设置 → 插件市场」一键安装（启用后模板会自动同步进这里）。',
                  'Plugin Market tip: "Market bundle" generates plugin.toml, main.py, team-template.json, and README.md. Push to a public GitHub repo with topic "ga-harness-plugin" to share via Settings → Plugin Market.',
                )}
              </p>
              <div className="gah-sw-tpl-actions">
                <button type="button" className="gah-sw-ctrl-btn gah-sw-tpl-primary" disabled={working} onClick={() => void handleImport()}>
                  {T('导入到模板库', 'Import to library')}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
