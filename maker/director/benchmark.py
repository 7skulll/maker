"""Motion reference cards shared by planning and visual QA."""
from pathlib import Path

CARDS = {
    "swap": ("改期 89/195/239 帧", "双弧换位，身份随行", "交叉时如何辨认两位主体，到位后什么关系改变？"),
    "host": ("动画讲解员 3/28/85 帧", "转头指向航线，再回望观众摊掌", "指尖与视线指到哪里，退出时观众看哪里？"),
    "desk": ("雨夜工作台 7/31/61 帧", "从回信退至显示器所在环境", "保留了哪条边缘，前后景如何错速？"),
    "trace": ("多头注意力 04:42–05:08", "锁定行列，分路处理后回到原坐标", "操作前后同一局部发生什么可见变化？"),
    "scale": ("诗云 01:12–01:18", "跟随局部进入整体，运动方向跨尺度延续", "拉远后还能指出原物在整体中的位置吗？"),
    "reaction": ("诗云 00:00–00:04", "大场面切到人的局部反应", "哪一个反应承接了事件后果？"),
    "relay": ("动效参考 01:27–01:34", "从闪光到弧线再跟随射线抵达", "切点前后由同一运动焦点带到哪里？"),
    "investigate": ("隐藏层 00:03–00:10", "搜索、打开原件、滚动定位、标出证据", "哪次操作揭示了上一镜看不到的信息？"),
    "route": ("隐藏层 00:52–01:10", "建立两端，跟单据穿过门架，拉回全景框选原路", "从近景返回后，能指出同一条路径和发生变化的位置吗？"),
    "replay": ("隐藏层 01:16–01:30", "复用同一单据和场地，改变局部后重走流程", "哪些条件保持不变，哪处变化导致结果不同？"),
    "read": ("静态证据", "保留原件和必要阅读时间", "具体读哪一处，为什么需要停留这么久？"),
}


def library():
    result = {}
    for key, (source, motion, check) in CARDS.items():
        card = dict(source=source, motion=motion, check=check)
        if (Path(__file__).parent / "benchmarks" / f"{key}.jpg").exists():
            card["strip"] = f"benchmarks/{key}.jpg"
        result[key] = card
    return result


def problems(row):
    ref = row.get("benchmark")
    errors = []
    if ref not in CARDS:
        errors.append("缺少有效 benchmark，见 request.json 的 benchmarks")
    if not row.get("handoff"):
        errors.append("缺 handoff，写清下镜接续位置或片尾如何停住")
    if not (row.get("mechanism") or "").strip():
        errors.append("缺 mechanism，写清主体、运动路径和可观察的落点")
    if not row.get("camera") or row["camera"].strip() == (row.get("handoff") or "").strip():
        errors.append("运镜缺失或直接复用转场，写清取景位置和跟随对象")
    if ref == "read" and not row.get("hold_reason"):
        errors.append("静态证据需说明具体阅读对象和时长依据 hold_reason")
    return errors
