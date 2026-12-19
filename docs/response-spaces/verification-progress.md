# 2026-12-20 混合问题与停机恢复验收补记

当前线上 API、stream-api、worker 为 `fbbfe7bd`。API/stream-api 健康；
本地响应域 512 项测试通过。以下为真实运行证据，覆盖后文旧待验收状态。

FW-AT-MIX-022846 四条非 @ 消息全部入库，source_message_id 独立数为 4。
正常心跳 FILTERED，audit-j 重复告警 LINK 原问题；另外两个独立服务分别建问题。
cache-mix-a 问题 ec38f3a2-ce2d-4cd0-adb4-4d426f490696 的处理任务 SUCCEEDED，
评估回执 2026-12-19T18:34:18.778704Z，binding 为
73d462e1-c5f3-48e0-8bd7-521bb169dc7f。
index-mix-b 问题 6a044652-7eaa-4d21-8f0e-017e5b63de4c 的处理任务 SUCCEEDED，
评估回执 2026-12-19T18:33:12.627188Z，binding 为
ecc56c83-f4d8-45a8-baac-196967f70612。两条任务均完成原生终态对账。

本轮发现旧会话缓存工具 schema 未传 service_key；问题的 service_key 为 NULL，
不能把本轮正确分诊当作服务标识约束已经覆盖。`fbbfe7bd` 已部署服务端对显式
service_key=... 标记的识别：不从散文猜测服务，多个不同显式标记拒绝决策，
调用参数与明确原文不一致时拒绝；仍需部署后的真实标识回归。

FW-AT-RECOVERY-021911：停止 Worker 后发送两条普通消息，再启动 Worker。
两条全部补收入库且各一条，心跳 FILTERED，重复告警 LINK/attention=false。
audit-j 处理任务数保持 2、不同 binding 数保持 1。该测试只证明短停机恢复，
不证明超长停机、大规模分页或首次启用五分钟窗口之前的历史导入。

Runtime 配置隔离检查：限定用户目录扫描 66 个文件，发现旧监听应用在
/home/flowweave/.lark-cli/config.json 的 keychain 引用。已在 Runtime 外的
受保护目录备份后原子移除该应用配置，保留另外一个应用配置；复扫无监听
应用标识，未发现监听相关环境变量。没有读取或输出秘密值。
这是有限范围配置检查，不证明所有缓存、历史文件或 keychain 存储均已清除。

仍未闭环：历史原生会话连接迁移、旧失败事件和任务的正式恢复入口、部署后
显式服务标识回归、完整页面回归及更全面的隔离核对。整体目标仍未完成。

---

# 2026-12-20 普通消息历史补收实测

线上 API/stream-api/worker 已部署 `499cc2d7`。全响应域 506 项测试通过。
固定窗口分页和 SQLite 持久检查点按空间/群隔离；入库提交后才推进页游标。
重启后使用已保存覆盖时间，不用新的 bootstrap 时间跳过停机区间。
首次启用仅回看五分钟，后续窗口保留三十秒重叠；这不等于无限历史导入。

FW-AT-HISTORY-01/02 两条消息均不带 @，webhook 返回成功，均经补收入库。
INFO 心跳 FILTERED；audit-j 重复告警 LINK_ISSUE，requires_attention=false。
两条消息对应两个独立 source_message_id；历史重复扫描未增加记录数。
这证明当前测试群的普通文本消息可通过历史补收进入处理链路，
不能据此宣称飞书长连接已经推送所有普通消息。

剩余必须验证真实断线重启补收、历史会话连接迁移、旧失败任务恢复、
多问题并发及隔离审计。目标未完成。

---

# 2026-12-20 八条突发重复消息验收

已部署 `7a273b15`，API/stream-api 健康，Worker 运行。
FW-AT-BURST-020809 共 8 条带 @ 的消息，发送持续约 2.2 秒，全部 webhook
成功，数据库保存 8 个独立 source_message_id；未将源消息丢失解释为去重。
最早/最晚接收时间为 2026-12-19T18:08:10.610664Z / 18:08:17.833565Z。

批次 9d01f3fa-16e5-4f03-b8b6-ce3e00eec881 一次包含 8 条事件，
created_at=18:08:34.461745Z，updated_at=18:09:24.016398Z，SUCCEEDED。
该批次创建至业务完成约 49.6 秒；最早事件接收到批次创建约 23.9 秒，
说明实际端到端等待包含 Worker 扫描周期，不能声称 5 秒内必定开始。

8 条均 LINK 同一 audit-j 问题且 requires_attention=false，最终证据版本 10，
关注/已评估版本仍 2/2；处理任务总数保持 2、distinct binding_id 为 1。
本次证明这一组突发重复消息无漏收、不重复建问题、不重复派发；不代表
非 @ 消息、更多不同问题或更高负载的完整性已通过。

---

# 2026-12-20 新连接身份两轮真实闭环

