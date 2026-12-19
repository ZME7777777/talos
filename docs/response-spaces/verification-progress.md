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
