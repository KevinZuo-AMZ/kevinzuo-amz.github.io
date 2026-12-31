"""Create demand-led Lingxing export tasks from the operator data contract.

Usage: python3 src/plan_data_collection.py amz-data.json manifest.json report-plan.json
The output is local business data. Never publish it to a public repository.
"""

import datetime as dt
import json
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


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


SNAPSHOT_REPORTS = {"inventory_snapshot", "replenishment"}
INDEPENDENT_AD_REPORTS = {"ad_campaign", "ad_search_terms", "ad_placement"}
REPORT_IDS = {report["id"] for report in REPORTS}


def report_sources(data, manifest):
    """Read verified source metadata without treating display rows as evidence.

    New reports can be registered under sources/report_sources/reportSources/reports,
    keyed by report ID or supplied as a list. Each item may itself contain a
    ``source`` object. Existing section.source objects remain supported.
    """
    sources = []
    if isinstance(manifest, dict):
        sources.append({**manifest, "scope": manifest.get("scope") or manifest.get("validated_scope", "")})
    for section in data.values():
        if isinstance(section, dict) and isinstance(section.get("source"), dict):
            sources.append(section["source"])
    for name in ("sources", "report_sources", "reportSources", "reports"):
        registry = data.get(name)
        entries = registry.items() if isinstance(registry, dict) else enumerate(registry) if isinstance(registry, list) else ()
        for key, entry in entries:
            if not isinstance(entry, dict):
                continue
            source = entry.get("source")
            item = {**entry, **source} if isinstance(source, dict) else dict(entry)
            if "report" not in item and key in REPORT_IDS:
                item["report"] = key
            sources.append(item)
    return sources


def parse_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def snapshot_time(source, now):
    """Accept a timestamp with offset, or a local date with a known timezone."""
    value = source.get("snapshot_at") or source.get("snapshot_date") or source.get("as_of")
    if not isinstance(value, str):
        return None
    if parse_date(value):
        try:
            timezone = ZoneInfo(source["timezone"])
        except (KeyError, TypeError, ZoneInfoNotFoundError):
            return None
        return dt.datetime.combine(parse_date(value), dt.time.min, timezone)
    try:
        timestamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo is not None else None


def source_ok(source, report_id, stores, start, end, independent=False, now=None, countries=None,
              require_comparable=True):
    if not isinstance(source, dict) or source.get("validation") != "passed":
        return False
    if source.get("report") != report_id:
        return False
    if not isinstance(source.get("stores"), list) or set(source["stores"]) != set(stores):
        return False
    if not isinstance(source.get("countries"), list) or set(source["countries"]) != set(countries or []):
        return False
    if not source.get("file") or not re.fullmatch(r"[0-9a-fA-F]{64}", str(source.get("sha256", ""))):
        return False
    if not str(source.get("dimension") or source.get("grain") or "").strip():
        return False
    if not str(source.get("currency") or "").strip() or not str(source.get("timezone") or "").strip():
        return False
    if independent or report_id in INDEPENDENT_AD_REPORTS:
        if source.get("independent") is not True or source.get("derived_from"):
            return False
    if require_comparable:
        if not re.fullmatch(r"[A-Z]{3}", str(source.get("currency", ""))):
            return False
        try:
            ZoneInfo(source["timezone"])
        except (KeyError, TypeError, ZoneInfoNotFoundError):
            return False
        if report_id in INDEPENDENT_AD_REPORTS:
            accounts = source.get("authorized_accounts")
            limitations_value = source.get("limitations", [])
            limitations = (limitations_value if isinstance(limitations_value, str) else
                           " ".join(map(str, limitations_value)) if isinstance(limitations_value, list) else "")
            if (not isinstance(accounts, list) or not accounts or source.get("partial_permissions") is True
                    or re.search(r"部分活动|partial (?:campaign|activity)|limited (?:campaign|activity)",
                                 limitations, re.I)):
                return False
    if report_id in SNAPSHOT_REPORTS:
        now = now or dt.datetime.now(dt.timezone.utc)
        timestamp = snapshot_time(source, now)
        if timestamp is None:
            return False
        # A date-only snapshot is acceptable only for today or yesterday in
        # the declared local timezone; a precise timestamp expires after 48h.
        if parse_date(source.get("snapshot_at") or source.get("snapshot_date") or source.get("as_of")):
            age = (now.astimezone(timestamp.tzinfo).date() - timestamp.date()).days
            return 0 <= age <= 1
        age = now - timestamp
        return dt.timedelta(0) <= age <= dt.timedelta(hours=48)
    source_start, source_end = parse_date(source.get("start_date")), parse_date(source.get("end_date"))
    target_start, target_end = parse_date(start), parse_date(end)
    return all((source_start, source_end, target_start, target_end)) and source_start <= target_start and source_end >= target_end


def create_plan(data, manifest, now=None):
    stores = manifest["stores"]
    start, end = manifest["start_date"], manifest["end_date"]
    sources = report_sources(data, manifest)
    tasks = []
    for spec in REPORTS:
        task = dict(spec)
        task.update(stores=stores, countries=manifest.get("countries", []),
                    start_date=start if spec["id"] not in ("inventory_snapshot", "replenishment") else None,
                    end_date=end if spec["id"] not in ("inventory_snapshot", "replenishment") else None,
                    snapshot_required=spec["id"] in ("inventory_snapshot", "replenishment"),
                    acceptance=["导出前后核对页面筛选", "实际下载原始文件", "核验日期/店铺/粒度/字段/页面合计", "保存文件哈希与 manifest"])
        report = spec["id"]
        candidates = [source for source in sources if source_ok(
            source, report, stores, start, end, now=now, countries=manifest.get("countries"))]
        # Prefer a full-scope report over an older active-products-only export.
        candidates.sort(key=lambda source: "仅活跃商品" in source.get("scope", ""))
        partial_candidates = [source for source in sources if source_ok(
            source, report, stores, start, end, now=now, countries=manifest.get("countries"),
            require_comparable=False)]
        if candidates:
            source = candidates[0]
            partial = report == "product_performance" and "仅活跃商品" in source.get("scope", "")
            task.update(status="partial" if partial else "verified",
                        evidence={"file": source["file"], "sha256": source["sha256"]},
                        gap="已核验活跃商品；仍需检查非活跃或抑制商品覆盖" if partial else "")
        elif partial_candidates:
            source = partial_candidates[0]
            task.update(status="partial", evidence={"file": source["file"], "sha256": source["sha256"]},
                        gap="已核验原始文件；粒度、币种、时区或广告账号权限尚未满足可比性要求")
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
