"""只读取演练文件。使用 Python 3.9+ 标准库，不联网，不改数据。"""
import argparse
import re
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEAM = (ROOT / "team" / "运营演练.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "buyer" / "GoSail.md").read_text(encoding="utf-8")
REPLAY = ROOT / "review" / "一轮试跑.md"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def load_tables():
    base, events = {}, {}
    for row in TEAM.splitlines():
        if re.match(r"^\| [EC][0-9]+ \|", row):
            key, *cells = [c.strip() for c in row.strip("|").split("|")]
            require(len(cells) in (6, 4), f"列数不对 {key}")
            table = base if len(cells) == 6 else events
            require(key not in table, f"同一表内有重复行 {key}")
            table[key] = cells
    require(base.keys() == events.keys() and base, "资源和回执未逐一对应")
    for key, (name, market, form, reason, cost, price) in base.items():
        require(int(price) > int(cost) > 0, f"需确认参考价 {key}")
        require(market == {"E": "英推", "C": "中推"}[key[0]], f"语种错误 {key}")
        state, day, actual, work = events[key]
        if state == "已回复":
            require(int(day) > 0 and int(actual) > 0 and work != "x", f"回执缺项 {key}")
        else:
            require(state in ("未回复", "拒绝") and (day, actual, work) == ("x",) * 3,
                    f"回执冲突 {key}")
    return base, events


BASE, EVENTS = load_tables()
MIN_RATE = int(re.search(r"每项差额率至少 ([0-9]+)%", TEAM)[1])


def percent(gap, total):
    return str((Decimal(gap * 100) / total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) + "%"


@dataclass(frozen=True)
class Quote:
    price: int
    cost: int
    balance: int

    @property
    def gap(self):
        return self.price - self.cost

    @property
    def rate(self):
        return percent(self.gap, self.price)


def quote(keys, cap, checked=False, window=(7, 10)):
    require(keys and len(set(keys)) == len(keys), "资源为空或同一人重复")
    require(cap > 0 and 0 <= window[0] <= window[1], "预算或日期无效")
    require(set(keys) <= BASE.keys(), "有未知内码")
    require(len({BASE[key][1] for key in keys}) == 1, "中推和英推请分开报")
    total = cost = 0
    for key in keys:
        ref, price = map(int, BASE[key][-2:])
        if checked:
            status, day, amount, _ = EVENTS[key]
            require(status == "已回复", f"{key} {status}，不能计入已核合计")
            require(window[0] <= int(day) <= window[1], f"{key} 不在窗口内")
            ref = int(amount)
        require((price - ref) * 100 >= price * MIN_RATE, f"{key} 差额率不足，需人工复核")
        total += price
        cost += ref
    require(total <= cap, f"超过预算 {total - cap:,} 美元")
    return Quote(total, cost, cap - total)


def review_table():
    scenarios = [
        ("V1 主选", "E1 E2", 3000, False),
        ("V1 含可选 Quote", "E1 E2 E3", 3000, False),
        ("V2 只改方案", "E1 E2", 2400, False),
        ("V3 备选按原参考", "E1 E4", 2400, False),
        ("V3 备选按模拟回复", "E1 E4", 2400, True),
    ]
    rows = ["| 口径 | 内码 | 对外合计 | 采购合计 | 报价差额 | 差额率 | 预算余量 |",
            "|---|---|---:|---:|---:|---:|---:|"]
    for label, ids, cap, checked in scenarios:
        q = quote(ids.split(), cap, checked)
        rows.append(f"| {label} | {ids} | {q.price:,} | {q.cost:,} | {q.gap:,} | {q.rate} | {q.balance:,} |")
    return "\n".join(rows)


def test_exceptions():
    cases = [
        ("E1 E2", 2400, True, "未回复"),
        ("E6", 2400, True, "拒绝"),
        ("E5", 2400, True, "窗口"),
        ("E1 E8", 2400, True, "差额率不足"),
        ("E1 E4", 2200, True, "超过预算"),
        ("E1 E1", 3000, False, "重复"),
        ("E1 C1", 3000, False, "分开"),
        ("E0", 2400, False, "未知"),
    ]
    for ids, cap, checked, expected in cases:
        try:
            quote(ids.split(), cap, checked)
        except ValueError as error:
            require(expected in str(error), f"拦截原因与预期不符 {ids} {error}")
        else:
            raise ValueError(f"未拦截 {ids} {expected}")
    print(f"通过 {len(cases)} 项例外检查")


def check_brief():
    """核对讲解中复用的数字，防止改动样本后，业务说明里留下旧报价。"""
    initial = quote(["E1", "E2"], 3000)
    revised = quote(["E1", "E2"], 2400)
    proposed = quote(["E1", "E4"], 2400)
    confirmed = quote(["E1", "E4"], 2400, True)
    price_drop = revised.price - proposed.price
    common = [initial.price + initial.balance, revised.price + revised.balance,
              revised.price, int(BASE["E3"][-1]), price_drop]
    internal = [int(BASE["E1"][-1]), int(BASE["E2"][-1]), confirmed.price,
                int(BASE["E4"][-2]), int(EVENTS["E4"][2]), proposed.gap, confirmed.gap]

    def check_usd(section, data, amounts):
        given = {int(x.replace(",", "")) for x in re.findall(r"([0-9][0-9,]*) 美元", data.replace("**", ""))}
        require(given == set(amounts), f"{section} 金额与案例不符，请检查 {given ^ set(amounts)}")

    # README 的两个构想有独立的虚构预算，不能用开发工具的博主底表替它们核价。
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    video, _, after = readme.partition("## 十天前没接成的单")
    japan, _, after = after.partition("## 博主一侧也可以参与")
    service, _, after = after.partition("## 现在能检查什么")
    demo, _, prompt = after.partition("## 把这个仓库交给你的 Agent")
    cap, tier_prices, limit, v2_price = 5000, [4800, 4500, 2500], 2000, 1950
    rows = re.findall(r"^\| ([ABC])[^|]+\|[^|]+\| ([0-9,]+) 美元", video, re.M)
    require(rows == [(k, f"{p:,}") for k, p in zip("ABC", tier_prices)], "核对 VIDEO-01 三个组合的报价")
    require(max(tier_prices) <= cap and v2_price <= limit < tier_prices[2], "核对 VIDEO-01 两版预算")
    check_usd("视频产品", video, [cap, *tier_prices, limit, v2_price])
    check_usd("日本创作者", japan, [800])
    check_usd("提交示例", service, [limit])
    check_usd("开发工具", demo, common)
    check_usd("阅读提示", prompt, [cap])
    check_usd("决策说明", (ROOT / "review/给负责人.md").read_text(encoding="utf-8"), common + internal)


def check_files():
    # 检查给甲方的那一个文件，非模型回复的安全保证。
    for key, (name, market, form, reason, cost, price) in BASE.items():
        work = EVENTS[key][-1]
        require(name not in GUIDE and (work == "x" or work not in GUIDE), f"内部样本外泄 {key}")
    require(not re.search(r"(?:[EC]\d+|差额率|回价成本|采购参考|\.\./|team/|review/|@|https?://)", GUIDE),
            "买方材料含内部标识、联系方式或外部引用")
    for market, kind, label in [
        ("英推", "原创录屏演示", "英文原创录屏演示"),
        ("英推", "原创经验长帖", "英文原创经验长帖"),
        ("英推", "Quote", "英文 Quote"),
        ("中推", None, "中文开发实测"),
    ]:
        prices = [int(row[-1]) for row in BASE.values()
                  if row[1] == market and (kind is None or row[2] == kind)]
        # 指导价仅给按百元向外取整的区间，避免逐项反推样本的精确边界。
        low = (min(prices) // 100) * 100
        high = ((max(prices) + 99) // 100) * 100
        interval = f"{low:,} 至 {high:,}"
        require(any(label in line and interval in line for line in GUIDE.splitlines()),
                f"指导价范围待更新 {label} {interval}")
    for path in [ROOT / 'README.md', ROOT / 'AGENTS.md', *ROOT.glob('review/*.md')]:
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            target, _, anchor = link.partition("#")
            output = (path.parent / target).resolve() if target else path.resolve()
            require(output.is_file() and ROOT in output.parents, f"链接失效 {link}")
            if anchor:
                require(f"## {anchor}" in output.read_text(encoding="utf-8"), f"定位失效 {link}")
    check_brief()
    require(review_table() in REPLAY.read_text(encoding="utf-8"), "复盘表有变化，请复算后同步")
    print(f"通过 {len(BASE)} 组资源及回执、报价范围、甲方材料、链接、讲解金额和复盘数字检查")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quote", nargs="+", help="一组内部资源代号")
    parser.add_argument("--cap", type=int, help="对外预算上限，整数美元")
    parser.add_argument("--checked", action="store_true", help="改用模拟回执复核")
    parser.add_argument("--window", nargs=2, type=int, default=(7, 10))
    parser.add_argument("--table", action="store_true", help="仅输出复盘表")
    args = parser.parse_args()
    if args.quote:
        if args.cap is None:
            parser.error("复核单笔报价时请指定 --cap")
        try:
            q = quote(args.quote, args.cap, args.checked, args.window)
        except ValueError as error:
            parser.error(str(error))
        print("仅供内部 · 美元 · " + ("按模拟回执" if args.checked else "按采购参考"))
        print(f"对外 {q.price:,}，采购 {q.cost:,}，差额 {q.gap:,}，差额率 {q.rate}，预算剩余 {q.balance:,}")
    elif args.table:
        print(review_table())
    else:
        print(review_table())
        test_exceptions()
        check_files()


if __name__ == "__main__":
    main()
