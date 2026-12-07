from __future__ import annotations
from app.db import db, rows, one, log

EFFECT_LABEL = {"immediate": "立即约束现角", "newcmd": "只约束新令"}
FIXTURES = {
    "tight-max-jia": {
        "id": "tight-max-jia",
        "名称": "收紧上界·甲",
        "说明": "把选中轴的 soft_max 压到改前现角以下 3°，soft_min 不动；专用于验改限后第一帧。",
    }
}
EPS = 1e-6


def _policy(con):
    return one(con, "SELECT * FROM policy WHERE id=1")


def _port(con):
    return one(con, "SELECT * FROM limit_port WHERE id=1")


def _estop(con):
    return one(con, "SELECT * FROM estop WHERE id=1")


def _interlocks_ok(con) -> bool:
    p = _policy(con)
    if not p or not p["require_interlock"]:
        return True
    open_ones = rows(con, "SELECT * FROM interlocks WHERE closed=0")
    return len(open_ones) == 0


def list_axes():
    with db() as con:
        return rows(con, "SELECT * FROM axes ORDER BY id")


def list_commands():
    with db() as con:
        return rows(con, "SELECT * FROM commands ORDER BY id DESC LIMIT 80")


def list_segments():
    with db() as con:
        return rows(con, "SELECT * FROM segments ORDER BY id DESC LIMIT 40")


def get_policy():
    with db() as con:
        return _policy(con)


def set_policy(soft_limit: str, speed_cap: str, estop_clears_queue: bool, require_interlock: bool):
    with db() as con:
        con.execute(
            "UPDATE policy SET soft_limit=?, speed_cap=?, estop_clears_queue=?, require_interlock=? WHERE id=1",
            (soft_limit, speed_cap, 1 if estop_clears_queue else 0, 1 if require_interlock else 0),
        )
        log(con, "policy", f"限幅钉 soft={soft_limit} speed={speed_cap} 清队={estop_clears_queue} 互锁={require_interlock}")
        return {"结果": "已保存", "说明": "限幅钉已更新"}


def list_interlocks():
    with db() as con:
        return rows(con, "SELECT * FROM interlocks ORDER BY id")


def set_interlock(iid: str, closed: bool):
    with db() as con:
        con.execute("UPDATE interlocks SET closed=? WHERE id=?", (1 if closed else 0, iid))
        log(con, "interlock", f"{iid} → {'合' if closed else '开'}")
        return {"结果": "互锁已改", "说明": f"{iid} 现为{'闭合' if closed else '断开'}"}


def get_estop():
    with db() as con:
        return _estop(con)


def engage_estop(reason: str = "手动急停"):
    with db() as con:
        p = _policy(con)
        con.execute("UPDATE estop SET engaged=1, reason=? WHERE id=1", (reason,))
        con.execute("UPDATE axes SET state='estop'")
        cut = 0
        if p and p["estop_clears_queue"]:
            cur = con.execute(
                "UPDATE commands SET status='cut', note='急停切断' WHERE status IN ('queued','running')"
            )
            cut = cur.rowcount
        else:
            con.execute(
                "UPDATE commands SET status='held', note='急停冻结' WHERE status IN ('queued','running')"
            )
        log(con, "estop", f"急停按下 · {reason} · 影响指令 {cut if p and p['estop_clears_queue'] else '冻结在途'}")
        return {"结果": "急停已按下", "说明": reason}


def clear_estop():
    with db() as con:
        e = _estop(con)
        if not e or not e["engaged"]:
            return {"结果": "无需恢复", "说明": "急停柱本来就松开"}
        if not _interlocks_ok(con):
            return {"结果": "拒恢复", "说明": "互锁环未全部闭合，恢复钥打不开"}
        con.execute("UPDATE estop SET engaged=0, reason='' WHERE id=1")
        con.execute("UPDATE axes SET state='idle' WHERE state='estop'")
        log(con, "recover", "急停松开，轴回空闲")
        return {"结果": "已恢复", "说明": "急停柱松开，轴态灯回空闲"}


