/**
 * Settings page — configure API keys and service URLs.
 */

import { useCallback, useEffect, useState } from "react";
import { getSettings, updateSettings, type AppSettings } from "../api/client";

type Toast = { type: "ok" | "err"; text: string };

export function SettingsPage() {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);

  const [apiKey, setApiKey] = useState("");
  const [apiUrl, setApiUrl] = useState("");

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  const fetchSettings = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getSettings();
      setSettings(data);
      setApiUrl(data.deepseek_api_url);
      setApiKey("");
    } catch {
      setToast({ type: "err", text: "加载设置失败" });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSettings();
  }, [fetchSettings]);

  const handleSave = async () => {
    setSaving(true);
    setToast(null);
    try {
      const payload: Record<string, string> = {};
      if (apiKey) payload.deepseek_api_key = apiKey;
      if (apiUrl !== settings?.deepseek_api_url) payload.deepseek_api_url = apiUrl;

      if (Object.keys(payload).length === 0) {
        setToast({ type: "err", text: "没有需要保存的更改" });
        setSaving(false);
        return;
      }

      const result = await updateSettings(payload);
      if (result.ok) {
        setToast({ type: "ok", text: result.has_brain ? "保存成功，LLM 服务已启用 ✨" : "已保存，但 API Key 为空，LLM 未启用" });
        setApiKey("");
        await fetchSettings();
      }
    } catch (err) {
      setToast({ type: "err", text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-12">
        <span className="w-4 h-4 border-2 border-blue-200 border-t-blue-600 rounded-full animate-spin" />
        <span className="text-xs text-gray-400">加载设置...</span>
      </div>
    );
  }

  return (
    <div className="max-w-lg space-y-4">
      {toast && (
        <div className={`fixed top-14 right-4 z-50 px-4 py-2.5 rounded-lg shadow-lg text-xs font-medium animate-slide-in ${
          toast.type === "ok" ? "bg-green-500 text-white" : "bg-red-500 text-white"
        }`}>
          {toast.type === "ok" ? "✅ " : "❌ "}{toast.text}
        </div>
      )}

      {/* LLM status */}
      <div className={`flex items-center gap-2 px-3 py-2 rounded-lg text-xs ${
        settings?.has_brain
          ? "bg-green-50 text-green-700"
          : "bg-yellow-50 text-yellow-700"
      }`}>
        <span className={`w-2 h-2 rounded-full ${settings?.has_brain ? "bg-green-500" : "bg-yellow-500"}`} />
        {settings?.has_brain
          ? `LLM 已启用 (${settings.deepseek_api_key_masked})`
          : "LLM 未启用 — 请配置 API Key 以使用 AI 分析功能"}
      </div>

      {/* DeepSeek API Key */}
      <div className="bg-white rounded-lg border p-4 space-y-3">
        <h3 className="text-sm font-semibold text-gray-800">🤖 DeepSeek API</h3>

        <div className="space-y-1.5">
          <label className="text-xs text-gray-600 font-medium">API Key</label>
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder={settings?.deepseek_api_key_set ? "已配置，留空则不修改" : "输入 DeepSeek API Key"}
            className="w-full px-3 py-2 text-xs border rounded-lg focus:ring-1 focus:ring-blue-300 focus:border-blue-300 outline-none"
          />
          <p className="text-[10px] text-gray-400">
            从 <a href="https://platform.deepseek.com/api_keys" target="_blank" rel="noopener noreferrer" className="text-blue-500 underline">platform.deepseek.com</a> 获取 API Key
          </p>
        </div>

        <div className="space-y-1.5">
          <label className="text-xs text-gray-600 font-medium">API URL</label>
          <input
            type="text"
            value={apiUrl}
            onChange={(e) => setApiUrl(e.target.value)}
            placeholder="https://api.deepseek.com"
            className="w-full px-3 py-2 text-xs border rounded-lg focus:ring-1 focus:ring-blue-300 focus:border-blue-300 outline-none font-mono"
          />
          <p className="text-[10px] text-gray-400">默认为官方地址，如使用代理可修改</p>
        </div>

        <button
          onClick={handleSave}
          disabled={saving}
          className={`w-full py-2 text-xs font-medium rounded-lg transition-all ${
            saving
              ? "bg-blue-300 text-white cursor-wait"
              : "bg-blue-500 text-white hover:bg-blue-600 shadow-sm"
          }`}
        >
          {saving ? (
            <span className="flex items-center justify-center gap-1.5">
              <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
              保存中...
            </span>
          ) : "保存设置"}
        </button>
      </div>

      {/* Info */}
      <div className="bg-gray-50 rounded-lg p-3 text-[11px] text-gray-500 space-y-1">
        <p>💡 设置保存在后端 <code className="bg-gray-200 px-1 rounded">backend/data/settings.json</code>，重启后仍然有效。</p>
        <p>💡 也可以通过环境变量 <code className="bg-gray-200 px-1 rounded">DEEPSEEK_API_KEY</code> 配置（环境变量优先）。</p>
      </div>
    </div>
  );
}
