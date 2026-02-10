/**
 * Compact Cloudflare verification status widget.
 */

import { useCallback, useEffect, useState } from "react";
import { getCfStatus, triggerCfVerify, type CfStatus } from "../api/client";

export function CfVerification() {
  const [cf, setCf] = useState<CfStatus | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    try { setCf(await getCfStatus()); } catch { /* backend not ready */ }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, [refresh]);

  const handleVerify = async () => {
    setLoading(true);
    try {
      setCf(await triggerCfVerify());
      const poll = setInterval(async () => {
        const s = await getCfStatus();
        setCf(s);
        if (s.status === "ready" || s.status === "error") {
          clearInterval(poll);
          setLoading(false);
        }
      }, 2000);
      setTimeout(() => { clearInterval(poll); setLoading(false); }, 130000);
    } catch { setLoading(false); }
  };

  const valid = cf?.has_valid_session;
  const waiting = cf?.status === "waiting" || loading;

  return (
    <div className="bg-white rounded-lg shadow p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={`w-2 h-2 rounded-full ${valid ? "bg-green-500" : waiting ? "bg-yellow-500 animate-pulse" : "bg-gray-300"}`} />
          <span className="text-xs font-medium text-gray-700">ACM 下载</span>
        </div>
        {valid ? (
          <span className="text-[10px] text-green-600 bg-green-50 px-2 py-0.5 rounded">已验证 ✓</span>
        ) : waiting ? (
          <span className="text-[10px] text-yellow-600 flex items-center gap-1">
            <span className="w-3 h-3 border-2 border-yellow-300 border-t-yellow-600 rounded-full animate-spin" />
            等待验证
          </span>
        ) : (
          <button onClick={handleVerify} disabled={loading}
            className="text-[10px] bg-blue-500 hover:bg-blue-600 text-white px-2.5 py-1 rounded transition-colors disabled:opacity-50">
            验证下载权限
          </button>
        )}
      </div>
      {cf?.message && <p className="text-[10px] text-gray-400 mt-1.5">{cf.message}</p>}
      {!valid && !waiting && (
        <p className="text-[10px] text-gray-400 mt-1.5">下载 ACM 论文需先完成一次浏览器验证</p>
      )}
    </div>
  );
}