def enqueue_jog(axis_id: str, delta: float, speed: float | None = None):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下，点动手失效"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合，禁止点动"}
        p = _policy(con)
        target = ax["pos"] + delta
        note = ""
        if p["soft_limit"] == "reject" and (target < ax["soft_min"] or target > ax["soft_max"]):
            log(con, "reject", f"{axis_id} 点动越软限拒发")
            return {"结果": "拒发", "说明": f"目标 {target:.1f} 越出软限 [{ax['soft_min']},{ax['soft_max']}]"}
        if p["soft_limit"] == "clamp":
            clamped = min(max(target, ax["soft_min"]), ax["soft_max"])
            if clamped != target:
                note = f"软限夹到 {clamped:.1f}"
                target = clamped
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": f"速度 {speed} 超过轴限速 {ax['vel_limit']}"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', ?)",
            (axis_id, "jog", target, spd, note),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET pos=?, state='moving' WHERE id=?", (target, axis_id))
        con.execute("UPDATE commands SET status='done' WHERE id=?", (cid,))
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (axis_id,))
        # 若这是改限生效后该轴第一笔点动，钉死在最近那条改限账上，供六处同窗核对
        lastchg = one(
            con,
            "SELECT * FROM limit_changes WHERE axis_id=? AND base_cmd_id=0 ORDER BY id DESC LIMIT 1",
            (axis_id,),
        )
        if lastchg:
            origin = ax["pos"]
            if target > lastchg["new_soft_max"] + EPS or target < lastchg["new_soft_min"] - EPS:
                result_txt = f"越界失败 {origin:.1f}→{target:.1f}"
            elif abs(target - origin) < abs(delta) - EPS:
                result_txt = f"夹回新界 {origin:.1f}→{target:.1f}"
            else:
                result_txt = f"成功 {origin:.1f}→{target:.1f}"
            con.execute(
                "UPDATE limit_changes SET base_cmd_id=?, note=note || ? WHERE id=?",
                (cid, f" · 首笔外推 {result_txt}", lastchg["id"]),
            )
        log(con, "jog", f"{axis_id} → {target:.1f} @ {spd}")
        return {"结果": "点动完成", "说明": f"{axis_id} 到 {target:.1f}" + (f"（{note}）" if note else ""), "指令号": cid}


def enqueue_goto(axis_id: str, target: float, speed: float | None = None):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合"}
        p = _policy(con)
        note = ""
        t = target
        if p["soft_limit"] == "reject" and (t < ax["soft_min"] or t > ax["soft_max"]):
            return {"结果": "拒发", "说明": "到位目标越软限"}
        if p["soft_limit"] == "clamp":
            t = min(max(t, ax["soft_min"]), ax["soft_max"])
            if t != target:
                note = f"软限夹到 {t:.1f}"
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": "速度超轴限"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (axis_id, "goto", t, spd, note),
        )
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (t, axis_id))
        # 到位令同样算改限后的新令：若落在账上，钉回最近一刀供同窗核对
        lastchg = one(
            con,
            "SELECT * FROM limit_changes WHERE axis_id=? AND base_cmd_id=0 ORDER BY id DESC LIMIT 1",
            (axis_id,),
        )
        if lastchg:
            holder = "越出" if t > lastchg["new_soft_max"] + EPS or t < lastchg["new_soft_min"] - EPS else "界内"
            con.execute(
                "UPDATE limit_changes SET base_cmd_id=?, note=note || ? WHERE id=?",
                (cur.lastrowid, f" · 首笔外推 到位{holder} {ax['pos']:.1f}→{t:.1f}", lastchg["id"]),
            )
        log(con, "goto", f"{axis_id} goto {t:.1f}")
        return {"结果": "到位完成", "说明": f"{axis_id} → {t:.1f}", "指令号": cur.lastrowid}


def start_half(axis_id: str, target: float):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停中"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁未合"}
        mid = (ax["pos"] + target) / 2.0
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', '半截在途')",
            (axis_id, "half", target, ax["vel_limit"]),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET pos=?, state='moving' WHERE id=?", (mid, axis_id))
        con.execute(
            "INSERT INTO half_cut(command_id, phase, note) VALUES (?,?,?)",
            (cid, "mid", f"已到中点 {mid:.1f}，待确认收口或回退"),
        )
        log(con, "half", f"{axis_id} 半截令 #{cid} 停在中点")
        return {"结果": "半截挂起", "说明": f"指令 {cid} 在中点 {mid:.1f}", "指令号": cid, "中点": mid}


