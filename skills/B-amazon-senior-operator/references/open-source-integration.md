# 八个开源项目的接入评估

核对日期：2026-12-30。许可证来自各 GitHub 仓库元数据；使用前仍应检查具体版本及其依赖许可证。项目 Star/Fork 随时间变化，不作为选型依据。

| 项目 | 许可证 | 与本工作台的关系 | 当前落实状态 |
| --- | --- | --- | --- |
| [eCommerce-Skills](https://github.com/nexscope-ai/eCommerce-Skills) | MIT | 其[亚马逊利润测算](https://github.com/nexscope-ai/eCommerce-Skills/blob/main/profit-margin-calculator/profit-margin-calculator-amazon/SKILL.md)和[增长策略](https://github.com/nexscope-ai/eCommerce-Skills/blob/main/ecommerce-growth-strategy/SKILL.md)提供分析流程；本 skill 已吸收单位经济、增长杠杆和库存约束方法，未复制其代码或固定阈值 | **方法接入**；A 已用已验证商品表现生成销售、订单毛利润和库存观察卡，但费用桥仍缺独立利润数据 |
| [SP-API Models](https://github.com/amzn/selling-partner-api-models) | Apache-2.0 | 官方接口模型，作为未来 Reports、Catalog、Listings 等 API 字段与版本的校验基准 | **选型完成，未接通**；无授权凭据 |
| [Python Amazon SP-API](https://github.com/saleweaver/python-amazon-sp-api) | MIT | 当前管线是 Python，适合未来以最小权限获取授权店铺的订单、报表和库存 | **候选连接器，未接通**；须具备 SP-API 应用与卖家授权 |
| [Awesome Amazon Seller](https://github.com/ScaleLeap/awesome-amazon-seller) | CC0-1.0 | 工具导航，用于查找互补数据源；它本身不是运营数据引擎 | **资源索引**，不作为运行时依赖 |
| [Selling Partner API PHP](https://github.com/jlevers/selling-partner-api) | BSD-3-Clause | 与 Python 客户端覆盖相近，适用于 PHP 服务 | **评估后暂不接入**；当前工作台无 PHP 服务，双客户端增加维护与口径风险 |
| [Python Amazon AD API](https://github.com/denisneuf/python-amazon-ad-api) | MIT | 未来授权后获取广告活动、搜索词、投放位置报表，匹配广告增量模块 | **候选连接器，未接通**；需 Amazon Ads API 凭据及账户权限 |
| [SP-API Samples](https://github.com/amzn/selling-partner-api-samples) | MIT-0 | 官方授权、报表下载和测试示例，未来用于对照请求、限流、失败重试 | **实施参考，未接通** |
| [Amazon Ads MCP](https://github.com/KuudoAI/amazon-ads-mcp) | MIT | 在广告 API 获批后供 Agent 查数；其工具也可能写入投放设置，必须按账号权限和用户规则隔离 | **候选 Agent 连接器，未接通**；当前没有 Ads 授权和可用连接 |

## 可立即使用的能力

- B skill 使用开源方法对销售、单位经济、库存和增长路径做分析；分析所需字段由运营问题决定。
- A 已有本地导入、来源校验和证据卡。已核验的领星产品表现报表可以产生单一来源观察；不能用该表的订单毛利润替代独立结算利润，也不能把其中广告汇总当搜索词报告。
- C skill 可在无 API 时按实际页面定位、核对筛选、下载并对账；网页操作仍需当前会话具备电脑操作能力。

## API 获批后的接入门槛

1. 由用户确定店铺和广告账户授权范围；凭据放在本机安全存储，不提交 GitHub Pages 或公开仓库。
2. 对照官方模型和示例实现只读报表获取，记录时区、币种、站点、报告类型、请求与完成时间、归因窗口及文件哈希。
3. 对新 API 数据与同周期领星报表做店铺集合、唯一键和合计对账；未对齐则保持双源，不覆盖已核验数据。
4. 写入广告、价格、库存或 Listing 前，由用户给出明确规则、权限边界、审批与回滚条件；当前项目不执行这些写入。
