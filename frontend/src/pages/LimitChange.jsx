import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

export default function LimitChange() {
  const [port, setPort] = useState(null);
  const [axes, setAxes] = useState([]);
  const [ledger, setLedger] = useState([]);
  const [events, setEvents] = useState([]);
  const [axisId, setAxisId] = useState("J1");
  const [lo, setLo] = useState("");
  const [hi, setHi] = useState("");
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const [receipt, setReceipt] = useState(null);

  const load = () => {
    api.limitPort().then(setPort);
    api.axes().then(setAxes);
    api.limitLedger().then((r) => setLedger(r.账 || []));
    api.events().then((es) => setEvents((es || []).filter((e) => e.kind.startsWith("limit_")).slice(0, 8)));
  };
  useEffect(() => { load(); }, []);

  const run = async (fn) => {
    try {
      const r = await fn();
      setMsg(formatResult(r));
      setBad(String(r.结果 || "").match(/失败|拒/));
      if (r.结果 === "改限生效") setReceipt(r);
      load();
    } catch (e) {
      setMsg(String(e.message || e));
      setBad(true);
    }
  };

  if (!port) return <div className="page"><h2>改限入口</h2></div>;
  if (!axes.length) return <div className="page"><h2>改限入口</h2><p className="sub">轴册为空或不可读，先停，不开改限。</p></div>;
  if (!port.选项 || !port.选项.length) return <div className="page"><h2>改限入口</h2><p className="sub">改限生效口缺档，先停，不开改限。</p></div>;
  const tick = axes.find((a) => a.id === axisId);
  const pending = port.半改限;
  const effectName = port.档名;

  const pickAxis = (id) => {
    setAxisId(id);
    const a = axes.find((x) => x.id === id);
    if (a) { setLo(String(a.soft_min)); setHi(String(a.soft_max)); }
  };

  return (
    <div className="page">
      <h2>改限入口</h2>
      <p className="sub">软限改窄先起、后确认。生效口只在此处拨，钉死“改限后第一帧现角”归哪一档。无轴册或缺入口，本页不可用。</p>

      <div className="panel">
        <div className="row">
          <label>改限生效口</label>
          <select value={port.生效口 || ""} onChange={(e) => run(() => api.setLimitPort(e.target.value))}>
            {port.选项.map((o) => <option key={o.值} value={o.值}>{o.名}</option>)}
          </select>
          <span className="tag">{effectName || "未设"}</span>
        </div>
        <p className="sub" style={{marginTop:8}}>
          立即约束：确认后第一帧现角立刻落回新界。只约束新令：确认后第一帧仍是改前角，之后新令不得越新界。两档同拍只许一种。
        </p>
      </div>

      <div className="panel">
        <div className="row">
          <label>轴</label>
          <select value={axisId} onChange={(e) => pickAxis(e.target.value)}>
            {axes.map((a) => <option key={a.id} value={a.id}>{a.id} {a.name}</option>)}
          </select>
          <label>新下限</label>
          <input value={lo} onChange={(e) => setLo(e.target.value)} style={{minWidth:90}} />
          <label>新上限</label>
          <input value={hi} onChange={(e) => setHi(e.target.value)} style={{minWidth:90}} />
        </div>
        <p className="sub">
          {tick ? `改前角 ${Number(tick.pos).toFixed(1)} · 旧界 [${tick.soft_min}, ${tick.soft_max}]` : ""}
        </p>
        <div className="row">
          <button type="button" disabled={!!pending}
            onClick={() => run(() => api.limitOpen({ 轴线: axisId, 新下限: Number(lo), 新上限: Number(hi) }))}>起改限</button>
          <button type="button" className="ghost" onClick={() => run(() => api.limitFixture({ 夹具: "tight-max-jia", 轴线: axisId }))}>夹具·tight-max-jia</button>
          <button type="button" disabled={!pending} onClick={() => run(() => api.limitConfirm())}>确认生效</button>
          <button type="button" className="danger" disabled={!pending} onClick={() => run(() => api.limitAbort())}>撤销半改限</button>
        </div>
        {pending && (
          <div className="flash">
            半改限：{pending.axis_id} 新界 [{pending.new_soft_min}, {pending.new_soft_max}] · 改前角 {Number(pending.pre_pos).toFixed(1)} · 夹具 {pending.fixture || "—"} · 确认前不生效
          </div>
        )}
        {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
        {receipt && (
          <div className="panel" style={{marginTop:12, borderLeftColor: "var(--ok)"}}>
            <strong>改限回执</strong>
            <div className="sub">档口：{receipt.档名}（{receipt.生效口}） · 改前角 {Number(receipt.改前角).toFixed(1)} · 新界 [{receipt.新界.join(",")}] · 第一帧角 {Number(receipt.第一帧角).toFixed(1)}</div>
            <div className="sub">外推点动成败与事记见下方账簿与事记卷；六处须同窗对得上。</div>
          </div>
        )}
      </div>

      <div className="panel">
        <h3 className="sub">改限账</h3>
        <table>
          <thead><tr><th>#</th><th>轴</th><th>档</th><th>改前角</th><th>第一帧角</th><th>新界</th><th>收回</th><th>夹具</th></tr></thead>
          <tbody>
            {ledger.map((c) => (
              <tr key={c.id}>
                <td>{c.id}</td><td>{c.axis_id}</td>
                <td>{c.effect === "immediate" ? "立即约束现角" : "只约束新令"}</td>
                <td>{Number(c.pre_pos).toFixed(1)}</td><td>{Number(c.first_pos).toFixed(1)}</td>
                <td>[{c.new_soft_min}, {c.new_soft_max}]</td><td>{c.clamped ? "是" : "否"}</td><td>{c.note || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3 className="sub">改限事记（按时间倒序）</h3>
        {events.length === 0 && <p className="sub">尚无改限事记。</p>}
        <table>
          <thead><tr><th>时间</th><th>类</th><th>详情</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}><td>{e.at}</td><td>{e.kind}</td><td>{e.detail}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