def finish_half(commit: bool):
    with db() as con:
        h = one(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 1")
        if not h or h["phase"] != "mid":
            return {"结果": "无半截", "说明": "没有待收口的半截令"}
        cmd = one(con, "SELECT * FROM commands WHERE id=?", (h["command_id"],))
        if not cmd:
            return {"结果": "失败", "说明": "指令丢失"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (cmd["axis_id"],))
        if commit:
            con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (cmd["target"], cmd["axis_id"]))
            con.execute("UPDATE commands SET status='done', note='半截收口到位' WHERE id=?", (cmd["id"],))
            con.execute("UPDATE half_cut SET phase='committed' WHERE id=?", (h["id"],))
            log(con, "half", f"半截 #{cmd['id']} 收口到 {cmd['target']}")
            return {"结果": "半截收口", "说明": f"{cmd['axis_id']} 到 {cmd['target']}"}
        # rollback to pre-mid roughly: stay at mid recorded as abort
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (cmd["axis_id"],))
        con.execute("UPDATE commands SET status='aborted', note='半截回退' WHERE id=?", (cmd["id"],))
        con.execute("UPDATE half_cut SET phase='aborted' WHERE id=?", (h["id"],))
        log(con, "half", f"半截 #{cmd['id']} 回退，轴停在 {ax['pos'] if ax else '?'}")
        return {"结果": "半截回退", "说明": f"指令 {cmd['id']} 已中止，轴保持当前角"}


def add_segment(name: str, axis_id: str, waypoints: str):
    with db() as con:
        con.execute(
            "INSERT INTO segments(name, axis_id, waypoints, status) VALUES (?,?,?, 'draft')",
            (name, axis_id, waypoints),
        )
        log(con, "segment", f"轨迹段 {name} 草稿")
        return {"结果": "已登记", "说明": f"轨迹段 {name}"}


def run_segment(sid: int):
    with db() as con:
        seg = one(con, "SELECT * FROM segments WHERE id=?", (sid,))
        if not seg:
            return {"结果": "失败", "说明": "无此轨迹段"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒跑", "说明": "急停中"}
        if not _interlocks_ok(con):
            return {"结果": "拒跑", "说明": "互锁未合"}
        pts = [float(x.strip()) for x in seg["waypoints"].split(",") if x.strip()]
        if not pts:
            return {"结果": "失败", "说明": "路点空"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (seg["axis_id"],))
        p = _policy(con)
        last = pts[-1]
        if p["soft_limit"] == "reject" and ax and (last < ax["soft_min"] or last > ax["soft_max"]):
            con.execute("UPDATE segments SET status='rejected' WHERE id=?", (sid,))
            return {"结果": "拒跑", "说明": "末点越软限"}
        if p["soft_limit"] == "clamp" and ax:
            last = min(max(last, ax["soft_min"]), ax["soft_max"])
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (last, seg["axis_id"]))
        con.execute("UPDATE segments SET status='done' WHERE id=?", (sid,))
        con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (seg["axis_id"], "segment", last, ax["vel_limit"] if ax else 0, seg["name"]),
        )
        log(con, "segment", f"轨迹段 {seg['name']} 跑完 → {last}")
        return {"结果": "轨迹完成", "说明": f"{seg['name']} 末点 {last}"}


def list_events():
    with db() as con:
        return rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT 100")


