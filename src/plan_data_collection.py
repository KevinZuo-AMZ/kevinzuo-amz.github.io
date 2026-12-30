"""Create demand-led Lingxing export tasks from the operator data contract.

Usage: python3 src/plan_data_collection.py amz-data.json manifest.json report-plan.json
The output is local business data. Never publish it to a public repository.
"""

import datetime as dt
import json
import sys
from pathlib import Path


REPORTS = [
    dict(id="product_performance", priority="P0", domain="增长诊断",
         grain="店铺×站点×ASIN×日", fields=["销售额", "订单", "销量", "Sessions", "自然与广告订单"],
         menu_hint="统计 → 产品表现；核对商品状态、按天、广告范围与列模板",
         purpose="流量、转化与销售变化的同源事实"),
    dict(id="order_profit", priority="P0", domain="利润桥",
         grain="店铺×站点×SKU/MSKU×下单日", fields=["销售", "退款", "促销", "平台费", "履约费", "采购", "头程", "订单毛利"],
         menu_hint="统计 → 订单利润；记录成本来源和广告费分摊配置",
         purpose="定位订单层费用与亏损来源"),
    dict(id="settlement_profit", priority="P0", domain="利润桥",
         grain="店铺×站点×SKU/MSKU×结算周期", fields=["结算收入", "退款", "平台费", "仓储", "广告", "结算利润"],
         menu_hint="统计 → 结算利润；记录实际结算/预结算/发货确认口径",
         purpose="与订单利润对账，建立最终贡献利润"),
    dict(id="ad_campaign", priority="P0", domain="广告增量",
         grain="广告账户×活动×广告商品×日", fields=["展现", "点击", "花费", "归因订单", "归因销售"],
         menu_hint="广告 → 全部广告/下载中心；核对账户权限、类型与归因窗口",
         purpose="独立验证广告汇总与商品销售"),
    dict(id="ad_search_terms", priority="P0", domain="广告增量",
         grain="广告账户×活动×用户搜索词×日", fields=["用户搜索词", "匹配方式", "点击", "花费", "归因订单", "归因销售"],
         menu_hint="广告活动管理 → 下载中心 → 用户搜索词报告；或全部用户搜索词",
         purpose="排查无关流量、转化与否词候选"),
    dict(id="ad_placement", priority="P1", domain="广告增量",
         grain="广告账户×活动×广告位×日", fields=["广告位", "花费", "归因销售", "订单"],
         menu_hint="广告活动管理 → 下载中心 → 广告位报告",
         purpose="区分搜索顶部与其他位置的表现"),
    dict(id="inventory_snapshot", priority="P0", domain="库存与现金",
         grain="店铺×站点×SKU×快照时点", fields=["FBA可售", "预留", "不可售", "本地仓", "海外仓", "在途", "预计可售日"],
         menu_hint="FBA 当前库存/补货建议；统计库存报表仅用于期间周转与成本",
         purpose="核实真实可售、在途和断货风险"),
    dict(id="replenishment", priority="P0", domain="库存与现金",
         grain="店铺×站点×SKU×规则/快照日", fields=["日销量规则", "安全天数", "采购交期", "建议采购日", "建议发货日", "建议量"],
         menu_hint="FBA → 补货建议；同时记录销量去噪、在途与安全天数配置",
         purpose="从需求、交期与现金占用制定补货候选"),
    dict(id="customer_health", priority="P1", domain="商品健康",
         grain="店铺×站点×ASIN×日/事件", fields=["Buy Box", "抑制", "评分", "退货件数", "售后原因", "账号绩效"],
         menu_hint="Listing/售后/账号健康；必要时查授权 Seller Central",
         purpose="验证转化下滑与客户体验问题"),
    dict(id="price_promo", priority="P1", domain="价格促销",
         grain="店铺×站点×ASIN×生效时段", fields=["售价", "优惠券", "促销费用", "起止时间"],
         menu_hint="Listing/促销管理；记录实际生效时间",
         purpose="核实价格与促销对利润、转化的影响"),
    dict(id="market_demand", priority="P2", domain="市场与新品",
         grain="站点×搜索词×周/月", fields=["搜索需求", "份额", "竞品价格", "样本来源"],
         menu_hint="新版广告 → 词效/品效；品牌分析或已授权研究工具",
         purpose="识别新品机会与市场变化"),
]


def source_ok(source, report_id, stores, start, end, independent=False):
    if not isinstance(source, dict) or source.get("validation") != "passed":
        return False
    if set(source.get("stores", [])) != set(stores):
        return False
    if source.get("start_date", "") > start or source.get("end_date", "") < end:
        return False
    if independent and source.get("independent") is not True:
        return False
    if report_id == "product_performance":
        return source.get("report") == "product_performance"
    return source.get("report") == report_id


def create_plan(data, manifest):
    stores = manifest["stores"]
    start, end = manifest["start_date"], manifest["end_date"]
    perf_source = data.get("perf", {}).get("source")
    ad_source = data.get("ad", {}).get("source")
    profit_source = data.get("profit", {}).get("source")
    tasks = []
    for spec in REPORTS:
        task = dict(spec)
        task.update(stores=stores, countries=manifest.get("countries", []),
                    start_date=start if spec["id"] not in ("inventory_snapshot", "replenishment") else None,
                    end_date=end if spec["id"] not in ("inventory_snapshot", "replenishment") else None,
                    snapshot_required=spec["id"] in ("inventory_snapshot", "replenishment"),
                    acceptance=["导出前后核对页面筛选", "实际下载原始文件", "核验日期/店铺/粒度/字段/页面合计", "保存文件哈希与 manifest"])
        report = spec["id"]
        if report == "product_performance" and source_ok(perf_source, report, stores, start, end):
            task["status"] = "partial" if "仅活跃商品" in perf_source.get("scope", "") else "verified"
            task["evidence"] = manifest.get("file", "")
            task["gap"] = "已核验活跃商品；仍需检查非活跃或抑制商品覆盖" if task["status"] == "partial" else ""
        elif report == "ad_campaign" and source_ok(ad_source, report, stores, start, end, independent=True):
            task.update(status="verified", evidence="独立广告报表来源已核验", gap="")
        elif report in ("order_profit", "settlement_profit") and source_ok(profit_source, report, stores, start, end):
            task.update(status="verified", evidence="独立利润来源已核验", gap="")
        else:
            task.update(status="pending", evidence="", gap="尚无该粒度、范围及独立来源的已核验文件")
        tasks.append(task)
    return dict(generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                source_manifest=manifest.get("task_id", ""), scope=dict(stores=stores,
                countries=manifest.get("countries", []), start_date=start, end_date=end), tasks=tasks,
                notice="本计划依据运营数据契约生成；入口是查找线索，实际页面、权限和导出字段须在领星核验。")


def main(argv):
    if len(argv) != 3:
        raise SystemExit("Usage: plan_data_collection.py amz-data.json manifest.json report-plan.json")
    data = json.loads(Path(argv[0]).read_text())
    manifest = json.loads(Path(argv[1]).read_text())
    if manifest.get("validation") != "passed":
        raise SystemExit("Source manifest is not verified")
    plan = create_plan(data, manifest)
    Path(argv[2]).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"tasks": len(plan["tasks"]),
                      "verified": sum(t["status"] == "verified" for t in plan["tasks"]),
                      "partial": sum(t["status"] == "partial" for t in plan["tasks"]),
                      "pending": sum(t["status"] == "pending" for t in plan["tasks"])}, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
