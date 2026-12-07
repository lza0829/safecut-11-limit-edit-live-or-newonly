from __future__ import annotations
from fastapi import APIRouter, Body
from app.services import motion as m

router = APIRouter()


@router.get("/轴册")
def axes():
    return m.list_axes()


@router.get("/指令槽")
def commands():
    return m.list_commands()


@router.get("/轨迹段")
def segments():
    return m.list_segments()


@router.get("/限幅钉")
def policy_get():
    return m.get_policy()


@router.post("/限幅钉")
def policy_set(body: dict = Body(...)):
    return m.set_policy(
        str(body.get("soft_limit", "clamp")),
        str(body.get("speed_cap", "cap")),
        bool(body.get("estop_clears_queue", True)),
        bool(body.get("require_interlock", True)),
    )


@router.get("/互锁环")
def interlocks():
    return m.list_interlocks()


@router.post("/互锁环/{iid}")
def interlock_set(iid: str, body: dict = Body(...)):
    return m.set_interlock(iid, bool(body.get("closed", True)))


@router.get("/急停柱")
def estop_get():
    return m.get_estop()


@router.post("/急停柱/按下")
def estop_on(body: dict = Body(default={})):
    return m.engage_estop(str(body.get("reason", "手动急停")))


@router.post("/恢复钥")
def estop_off():
    return m.clear_estop()


@router.post("/点动手")
def jog(body: dict = Body(...)):
    return m.enqueue_jog(str(body["axis_id"]), float(body.get("delta", 5)), body.get("speed"))


@router.post("/到位令")
def goto(body: dict = Body(...)):
    return m.enqueue_goto(str(body["axis_id"]), float(body["target"]), body.get("speed"))


@router.post("/半截令/起")
def half_start(body: dict = Body(...)):
    return m.start_half(str(body["axis_id"]), float(body["target"]))


@router.post("/半截令/收")
def half_finish(body: dict = Body(...)):
    return m.finish_half(bool(body.get("commit", True)))


@router.get("/半截令")
def half_list():
    return m.list_half()


@router.post("/轨迹段")
def seg_add(body: dict = Body(...)):
    return m.add_segment(str(body["name"]), str(body["axis_id"]), str(body["waypoints"]))


@router.post("/轨迹段/{sid}/跑")
def seg_run(sid: int):
    return m.run_segment(sid)


@router.get("/事记卷")
def events():
    return m.list_events()


@router.get("/安切合缝")
def verify():
    return m.verify()


# ───────── 软限改限域 ─────────
@router.get("/改限口")
def limit_port_get():
    return m.get_limit_port()


@router.post("/改限口")
def limit_port_set(body: dict = Body(...)):
    return m.set_limit_port(str(body.get("生效口", body.get("effect", ""))).strip())


@router.post("/改限入口")
def limit_open(body: dict = Body(...)):
    axis_id = str(body["轴线"]) if "轴线" in body else str(body.get("axis_id"))
    return m.start_limit_change(
        axis_id, float(body["新下限"]), float(body["新上限"]), str(body.get("夹具", ""))
    )


@router.post("/改限入口/夹具")
def limit_fixture(body: dict = Body(...)):
    axis_id = str(body["轴线"]) if "轴线" in body else str(body.get("axis_id"))
    return m.start_limit_fixture(str(body.get("夹具", "tight-max-jia")), axis_id)


@router.post("/改限入口/确认")
def limit_confirm():
    return m.confirm_limit_change()


@router.post("/改限入口/撤销")
def limit_abort():
    return m.abort_limit_change()


@router.get("/改限账")
def limit_changes():
    return {"生效口": m.get_limit_port()["生效口"], "账": m.list_limit_changes()}