def list_half():
    with db() as con:
        return rows(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 20")


def verify():
    with db() as con:
        axes = rows(con, "SELECT * FROM axes")
        open_cmds = rows(con, "SELECT * FROM commands WHERE status IN ('queued','running','held')")
        e = _estop(con)
        port = _port(con)
        changes = rows(con, "SELECT * FROM limit_changes ORDER BY id DESC LIMIT 5")
        latest_by_axis = {}
        for c in changes:
            latest_by_axis.setdefault(c["axis_id"], c)
        bad = []
        explained = []
        for ax in axes:
            if e and e["engaged"] and ax["state"] != "estop":
                bad.append(f"{ax['id']} 急停中却非 estop 态")
            if (not e or not e["engaged"]) and ax["state"] == "estop":
                bad.append(f"{ax['id']} 急停已松仍为 estop")
            out = ax["pos"] > ax["soft_max"] + EPS or ax["pos"] < ax["soft_min"] - EPS
            if out:
                c = latest_by_axis.get(ax["id"])
                if (
                    c
                    and c["effect"] == "newcmd"
                    and c["clamped"] == 0
                    and abs(c["first_pos"] - ax["pos"]) < 1e-3
                    and c["new_soft_max"] < c["pre_pos"]
                ):
                    explained.append(
                        f"{ax['id']} 现角 {ax['pos']:.1f} 暂留旧界、新上界 {c['new_soft_max']:.1f}（只约束新令，可解释）"
                    )
                else:
                    bad.append(
                        f"{ax['id']} 现角 {ax['pos']:.1f} 越出软限 [{ax['soft_min']},{ax['soft_max']}]"
                    )
        for c in open_cmds:
            if e and e["engaged"] and c["status"] == "running":
                bad.append(f"指令 {c['id']} 急停下仍 running")
        for c in changes:
            lo, hi = c["new_soft_min"], c["new_soft_max"]
            pre, first = c["pre_pos"], c["first_pos"]
            if c["effect"] == "immediate":
                within = lo - EPS <= pre <= hi + EPS
                if within:
                    okc = c["clamped"] == 0 and abs(first - pre) < 1e-3
                    tail = f"改前角本就在新界内，保持 {first:.1f}"
                else:
                    okc = c["clamped"] == 1 and abs(first - min(max(pre, lo), hi)) < 1e-3
                    tail = f"收回新界 {first:.1f}"
                explained.append(
                    f"#{c['id']} {c['axis_id']} 立即约束·改前 {pre:.1f} → 第一帧 {first:.1f}（{tail}）："
                    + ("可解释" if okc else "不可解释")
                )
                if not okc:
                    bad.append(f"改限 #{c['id']} 立即约束账不符：第一帧 {first:.1f} 未按新界 [{lo},{hi}] 约束")
            else:
                okc = abs(first - pre) < 1e-3 and c["clamped"] == 0
                stay = "现角暂留旧界" if pre > hi or pre < lo else "现角仍在新界内"
                explained.append(
                    f"#{c['id']} {c['axis_id']} 只约束新令·改前 {pre:.1f} → 第一帧保持 {first:.1f}（新界 [{lo},{hi}]，{stay}）："
                    + ("可解释" if okc else "不可解释")
                )
                if not okc:
                    bad.append(f"改限 #{c['id']} 只约束新令却动了/收回了现角（第一帧 {first:.1f}）")
        ok = len(bad) == 0
        return {
            "结果": "合缝" if ok else "撕裂",
            "说明": "指令册、轴态与改限账一致" if ok else "；".join(bad),
            "对齐": ok,
            "轴数": len(axes),
            "未完指令": len(open_cmds),
            "急停": bool(e and e["engaged"]),
            "改限口": port["effect"] if port else "未设",
            "改限账": explained,
        }


# ───────── 软限改限域 ─────────
def get_limit_port():
    with db() as con:
        port = _port(con)
        pending = one(con, "SELECT * FROM limit_pending WHERE id=1")
        return {
            "生效口": port["effect"] if port else None,
            "档名": EFFECT_LABEL.get(port["effect"]) if port else "未设",
            "选项": [
                {"值": k, "名": v} for k, v in EFFECT_LABEL.items()
            ],
            "半改限": pending,
            "夹具": list(FIXTURES.values()),
        }


def set_limit_port(effect: str):
    if effect not in EFFECT_LABEL:
        return {"结果": "失败", "说明": f"未知生效档 {effect}"}
    with db() as con:
        pending = one(con, "SELECT * FROM limit_pending WHERE id=1")
        if pending:
            return {"结果": "失败", "说明": "有半改限未确认，先确认或撤销再拨口"}
        con.execute(
            "INSERT INTO limit_port(id, effect) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET effect=excluded.effect",
            (effect,),
        )
        log(con, "limit_port", f"改限生效口 → {EFFECT_LABEL[effect]}")
        return {"结果": "已拨口", "说明": f"改限生效档现为：{EFFECT_LABEL[effect]}", "生效口": effect}


def _open_change(con, axis_id: str, new_soft_min: float, new_soft_max: float, fixture: str = ""):
    if new_soft_min >= new_soft_max:
        return {"结果": "失败", "说明": "新软限上下界颠倒"}
    ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
    if not ax:
        return {"结果": "失败", "说明": "轴不存在"}
    pending = one(con, "SELECT * FROM limit_pending WHERE id=1")
    if pending:
        return {
            "结果": "失败",
            "说明": f"已有半改限挂在 {pending['axis_id']}，先确认或撤销，不许叠改",
        }
    con.execute(
        "INSERT INTO limit_pending(id, axis_id, new_soft_min, new_soft_max, pre_pos, fixture) VALUES (1,?,?,?,?,?)",
        (axis_id, new_soft_min, new_soft_max, ax["pos"], fixture),
    )
    log(
        con,
        "limit_open",
        f"{axis_id} 改限起 · 旧界[{ax['soft_min']},{ax['soft_max']}] → 新界[{new_soft_min},{new_soft_max}] · 改前角 {ax['pos']:.1f} · 夹具 {fixture or '—'}",
    )
    return {
        "结果": "待确认",
        "说明": f"{axis_id} 改限已起，旧界 [{ax['soft_min']},{ax['soft_max']}] → 新界 [{new_soft_min},{new_soft_max}]；确认前不生效",
        "改前角": ax["pos"],
        "旧界": [ax["soft_min"], ax["soft_max"]],
        "新界": [new_soft_min, new_soft_max],
    }


def start_limit_change(axis_id: str, soft_min: float, soft_max: float, fixture: str = ""):
    with db() as con:
        return _open_change(con, axis_id, soft_min, soft_max, fixture)


def start_limit_fixture(fixture: str, axis_id: str):
    fx = FIXTURES.get(fixture)
    if not fx:
        return {"结果": "失败", "说明": f"无此改限夹具 {fixture}"}
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        new_max = round(ax["pos"] - 3.0, 1)
        return _open_change(con, axis_id, ax["soft_min"], new_max, fixture)


def confirm_limit_change():
    with db() as con:
        pending = one(con, "SELECT * FROM limit_pending WHERE id=1")
        if not pending:
            return {"结果": "无半改限", "说明": "没有待确认的改限"}
        port = _port(con)
        if not port:
            return {"结果": "失败", "说明": "改限生效口未拨，拒绝确认"}
        effect = port["effect"]
        if effect not in EFFECT_LABEL:
            return {"结果": "失败", "说明": f"生效口档位不认识：{effect}"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (pending["axis_id"],))
        if not ax:
            con.execute("DELETE FROM limit_pending WHERE id=1")
            return {"结果": "失败", "说明": "半改限所指轴已不存在，半改撤销"}
        lo, hi = pending["new_soft_min"], pending["new_soft_max"]
        pre = ax["pos"]
        if effect == "immediate":
            first = min(max(pre, lo), hi)
        else:  # newcmd：现角原样保留，只约束之后新令
            first = pre
        con.execute(
            "UPDATE axes SET soft_min=?, soft_max=?, pos=?, state='idle' WHERE id=?",
            (lo, hi, first, ax["id"]),
        )
        con.execute(
            "INSERT INTO limit_changes(axis_id, effect, old_soft_min, old_soft_max, new_soft_min, new_soft_max, pre_pos, first_pos, clamped, base_cmd_id, note)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                ax["id"],
                effect,
                ax["soft_min"],
                ax["soft_max"],
                lo,
                hi,
                pre,
                first,
                1 if effect == "immediate" and (first > pre + EPS or pre > hi + EPS) else 0,
                0,
                pending["fixture"] or "",
            ),
        )
        if effect == "immediate":
            tail = "现角已收回新界"
        else:
            tail = "现角保持改前角、只约束新令"
        log(
            con,
            "limit_apply",
            f"{ax['id']} 改限生效·{EFFECT_LABEL[effect]} · 新界[{lo},{hi}] · 改前角 {pre:.1f} → 第一帧 {first:.1f} · {tail}",
        )
        con.execute("DELETE FROM limit_pending WHERE id=1")
        return {
            "结果": "改限生效",
            "说明": f"{ax['id']} 软限 → [{lo}, {hi}]；{EFFECT_LABEL[effect]}：改前角 {pre:.1f} → 第一帧 {first:.1f}，{tail}",
            "生效口": effect,
            "档名": EFFECT_LABEL[effect],
            "改前角": pre,
            "第一帧角": first,
            "新界": [lo, hi],
        }


def abort_limit_change():
    with db() as con:
        pending = one(con, "SELECT * FROM limit_pending WHERE id=1")
        if not pending:
            return {"结果": "无半改限", "说明": "没有待确认的改限"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (pending["axis_id"],))
        con.execute("DELETE FROM limit_pending WHERE id=1")
        log(
            con,
            "limit_abort",
            f"{pending['axis_id']} 半改限撤销 · 旧界[{ax['soft_min']},{ax['soft_max']}] 保持 · 角 {ax['pos']:.1f}",
        )
        return {
            "结果": "已撤销",
            "说明": f"{pending['axis_id']} 半改限撤销，软限与现角均未动",
            "角": ax["pos"],
            "软限": [ax["soft_min"], ax["soft_max"]],
        }


def list_limit_changes():
    with db() as con:
        return rows(con, "SELECT * FROM limit_changes ORDER BY id DESC LIMIT 40")