本节覆盖下方历史待验收状态。线上服务为 `c53397a5`，业务库 head 为
`0232_response_mcp_connections`。新表已核对 RLS 与 FORCE RLS 开启。

`83c6a1f1` 将连接身份与任务授权分离：稳定连接凭据只允许 MCP 握手，
业务调用必须指定 batch_id/work_id 并通过独立任务授权、绑定、原生会话、
目录版本、能力 digest 与有效期校验。历史任务凭据只能保留原任务权限，
不会被解释为后续任务的连接凭据。479 项响应域测试通过。
`c53397a5` 补齐分诊缺回执收口；23 项定向测试通过，真实 H-01 已由
CLAIMED 转 REVIEW，对应批次 FAILED/RESPONSE_TRIAGE_COMPLETION_MISSING。

真实 J-01/J-02：
- J-01 创建 audit-j 独立问题 369300b5-9f83-4c88-b5fd-d1855b130471。
- J-02 影响扩大正确 LINK 同一问题，保留初始证据并追加版本 2。
- 两个分诊批次共用会话段 2ae8d101-3188-4a9a-a071-ada230e587ab，
  两个批次均 SUCCEEDED，未再发生 MCP 401。
- 处理任务 fd415632-2c99-42a9-b773-1ce1ec764adc：SUCCEEDED，
  evaluated_at=2026-12-19T17:58:03.613832Z，目标关注版本 1。
- 处理任务 903b3e7d-83e2-474d-99ef-f608b052d718：SUCCEEDED，
  evaluated_at=2026-12-19T18:00:51.120821Z，目标关注版本 2。
- 两轮同一 binding 5cd44d46-84d0-418d-8c38-80d5b56fa287；
  最终 evidence_version/attention_version/reviewed_attention_version=2/2/2。
- 第一轮执行中收到的新证据没有打断该轮，完成后由调度器追加第二轮；
  原生正式工具事件显示问题独立目录中进行了本地代码实现和测试。

这些结果证明新连接身份的两轮接续闭环，不证明所有要求已完成。
剩余：普通非 @ 群消息接收完整性、历史 MCP 会话连接迁移、旧失败事件恢复、
独立问题误关联防护、更多突发/重启恢复验收及 Runtime 历史 CLI 凭据隔离审计。

---

# 2026-12-20 真实群消息回归（未通过整体验收）

本节覆盖下方历史状态。当前 Windows/WSL API、stream-api、worker 已部署
`456e0b3b`；Web 设置拆分已部署 `f65464e3`。业务库已有 0231 迁移。

- `fdd3ee35`：原生轮次结束却没有评估回执的处理任务，明确 FAILED /
  RESPONSE_HANDLER_EVALUATION_MISSING，不再永久 RUNNING，不伪造成功。
- `1164c5c4`：处理任务允许向 ready/finished 原生会话追加新用户轮次；
  不直接调用 /run 重启旧轮次。真实接续沿用原 Binding 并成功进入 RUNNING。
- `456e0b3b`：完成分诊批次后 ready/finished 回到 WAITING，允许同一天复用
  会话；保留日切、暂停、活动批次与配置版本栅栏。真实跨批次复用仍需验收。
- 本轮定向状态、授权、完成和接续测试共 52 项通过；列表服务端搜索、分页、
  Tab 查询恢复的 Playwright 用例通过（受控 API 夹具，并非真实后端 E2E）。

新监听应用的认证、群历史读取、长连接 endpoint 获取均成功。
FW-AT-D010347 四条普通消息 webhook 全返回成功，也全部能从目标群历史读取，
但没有 SDK 回调和入库，不能宣称全群消息监听通过。
FW-AT-E-01 的 @机器人消息成功回调、入库、分诊、新建问题和启动处理。
FW-AT-F 四条 @消息全部入库：三条通过规则；一条 INFO 被过滤。
三条通过规则的消息在同一个分诊批次中处理；重复和升级告警均 LINK 到
catalog-d 的同一问题，重复 requires_attention=false，升级为 true。
但 inventory-f 独立服务消息被模型错误 LINK 到 market-service；判定失败。
FW-AT-G 三条突发 @重复告警全部入库并分诊为 LINK_ISSUE。

真实处理接续暴露授权缺陷：更新 OpenHands conversation secrets 后，既有 MCP
客户端仍使用初始化时展开的旧请求头，401，最终缺少评估回执。
两个旧 UNKNOWN 任务仅在核对旧失败码为 CONVERSATION_FINISHED、且正式
AgentMessageSubmission 不存在后，显式重排同一 work/binding；追加成功，
但 MCP 授权刷新失败，最终 FAILED；不能把成功投递等同业务处理成功。

