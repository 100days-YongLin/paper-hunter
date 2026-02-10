/**
 * Compact task submission form.
 */

import { useState } from "react";
import { createTask } from "../api/client";
import type { CreateTaskRequest } from "../types";

const CONFERENCES = [
  { key: "chi", name: "CHI", pattern: "conf/chi/chi{year}" },
  { key: "uist", name: "UIST", pattern: "conf/uist/uist{year}" },
  { key: "cscw", name: "CSCW", pattern: "conf/cscw/cscw{year}" },
  { key: "ubicomp", name: "UbiComp", pattern: "conf/ubicomp/ubicomp{year}" },
  { key: "iui", name: "IUI", pattern: "conf/iui/iui{year}" },
  { key: "dis", name: "DIS", pattern: "conf/dis/dis{year}" },
  { key: "mobilehci", name: "MobileHCI", pattern: "conf/mhci/mhci{year}" },
  { key: "icml", name: "ICML", pattern: "conf/icml/icml{year}" },
  { key: "nips", name: "NeurIPS", pattern: "conf/nips/neurips{year}" },
  { key: "iclr", name: "ICLR", pattern: "conf/iclr/iclr{year}" },
  { key: "acl", name: "ACL", pattern: "conf/acl/acl{year}" },
  { key: "emnlp", name: "EMNLP", pattern: "conf/emnlp/emnlp{year}" },
  { key: "cvpr", name: "CVPR", pattern: "conf/cvpr/cvpr{year}" },
  { key: "iccv", name: "ICCV", pattern: "conf/iccv/iccv{year}" },
  { key: "aaai", name: "AAAI", pattern: "conf/aaai/aaai{year}" },
  { key: "ijcai", name: "IJCAI", pattern: "conf/ijcai/ijcai{year}" },
];

const NOW = new Date().getFullYear();
const YEARS = Array.from({ length: 10 }, (_, i) => NOW - i);

export interface TaskFormProps {
  onTaskCreated?: () => void;
}

export function TaskForm({ onTaskCreated }: TaskFormProps) {
  const [selected, setSelected] = useState<string[]>([]);
  const [yearStart, setYearStart] = useState(NOW);
  const [yearEnd, setYearEnd] = useState(NOW);
  const [customKey, setCustomKey] = useState("");
  const [keywords, setKeywords] = useState("");
  const [topic, setTopic] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const toggle = (key: string) =>
    setSelected((p) => (p.includes(key) ? p.filter((k) => k !== key) : [...p, key]));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    setSubmitting(true);

    const kws = keywords.split(",").map((k) => k.trim()).filter(Boolean);

    try {
      const venueKeys: string[] = [];
      if (customKey.trim()) {
        venueKeys.push(customKey.trim());
      } else {
        const y0 = Math.min(yearStart, yearEnd);
        const y1 = Math.max(yearStart, yearEnd);
        for (const ck of selected) {
          const conf = CONFERENCES.find((c) => c.key === ck);
          if (conf) for (let y = y0; y <= y1; y++) venueKeys.push(conf.pattern.replace("{year}", String(y)));
        }
      }

      if (!venueKeys.length) {
        setMsg({ ok: false, text: "请选择会议或输入自定义 Key" });
        setSubmitting(false);
        return;
      }

      for (const vk of venueKeys) {
        const req: CreateTaskRequest = {
          venue_key: vk,
          keywords: kws.length ? kws : undefined,
          research_topic: topic.trim() || undefined,
        };
        await createTask(req);
      }

      setMsg({ ok: true, text: `已提交 ${venueKeys.length} 个抓取任务` });
      setSelected([]);
      setCustomKey("");
      onTaskCreated?.();
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : "提交失败" });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="bg-white rounded-lg shadow p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-gray-800">新建抓取任务</h3>
        {msg && (
          <span className={`text-xs px-2 py-0.5 rounded ${msg.ok ? "bg-green-50 text-green-700" : "bg-red-50 text-red-700"}`}>
            {msg.text}
          </span>
        )}
      </div>

      {/* Conference chips */}
      <div>
        <div className="text-xs text-gray-500 mb-1.5">选择会议</div>
        <div className="flex flex-wrap gap-1.5">
          {CONFERENCES.map((c) => (
            <button
              key={c.key}
              type="button"
              onClick={() => toggle(c.key)}
              className={`px-2.5 py-1 rounded-full text-xs font-medium transition-all ${
                selected.includes(c.key)
                  ? "bg-blue-500 text-white shadow-sm"
                  : "bg-gray-100 text-gray-600 hover:bg-gray-200"
              }`}
            >
              {c.name}
            </button>
          ))}
        </div>
      </div>

      {/* Year range + custom key in one row */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <div className="text-xs text-gray-500 mb-1">年份范围</div>
          <div className="flex items-center gap-1.5">
            <select value={yearStart} onChange={(e) => setYearStart(+e.target.value)}
              className="flex-1 border rounded px-2 py-1.5 text-xs">
              {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
            <span className="text-gray-400 text-xs">→</span>
            <select value={yearEnd} onChange={(e) => setYearEnd(+e.target.value)}
              className="flex-1 border rounded px-2 py-1.5 text-xs">
              {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </div>
        </div>
        <div>
          <div className="text-xs text-gray-500 mb-1">自定义 Key（可选，覆盖上方选择）</div>
          <input type="text" value={customKey} onChange={(e) => setCustomKey(e.target.value)}
            placeholder="conf/chi/chi2024"
            className="w-full border rounded px-2 py-1.5 text-xs" />
        </div>
      </div>

      {/* Keywords + topic in one row */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <div className="text-xs text-gray-500 mb-1">关键词过滤（逗号分隔，可选）</div>
          <input type="text" value={keywords} onChange={(e) => setKeywords(e.target.value)}
            placeholder="LLM, HCI, user study"
            className="w-full border rounded px-2 py-1.5 text-xs" />
        </div>
        <div>
          <div className="text-xs text-gray-500 mb-1">研究方向（可选，用于 AI 评分）</div>
          <input type="text" value={topic} onChange={(e) => setTopic(e.target.value)}
            placeholder="大语言模型在人机交互中的应用"
            className="w-full border rounded px-2 py-1.5 text-xs" />
        </div>
      </div>

      <button type="submit" disabled={submitting}
        className="w-full bg-blue-600 text-white py-2 rounded text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center justify-center gap-2">
        {submitting && <span className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />}
        {submitting ? "提交中..." : "开始抓取"}
      </button>
    </form>
  );
}
