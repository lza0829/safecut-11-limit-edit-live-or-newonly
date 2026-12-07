import React, { useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

export default function Verify() {
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const [rows, setRows] = useState([]);
  const [port, setPort] = useState("");
  return (
    <div className="page">
      <h2>安切合缝</h2>
      <p className="sub">对照急停柱、轴态灯、指令槽未完令与改限账。撕裂用人话列出，不扔 JSON。</p>
      <div className="panel">
        <button type="button" onClick={async () => {
          const r = await api.verify();
          setMsg(formatResult(r));
          setBad(!r.对齐);
          setRows(r.改限账 || []);
          setPort(r.改限口 || "");
        }}>对一次</button>
        {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
        {port && <p className="sub" style={{marginTop:10}}>改限生效口：{{ immediate: "立即约束现角", newcmd: "只约束新令" }[port] || port}</p>}
        {rows.length > 0 && (
          <div style={{marginTop:10}}>
            {rows.map((r, i) => <div key={i} className="sub">· {r}</div>)}
          </div>
        )}
      </div>
    </div>
  );
}