固定 source lock c281b6b0088fa4c33a4e9707f5b1ac5b8e0a06c5 的
LocalConversation.update_secrets 仅更新 Secret Registry；MCP config 在初始化时
expand_mcp_servers，既有客户端不会随 Registry 更新。下一步必须修复正式
原生 MCP 刷新契约，或设计独立且严格隔离的连接认证/业务授权；不得通过接受
已撤销旧任务凭据、伪造回执、读取文本推断成功或换新会话掩盖问题。

整体验收剩余：普通群消息接收完整性、跨批次分诊授权刷新、处理原会话接续
与完成回执、独立问题误关联防护、故障恢复、Runtime 历史 CLI 凭据隔离审计。

---

# 响应空间验证进度

## 处理评估回执与原生运行收口

处理任务以 `evaluated_at` 记录 Agent 完整读取冻结证据后的业务评估回执。
授权撤销不代表评估成功；原生 readiness 的独立轮询只有在回执存在时才能
释放活动任务。Worker 启动及周期扫描补齐丢失的轮询意图，不覆盖既有失败任务。
迁移 0230 不把历史授权撤销推断成评估成功，降级保护已有回执。

本地验证：响应空间 237 项单元测试通过，Alembic 唯一 head 为
`0230_response_work_evaluation`。已在 Windows/WSL 无网络、无业务挂载的临时 PostgreSQL 中执行 0219→0230 升级 SQL；业务数据库尚未迁移。

## 尚未完成的整体验收

专用环境的完整绑定、持久消息采集进程、处理会话增量继续、真实页面 API
接入、Windows/WSL 发布与飞书群端到端验收仍需完成。
不得以本地单元测试替代真实接入、原生 Agent 和调度链路验收。

## 同一问题新证据的原会话接续

新增证据时，调度器仍为同一问题准备新的 attention/evidence 快照与任务，
但沿用问题的 primary Binding。只有该问题最早的处理任务可以创建原生会话；后续
任务在同一个原生会话 idle 且 ready 时，通过共享消息投递账本追加任务通知，
上下文仍由 Agent 使用问题/证据 ID 工具读取。运行、暂停、未知 readiness 均等待，
不打断或自动恢复。提交前即持久化任务状态与绑定；投递结果不明时只对账原生事件，
不重发。模型/推理配置与现有冻结会话不符则拒绝隐式变更。

局部验证：接续路由、已送达采用、歧义投递等待与原生幂等身份定向用例通过。
仍需后续覆盖 DB/真实 Runtime readiness、MCP 权限轮换和群消息完整流程。

## 专用终端接入方案约束（实施中）

已确认终端 CLI 的事件订阅对同一 App 存在全局 online instance 竞争；不能按空间各启一个
consume 进程。最终采集拓扑需要终端级唯一订阅者、本地 WAL spool、按已绑定空间的群 ID
扇出并独立确认，而不是 N 个空间订阅同一个 App。并发服务端 Worker 也必须用受管锁/租约
避免重复运行该订阅者。单空间受限 API 凭证、配置绑定和 Provider 受管命令仍需配套完成。


## 隔离 PostgreSQL 实跑验证

2026-12-19，使用 Windows/WSL 主机现有 PostgreSQL 镜像的固定 image ID，
创建无网络、tmpfs 数据目录、无业务卷的临时容器；完整执行 0219→0230 的
升级 SQL。最终 head 为 `0230_response_work_evaluation`，14 张响应域表均
创建并启用 RLS/FORCE RLS。临时容器已回收，业务库未修改。

另一次独立临时容器使用 NOSUPERUSER/NOBYPASSRLS 角色验证 response_spaces：
owner-a、owner-b 各仅能读取自己的行；跨 owner 插入被拒绝；空用户上下文
读取为零行。该验证仅覆盖空间主表的权限行为，不证明其余 13 张表、API、
真实 Native Runtime、消息采集和调度链路已验收。

迁移保护检查已从 Python 查询改为 PostgreSQL DO 断言；检查历史 Webhook
引用时事务内临时打开 flowweave.bypass 并恢复原值，避免 FORCE RLS 隐藏
历史记录。完整升级 SQL 生成成功；历史有数据的阻止升级分支仍需实测。

## 已提交前端与当前发布状态

`8409eaf4` 接入正式响应空间、触发器、配置、问题、事件、证据链和会话定位
API；两项受控 API 夹具浏览器用例验证配置草稿与连续版本保存、关联事件
独立弹窗、分页和原始事件读取。它们不代表真实后端或飞书端到端通过。
`bc95d5b9`、`26a79a0` 分别修复 Provider 与 Docker 挂载层对专用目录的
准入；临时文件目录挂载契约通过，真实响应容器尚未创建验收。

业务栈仍未发布这些响应功能提交。专用终端 CLI bot 身份已验证，但事件
consume 探针返回 validation/failed_precondition；现有未知订阅者未停止。
当前 API 为局域网入口，飞书公网回调可达性未成立。消息持久采集、真实
模型分诊、原问题增量续处理、多问题突发效率与故障恢复仍未完成。
