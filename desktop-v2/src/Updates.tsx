import { useEffect, useRef, useState } from "react";
import { getVersion } from "@tauri-apps/api/app";
import { invoke } from "@tauri-apps/api/core";
import { check, type Update } from "@tauri-apps/plugin-updater";

function size(bytes: number) {
  return (bytes / 1048576).toFixed(1) + " MB";
}

export default function Updates({ visible, busy }: { visible: boolean; busy: boolean }) {
  const [version, setVersion] = useState("");
  const [automatic, setAutomatic] = useState(() => localStorage.getItem("update.auto") !== "off");
  const [update, setUpdate] = useState<Update | null>(null);
  const [message, setMessage] = useState("");
  const [checking, setChecking] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [progress, setProgress] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const started = useRef(false);

  async function inspect(manual: boolean) {
    if (started.current) return;
    started.current = true;
    setChecking(true);
    setMessage("正在检查更新…");
    try {
      const result = await check({ timeout: 10000 });
      if (!result) setMessage("当前已是最新版本");
      else if (!manual && localStorage.getItem("update.skip") === result.version) {
        setMessage("已跳过 V" + result.version);
        await result.close();
      } else {
        setMessage("发现新版本 V" + result.version);
        setUpdate(result);
        setProgress(0);
      }
    } catch {
      setMessage("暂时无法检查更新，请检查网络后重试。");
    } finally {
      started.current = false;
      setChecking(false);
    }
  }

  useEffect(() => {
    void getVersion().then(setVersion).catch(() => setVersion(""));
    const timer = window.setTimeout(() => {
      if (localStorage.getItem("update.auto") !== "off" && !dialog.current) void inspect(false);
    }, 3500);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!update) return;
    const show = () => {
      if (!document.querySelector("dialog[open]")) dialog.current?.showModal();
    };
    show();
    document.addEventListener("close", show, true);
    return () => document.removeEventListener("close", show, true);
  }, [update]);

  function dismiss(skip: boolean) {
    if (!update || installing) return;
    if (skip) localStorage.setItem("update.skip", update.version);
    setMessage((skip ? "已跳过 V" : "可更新至 V") + update.version);
    void update.close();
    setUpdate(null);
  }

  async function install() {
    if (!update || installing || busy) return;
    setInstalling(true);
    let downloaded = 0;
    let total = 0;
    let stage = "下载或签名验证";
    try {
      setMessage("正在下载安装包…");
      await update.download(event => {
        if (event.event === "Started") total = event.data.contentLength ?? 0;
        if (event.event === "Progress") {
          downloaded += event.data.chunkLength;
          if (total) setProgress(Math.min(100, Math.round(downloaded * 100 / total)));
          setMessage(size(downloaded) + (total ? " / " + size(total) : ""));
        }
      }, { timeout: 300000 });
      stage = "数据备份";
      setMessage("正在备份并校验数据库…");
      await invoke("backup_before_update");
      stage = "启动安装程序";
      setMessage("即将安装并重启…");
      await update.install({ restartAfterInstall: true });
    } catch {
      setMessage(stage + "失败，请稍后重试。");
      setInstalling(false);
      setProgress(0);
    }
  }

  return <>
    {visible && <section className="library-panel about-panel">
      <h2>CopyVault 文案知识库　V{version}</h2>
      <label><input type="checkbox" checked={automatic} onChange={event => {
        setAutomatic(event.target.checked);
        localStorage.setItem("update.auto", event.target.checked ? "on" : "off");
      }}/> 启动时自动检查更新</label>
      <div><button className="button primary" disabled={checking || installing || !!update} onClick={() => void inspect(true)}>检查更新</button>　<span role="status">{message}</span></div>
    </section>}
    {update && <dialog ref={dialog} className="batch update-dialog" onCancel={event => { event.preventDefault(); dismiss(false); }}>
      <h2>发现新版本 V{update.version}</h2>
      <p>当前版本 V{update.currentVersion}　{update.date?.slice(0, 10)}</p>
      <div className="update-notes">{update.body}</div>
      <p>安装前会备份本机数据库和配置，完成后自动重启。</p>
      {installing && <progress value={progress || undefined} max={100}/>}
      <p role="status">{message}</p>
      <div className="drawer-actions">
        <button className="link-button" disabled={installing} onClick={() => dismiss(true)}>跳过此版本</button>
        <button className="button" disabled={installing} onClick={() => dismiss(false)}>稍后提醒</button>
        <button className="button primary" disabled={busy || installing} onClick={() => void install()}>下载并安装</button>
      </div>
    </dialog>}
  </>;
}
