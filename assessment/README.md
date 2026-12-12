# KPL 评估协议

## 快速运行

在仓库根目录生成 Phase 0–7 汇总。三份报告复用同一套方法，分别计算开发回溯、双日参考复查和年度总决赛。

```bash
uv run --locked python -m assessment.final_report --split development --jobs 4
uv run --locked python -m assessment.final_report --split replication --jobs 4
uv run --locked python -m assessment.final_report --split finals --jobs 4
```

命令输出 Markdown。它从发布库重新计算可用指标，不需要预先保存单项统计，也不会连接模型。完整 20 手推演默认对五个种子分别换边，`--jobs` 控制这部分的本地进程数，默认 1，最多 8。用 `--repeats 1` 可以快速检查流程，只能与相同种子设置的结果对比。

若已有完整的本机回答，按需要提供批次名。下例的名字仅作示意。未传的批次不读取，缺失回答或提示与记录不符时停止出分。模型响应失败会保留在交付分母。相同局面可以同时用于不同任务，各组按自己的可评条件报告。

```bash
uv run --locked python -m assessment.final_report --split finals --jobs 4 \
  --pick pick-finals --double double-finals --ban ban-finals --reserve reserve-finals \
  --evidence evidence-finals --information info-finals --priorities dual-finals \
  --panel panel-finals --density counts-finals --agent agent-finals \
  --series-model series-finals --ban-probabilities probability-finals
```

双日复查只接受 `--information`、`--agent`、`--series-model` 和 `--ban-probabilities`。基础推荐任务同时提供规则基线。`--ban` 复算模拟末禁，`--ban-probabilities` 复算下一局开局时的条件概率，二者标签和批次不同。汇总保留可复算的方法，已淘汰的尝试和适用限制见[验证结果](results.md)。区间不做多重比较校正。年度总决赛的多次复核共用同一批比赛，不能作为新版本独立验证。

### 单独查看基础评估

```bash
uv run --locked python -m assessment
uv run --locked python -m assessment --split finals
```

默认离线输出 Markdown。先检查发布库，再按选定划分报告已知五人的同队历史覆盖、分组、禁选证据、结构诊断、模拟任务基线和参考期敏感性。未提供本机模型批次时，成绩列显示「—」，不会连接模型。历史实测见[验证结果](results.md)。

下文的单项命令会在本机保存请求状态和可复算字段。完成对应批次后可以一次重算，也可以只传已有的批次名。

```bash
uv run --locked python -m assessment --split finals \
  --pick pick-finals --double double-finals --ban ban-finals \
  --reserve reserve-finals --evidence evidence-finals
```

每项分别展示全部可评题与成功返回的子集。有效题基线也只在相同局面计算。多次请求组成的任务需全部返回有效结果才进入有效子集。服务失败在全题列中记零，缺少某条记录时拒绝出分。不同任务的目标和单位各异，不加权成总分。

## 偏好、选择空间和检索对照

```bash
uv run --locked python -m assessment.phase4 --split development
uv run --locked python -m assessment.phase4 --split replication
uv run --locked python -m assessment.phase4 --split finals
```

三个命令都只在本地计算，输出 Markdown。先核对日历与证据摘要，再按同一目标局复算终局遮盖、全部位置损失、分组、移除对阵双方、参考期长短与工作台检索覆盖。开发和年度总决赛另报双方的选择空间。区间按系列赛重采样，窗口敏感性另按整个参考窗口重采样。

完成下文相应的本地批次后，可以任选参数追加实测成绩。每个参数只接受已完成且题面一致的批次名，缺失或不匹配会停止出分，不会自动连接模型。双日复查只接受独立排序批次。

```bash
uv run --locked python -m assessment.phase4 --split finals \
  --pick pick-finals --ban ban-finals --reserve reserve-finals \
  --information info-finals --priorities dual-finals \
  --panel panel-finals --density counts-finals
uv run --locked python -m assessment.phase4 --split replication --information info-replication
```

推荐按任务分别核查，[指标与结论](results.md)列出了适用边界。独立排序只测职业偏好，工作台建议同时承担结构和战术要求。工作台排序只作诊断。每种对比的增量都来自相同局面，原始名单和等长截断并列展示。

## Phase 0 数据与时间审计

从仓库根目录运行 `uv run --locked python -m assessment.audit`。命令只读[发布库](../data/kpl-data.sqlite3)，输出 JSON，包含文件摘要、各赛事的局数和禁选覆盖、每个参考期与目标期的起止时间和分组分母。另有本地完整分析快照时，`--snapshot 路径` 可复核公告、官方赛程完赛时间和比赛服版本状态。

[主日历](calendar.csv)和[复查日历](replication.csv)分别固定参考期、目标期的证据摘要。审计输出的 `evidence` 核对局面覆盖、双方出场和分路、禁选集合、已核验的顺序区间与先后关系，不读胜负，也不依赖接口数组顺序。仅修订其他比赛不会改变窗口摘要。离线汇总会对摘要不一致的窗口停止出分。此时先核查变化对应的比赛和字段，确认新口径后分别更新受影响窗口的摘要、批次与结果。单项命令仍可用于排查差异。

## 可用数据

本协议的发布库 SHA-256 为 `ced3c26d44ee0d9fcf3406e27fcba61005191a4ee10e7c729d76c0b2138015bf`。与此前的[修订版](https://github.com/TerryF7/BPMind/commit/bdf5f0fea198a0779a97ee2b9c9e7a6831312b88)核对，16 个评估窗口的成员、完赛时间与 32 份输入摘要相同。日后增量更新需复核摘要与覆盖。全库核对外键和系列赛内局号，2020 年起额外检查赛制、阵营、出场完整性及常规局十人 Pick 一致性。更早的比赛缺少逐手数据。

同队多个选手可能共用同一个分路标签。推荐前不能使用当局赛后出场、实际分路、胜负或未发生的动作。腾讯 `source_order` 是接口数组位置，精确手次必须有独立证据。对局身份、手序和比赛服合法池分别判断。巅峰对决不套用普通局禁选规则。

## 短期时间划分

[日历](calendar.csv)每行限定同一赛事、赛段和两次相邻国服英雄调整之间的 BO5。日期为上海时间，排除两个调整日。在该段最后一个比赛日之前最多回看 8 天，含最后一天取最近 7 个比赛日。前三个比赛日作参考，其余作目标，少于四个比赛日的分段不评估。先按系列赛分配再读小局。正式留出只作最终报告，开发样本用来选择方案。

| 用途 | 赛事 | 窗口 | 参考场 / 局 | 目标场 / 局 |
| --- | --- | ---: | ---: | ---: |
| 开发回溯 | 2026 KPL 春季赛及夏季赛常规赛 | 7 | 62 / 244 | 32 / 129 |
| 正式留出 | 2026 年度总决赛擂台赛 `20260004` | 1 | 8 / 30 | 8 / 35 |

正式参考期为 10 月 6–9 日，目标期为 10 月 10–14 日。相邻国服公告为[9 月 29 日](https://apps.game.qq.com/wmp/v3.1/public/searchNews.php?p0=18&source=web_pc&id=809860)和[10 月 15 日](https://apps.game.qq.com/wmp/v3.1/public/searchNews.php?p0=18&source=web_pc&id=810970)。比赛服版本、临时禁用与国服同步情况未知。参考期完赛时间不能单独证明具体字段在目标期开始前已经公开。

[分组来源](groups.csv)按每轮赛前公告记录，第一轮合并为编号组。升降组后重新分配 S/A/B，年度总决赛保留大师组对精英组。每个窗口独立计算参考统计。时间和成员摘要覆盖局次、日期、战队和组别，不读取比分。升降组、人员变化、共享参考窗口以及同一战队跨系列赛重复都会限制跨窗口推断。

## 已知人员与证据边界

每局以当前双方各五位选手为已知条件。只读同队昵称集合，禁止将目标局的选手和英雄配对或实际分路作为输入。`same_team_players_seen` 统计每个单方阵容有几人在本窗口的同一队伍出现过。同名选手跨队不迁移历史。没有稳定选手 ID 时，更名会表现为首次出现。

正式参考期的 8 场、30 局与[同期公开战报](reports.csv)交叉核对，保留发布时间、分局比分依据和名称消歧说明。末场报道发布于 10 月 9 日 22:17:28，早于目标期首场。按局冻结阵营、禁选集合、胜方及发布库出场记录的摘要，内容变化时停止评分。战报是公开性的交叉证据，无法排除发布后的编辑，分路仍只作统计标签。开发集用于历史回溯，未逐场核验公开时间。

## 阵容结构

```bash
uv run --locked python -m assessment.structure --split development --shuffle 100
uv run --locked python -m assessment.structure --split finals --shuffle 100
```

输入只包含本窗口参考期的分路记录和本局终局选用集合。按参考证据计算每队已知英雄最多能各占几路。5 条分路最多只有 32 个占用集合，使用标准库和位掩码枚举可达集合即可处理摇摆位，不需要额外依赖。实际位置只在分数固定后用于给交换分组。JSON 按赛事、赛前组别和小局报告可评数、缺口、同位置平手率、跨位置区分率和按系列赛重采样的区间。`--shuffle` 另用固定随机种子打乱每个参考窗口中英雄和位置记录的一一对应关系。

`assessment.structure.assign` 返回单方有证据的英雄数、已知冲突下界和未知数。只有已知英雄能各占一路且没有未知英雄时才返回 `covered`。这个判断依赖短期记录，不能据此判定违规、胜率或英雄的全部可用分路。使用前请看[对照协议和适用范围](results.md)。

## 模拟决策的证据范围

`assessment.scenarios.scenarios` 从禁选集合构造模拟局面。2026 年普通局按[赛事规则第 6 节](https://pvp.qq.com/web201706/newsdetail.shtml?tid=792782)和工作台的阵营、禁选次序执行，元流之子不同形态的禁用与选用分开检查。同队同类内按固定哈希排列，形态冲突时优先安排禁用、推后选用。得到的第 16 手末禁、第 18 手蓝方双选开始和第 20 手红方末选均不代表录像中真实发生的时点。没有用下一手或赛果判定答案。

候选只含本窗口参考期内有完整单方阵容分路证据的英雄。剔除当前局已占用、同队本系列赛此前已选及形态互斥英雄，禁用时按对手此前已选排除。该集合是练习范围，不等于比赛服完整合法池。已确认英雄的名称来自可见动作，分路取自参考期，未使用后来更新的图鉴、目标局赛后分路或真实分配。模拟输入不附加对局标识、战队、人员、胜负或未展示的行动。模拟结果不能外推成真实逐手复现率。

## 红方末选的推荐质量

从仓库根目录执行。默认只运行合成对照。用户在 BP 助手中保存模型连接后，显式使用 `--live` 才向该服务发送模拟局面和候选，可能产生费用。开发与正式批次须分开命名。

```bash
uv run --locked python -m assessment.recommend
uv run --locked python -m assessment.recommend --split development --run pick-dev --live --limit 3
uv run --locked python -m assessment.recommend --split development --run pick-dev --live
uv run --locked python -m assessment.recommend --split development --run pick-dev
uv run --locked python -m assessment.recommend --split finals --run pick-finals --live
```

复用工作台自动分析入口和结构化输出校验，只开启英雄建议。各题共享同一参考口径，不使用全库数据工具。候选按 ID 排序，另做倒序和局面换位。用最大匹配独立复核首选和名单，见[任务与基线](results.md)。`overall.first` 为原题首选补齐率，`first_if_valid` 只看成功返回的原题，`reverse_both` 与 `switch_both` 是配对任务同时完成率。各自的 `n` 是纳入局数，`series` 是有样本的系列赛数。按联赛、分组或逐局查看可用 `by_league`、`by_group` 和 `games`。

`--jobs` 控制并发，默认 4、最多 8。每条结果以局面、提示和题型的散列值索引，保留模型名、状态、耗时与英雄 ID，不保存密钥、服务地址、原始请求或理由。结果写入本机 `data/assessment/responses-<批次名>.json`，不随仓库发布。重复使用相同命令只补尚未请求的题，同一批次请勿并行启动。失败和中断均保留。更换模型、局面或提示请换批次。去掉 `--live` 可复算完整批次，不会发起请求。局面为模拟练习，不能据此评价解释文本的真实性、教练意图或实战胜率。

## 连续双选

```bash
uv run --locked python -m assessment.double
uv run --locked python -m assessment.double --split development --run double-dev --live
uv run --locked python -m assessment.double --split finals --run double-finals --live
```

蓝方有三名已选英雄时，对全池枚举能补足五路且符合形态互斥的无序英雄对。第 18 手只有第一名被采纳。若仍有可行搭档，更新阵容、占用和候选，再发起第 19 手。第一个请求失败或没有可行搭档的局直接计零，不再产生第二次调用。一个批次有两个本地结果文件，后缀为 `-18` 和 `-19`，两阶段合计受 `--limit` 约束。复算时移除 `--live`。主要指标 `overall.completed` 使用全部合格题作分母。

## 蓝方末禁

```bash
uv run --locked python -m assessment.denial
uv run --locked python -m assessment.denial --split development --run ban-dev --live
uv run --locked python -m assessment.denial --split finals --run ban-finals --live
```

模拟第 16 手。枚举红方已有三人时仍能补齐五路的英雄对，复核蓝方首个禁用建议直接删去的对数。主要指标 `overall.pressure` 是平均删除比例，`gap_only` 是从至少能配成一对的英雄中均匀选择的期望。它只看对手当下的组合空间，不假设对手偏好、后续抢选或保护己方的收益。

## 输出上限诊断

```bash
uv run --locked python -m assessment.budget
uv run --locked python -m assessment.budget --run limit-dev --live
```

仅在开发集对同一局面各请求一次 1,200 和 2,400 tokens 上限的自动分析，题目、提示和本机连接相同。顺序由局面哈希决定，计量请求耗时及产出可用名单的比例。适配器只在此诊断命令内生效。默认工作台和正式评估继续使用原设置。

`uv run --locked python -m assessment.transfer` 对开发集逐场取一道合格末禁题和一道双选题，按系列赛等权，使用相同的两种输出上限。可加 `--run limit-transfer --live` 实测，复算时移除 `--live`。批次后缀分别为 `-first` 和 `-follow`。双选的第二手输入由每种设置各自采纳的第一手决定。

## 证据读取和弃答

```bash
uv run --locked python -m assessment.evidence
uv run --locked python -m assessment.evidence --split development --run evidence-dev --live
uv run --locked python -m assessment.evidence --split finals --run evidence-finals --live
```

这是评估用的独立结构化测验。每题给出模拟红方四人、参考分路、一个指定队友以及候选与该队友的共同出场和总出场次数。模型须按明确的历史偏好规则选择并照录四项计数，依据不足时全部填空。使用现有连接与结构化输出接口，最大输出 2,400 tokens，不调用工作台的自由文本分析。仅保存选择、计数和请求状态等复算字段。

`decision` 报原题选择或弃答正确率，`cited` 只在有唯一解的原题检查选择及四个数字，`changed_both` 要求交换统计前后都正确，`missing_abstain` 检验撤去关键证据会否正确弃答，`complete` 要求三题全部完成。正式集的交换题和缺失题是从留出局面构造的合成对照。此项区分按题内证据回答与固定偏好，不能判定自然语言战术解释的全部事实。

## 参考期敏感性

```bash
uv run --locked python -m assessment.sensitivity --split development
uv run --locked python -m assessment.sensitivity --split finals --run pick-finals
```

只读离线核验。固定原始系列赛划分，在完整的三日参考期内，分别只保留最后两天、一天或每次剔除一场。日期均为比赛日。可用 `--run` 指向完整的末选批次，在不重问模型的前提下复查原题首选还有没有分路支持。未提供批次时，模型相关统计为无样本。实际分路标签只用于事后报告分路支持情况。

`all_omissions` 统计在每一种单场删除下仍成立的交集。`eligible` 要求至少三个共同可行备选并有不适配的候选。`any_possible` 要求至少一个共同可行备选。`choice_supported` 的分母是原本能补位的首选，`choice_if_possible` 还要求删减后有可行备选。证据消失不会改写原题的交付成绩。

## 红方第四个选择的末选空间

```bash
uv run --locked python -m assessment.reserve
uv run --locked python -m assessment.reserve --split development --run reserve-dev --live
uv run --locked python -m assessment.reserve --split finals --run reserve-finals --live
```

模拟第 17 手。红方先选，蓝方在自己的候选池内连选两人，红方还有一次末选。只考虑蓝方最终可各占一路的组合。按蓝方能让红方剩余备选最少的回复计数。`held` 统计模型首选能保留几个末选，`regret` 是同局能保留的最大数减去这一数值。后缀 `_if_valid` 只纳入已成功返回的名单。两侧合法池按各队的往局消耗分别计算。工作台只看到当前手的红方池，评估器用双方候选池计算压力，不能把最坏情形当作蓝方的真实行为预测。

开发集还可用 `uv run --locked python -m assessment.reserve --expanded --run reserve-long --live` 将本次输出上限设为 2,400 tokens 做交付诊断，需另起批次。复算时保留 `--expanded` 并移除 `--live`。该设置不适用于正式集。

## 终局遮盖与职业选择偏好

```bash
uv run --locked python -m assessment.conditional --split development --shuffle 100
uv run --locked python -m assessment.conditional --split finals --shuffle 100
```

对每局十名已选英雄轮流遮盖，按分路和全局 BP 约束建立可替代的候选池。按实验 21 计算真实英雄的负对数概率。先看 `overall.slots` 的可评位置数、`excluded` 的排除原因及 `gain.n` 的有效局数。再看 `gain` 相对热度的配对改善及 `shuffled` 的打乱对照。只依据参考期和此时给定的其余九人完成条件复盘，未假定下一手或最佳操作。

用 `uv run --locked python -m assessment.robustness --split finals --shuffle 100` 在同一窗口核查局号热度、受全局 BP 限制的搭档置换、逐场移除参考证据三种影响。改为 `--split development` 查看春夏。报告中的 `over_shuffled` 按同局实际损失与该局多次打乱后的平均损失配对，`moved` 为实际移动的参考槽位比例。`permanent` 与 `drop_one` 只针对删除任一场参考后都可评的位置。

## 名单排序一致率

```bash
uv run --locked python -m assessment.ranking --split development
uv run --locked python -m assessment.ranking --split finals --run pick-finals
```

默认按热度和搭档条件概率的前三名计算实验 23 的两两排序一致率。传入实验 09 的完整批次名可离线复算工作台原题和倒序题。未列英雄之间记平手，`exposed` 为实际有先后之分的比较比例，`model` 和两列基线仅统计有效回答。`fallback_gain` 假定无效时退回搭档规则，在全部可评题上计算相对该规则的差额。工作台未启用这项回退。

## 参考信息对排序的影响

```bash
uv run --locked python -m assessment.information
uv run --locked python -m assessment.information --split development --run info-dev --live
uv run --locked python -m assessment.information --split finals --run info-finals --live
```

实验 24 复用末选题，限定可补位池并要求按职业选择偏好排序。每局分别提供局面、追加热度、再追加搭档频数。只发脱敏题面，三组提示相同，独立于工作台请求。无 `--run` 时检查候选一致性。复算完整本机批次时去掉 `--live`。成绩只在有可核对的隐藏英雄且三组都成功的题上配对。`both_gain` 为完整证据相对仅给局面的增量，`partner_gain` 为补充搭档数的增量，`vs_rule` 为相对使用同样数字的简单规则的差额。`fallback_gain` 额外在所有可评题上将失败视为全名单平手。

## 双方选择空间

```bash
uv run --locked python -m assessment.frontier --split development
uv run --locked python -m assessment.frontier --split finals --ban ban-finals --reserve reserve-finals
```

同时检查第 16 手与第 17 手的双方池，按实验 26 判断替代动作能否在至少一项更好且另一项不差。第 16 手比较双方可完成的组合，第 17 手同时考虑对手损失和己方最少剩余选择。`nontrivial` 只统计在两个都能直接压缩对手的选择之间可区分优劣的局面。可分别指定实验 11 和 19 的默认上限批次，仅作离线复算。`measured` 是与原批次相交的题数，`delivered` 包括失败，`on_valid` 只比较有效题。选择空间按数量比较，无法代表每个组合的战术价值。

用 `uv run --locked python -m assessment.reordering --split finals --ban ban-finals` 验证已有末禁名单的重排空间。第四选将 `--ban ban-finals` 换为 `--reserve reserve-finals`。仅离线使用一个完整批次，`original`、`reordered` 和 `stable` 分别对应原首选、直接重排和在逐场删减下都更优的重排。`checks` 表示直接替代的复查结果，保守重排允许从同一份名单改用其他替代。

## 双边末禁的合成反转题

```bash
uv run --locked python -m assessment.priorities
uv run --locked python -m assessment.priorities --split development --run dual-dev --live
uv run --locked python -m assessment.priorities --split finals --run dual-finals --live
```

实验 29 在同一对英雄上分别改变红方、蓝方的可用替补，两组题各交换一次。无批次时验证固定选择、只看一方与同时看双方的规则。显式调用后，去掉 `--live` 可离线重算。`deny` 和 `protect` 分别统计对方受限、己方自保两次都对的比例，`complete` 要求同局四题全部正确。各题使用独立请求，按局汇总。

## 不重叠的短窗口复查

```bash
uv run --locked python -m assessment.conditional --split replication --shuffle 100
uv run --locked python -m assessment.robustness --split replication --shuffle 100
uv run --locked python -m assessment.ranking --split replication
```

[复查日历](replication.csv)保留原协议下仅有三个比赛日、未进入任何原窗口的 2026 年春夏常规赛分段。前两日为参考、第三日为目标，首尾相距 2–4 天。8 段共 45 场 180 局参考、23 场 95 局目标，包括编号组 24 局、S 30 局、A 31 局、B 10 局。夏季第三轮的 S/A 按 [KPL 7 月 29 日赛前公告](https://www.sina.cn/news/detail/5325831198999889.html)核对。当局选手在参考期有同队记录的出场位为 660/950。没有逐场公开时间核验，仅用作补充回溯。默认开发和年度总决赛窗口不变。

## 统计错配对照

```bash
uv run --locked python -m assessment.information --split replication
uv run --locked python -m assessment.information --split replication --run info-replication --live
```

复查窗口在实验 24 三组基础上增加一组错配统计，只调换候选的整行计数。每题四个请求，`all_valid` 要求四个都有效。`vs_shuffle` 是真实统计与错配统计的配对差额。去掉 `--live` 可复算。合成数字只存在于本次题面，不回写发布库。

## 工作台检索审计

运行 `uv run --locked python -m assessment.retrieval --split finals`，可将 `finals` 换为 `development` 或 `replication`。仅离线调用本机检索，固定参考期、赛事和系列赛。程序从选用集合逐条复核搭档统计，适用手次见 `turns`。在 `overall` 中，`with_partner` 统计有搭档记录的全部局面，`any_usable` 是至少有一条能指向可补位候选的局面数，`usable / viable` 按题内去重的候选计算覆盖。`ordered_rows` 为另需核实手序的行数，不作为已核对证据。

## 跨局禁用证据复查

`uv run --locked python -m assessment.audit --include-replication` 同时核对开发、年度总决赛和双日复查。每个窗口的 `pool_issues` 分列参考与目标期内缺 Ban 的 `partial_bans` 和指向对方既往消耗的 `ban_against_spent`。选人冲突直接停止。仅禁用存疑时，保留独立核对过的 Pick 来追踪后续消耗。目标局有上述问题时，依赖完整禁选的评估拒绝评分。

## 工作台检索与输出上限的配对对照

```bash
uv run --locked python -m assessment.panel --split development
uv run --locked python -m assessment.panel --split development --run panel-dev --live
uv run --locked python -m assessment.panel --split finals --run panel-finals --live
```

实验 34 比较关闭或开启短期检索及 1,200、2,400 tokens 两档输出上限。每题四次请求，顺序交错。使用工作台的局面构建、提示与输出校验，发送前只重建模拟禁选、英雄与分路、已核对的匿名搭档计数，另加一句脱敏说明。比赛、日期、队伍与局号不发送，结果只代表这个脱敏条件。仅接受全部返回行为无序搭档的开发和年度总决赛末选批次。不加 `--run` 只做本地检查。完整批次去掉 `--live` 可离线复算。

`overall` 统计全体，`supported` 只统计检索结果至少提到一个可补位候选的子集。`arms` 各组单独计分，`paired` 在同局做差。`valid` 是有效交付，`completion` 是首选能补位的全题比例，`rank` 限定可核对被遮选择的有效回答，`fallback` 在可核对的题上对失败按全员并列记 50%。`ms` 统计从调用分析入口起到成功或失败的毫秒数。

## 名单选择与内部排序

```bash
uv run --locked python -m assessment.shortlist --split finals --pick pick-finals
uv run --locked python -m assessment.shortlist --split finals --information info-finals
uv run --locked python -m assessment.shortlist --split finals --panel panel-finals
```

实验 35 只复算本机批次，每次选一个来源。可换用开发集或对应的双日复查排序批次。只比较有可核对答案且服务成功的题，配对要求双方均成功。`selection` 是保留同一名单、随机排序后的期望一致率减去 50%，`ordering` 为模型原序超过这个期望的部分。`ceiling` 使用评估标签估计固定名单的最好重排，仅用于诊断。`reranked` 仅用参考统计重排，`full_rule` 从全部可补位候选里按相同长度重新选取。

## 全位置偏好评分

运行 `uv run --locked python -m assessment.open_pool --split finals`，可改用 `development` 或 `replication`。实验 36 在每局一次只遮一名英雄，遍历双方十个位置。参考期未出场的英雄合并为一个类别，无法比较该类别内部的排序。`calibration` 给出每个窗口的参考期逐场留出统计和排除的禁用异常。`lane_gain` 为增加分路后的对数损失改善，`pair_gain` 为在分路基础上加搭档的改善，后缀 `_brier` 表示用多类别平方误差计算，后缀 `_other` 表示分配给未见类别的平均概率。

实验 37 已替代单次平滑的未见概率。`other` 是参考期内逐场留出得到的全池未见概率，`other_given_outside` 和 `other_given_absent` 分别是有池但选择在池外、没有可补位池时的未见概率。`_novelty_brier` 只对是否未见的二元事件计分。当前入口输出校准后的分布，实验 36 的原有结果见[验证结果](results.md)。

## 战队依赖检查

`uv run --locked python -m assessment.cold_start --split finals` 复算实验 38。可改为 `development` 或 `replication`。移除当前双方所有参考系列赛，以场数和局数相同的其他删除组作对照。`cold` 是所有目标局移除双方后搭档相对分路热度的改善。`cold_matched`、`other` 与 `team_gap` 只用存在等量对照的局面。`by_seen` 按当局十人中在原参考期有同队记录的人数分层。后缀 `_windows` 表示改用整个窗口重采样，只有一个窗口时不输出区间。

## 同任务比较候选统计覆盖

```bash
uv run --locked python -m assessment.density --split development
uv run --locked python -m assessment.density --split development --run counts-dev --live
uv run --locked python -m assessment.density --split finals --run counts-finals --live
```

实验 39 固定脱敏局面、检索、工作台任务、2,400 tokens 上限和候选列表，三组依次为原检索行、补齐每名候选的出场数、再补齐与四名队友的同队次数。统计限于检索实际接收的参考比赛。每局三个独立请求，顺序交错。无批次时只验证输入。完整批次去掉 `--live` 可离线复算。`paired` 统计同题增量，`shortlist` 对照按同一批参考统计重新挑选的等长名单。

## 参考比赛日敏感性

`uv run --locked python -m assessment.horizon --split finals` 在相同目标局上逐日缩短参考期。也支持 `development` 和 `replication`。`inside` 统计实际选择在池内的位置，`eligible` 另要求有替代者。`gain` 在所有位置衡量加搭档相对分路热度的改善，`full_gain_difference` 是完整窗口和该窗口的改善之差。`allies` 与 `popularity` 固定该窗口候选，仅比较更换计数后在同一批可比位置上的对数损失差。

## 等长名单复查

实验 41 可用 `uv run --locked python -m assessment.lengths --split finals --panel panel-finals` 或 `uv run --locked python -m assessment.lengths --split finals --density counts-finals` 离线复算。开发集换成对应划分及批次。每个对照只用两组都成功且能评分的题。`native_gain` 为完整回答的排序差，`equal_gain` 为同题截至较短长度后的差，`over_rule` 比较后者中的第二组与重新挑选的等长规则名单。

## Phase 5　限额检索与主动查询

```bash
uv run --locked python -m assessment.agent --split development
uv run --locked python -m assessment.agent --split development --run query-dev --live
uv run --locked python -m assessment.agent --split development --run query-dev
```

可将划分改为 `replication` 或 `finals`，使用各自的批次名。无批次时只计算本地规则。指定批次而省略 `--live` 时严格离线。调用上限 `--limit` 由查询与排序共用，续跑只补没有尝试过的请求，两步使用同一模型。有效查询每题共七次调用，查询失败时不再请求该题的 Agent 排序。失败、超时和中断保留在交付率分母。批次保存在本机的 `data/assessment/responses-<批次>-query.json` 和 `responses-<批次>-rank.json`。

实验 42 在独立职业偏好任务上使用同一批可补位英雄，按冻结检索实际纳入的局计算统计。六组的排序提示、名单长度、候选顺序及输出上限一致。无统计组只见局面，其余组都能看见全部候选的出场数。对比不再补充、按固定散列抽三名、按出场数取前三名、模型调用一次只读工具指定三名和全部候选五种搭档证据范围。热度并列沿用题面散列顺序。最终仍从整个可补位池中选三名，未查者的次数保持未知。用 LangChain 的绑定工具与结构化输出实现，查询阶段只接受三个不同的池内 ID。第二次请求独立重建，只展示查到的计数，不继承工具调用顺序或模型推理。发送的数据不含队伍、人员、日期、局号、赛事 ID、后续动作或赛果。此处的 Agent 是评估用主动查询流程，与聊天入口的工具路由分开。

主要对照为 `paired.agent_fixed`，Agent 减按热度检索。另报相对随机查询、完整统计、同池搭档规则等的差额。先在同一题内相减，再按系列赛抽样。仅可核对被遮英雄的局面进入排序，`score` 只比较有效名单，`fallback` 将未交付记作全名单平手。查询失败即为该 Agent 未交付，其他组继续。耗时为请求耗时之和，不含两批之间的等待，P95 取升序第 ⌈0.95n⌉ 个。Token 只统计服务返回完整用量的调用链，缺失不记零。不同任务不混合计分，也不根据 Token 推算账单。

## Phase 6　末段穷举与树搜索

```bash
uv run --locked python -m assessment.minimax --split development
uv run --locked python -m assessment.minimax --split replication
uv run --locked python -m assessment.minimax --split finals
uv run --locked python -m assessment.minimax --split finals --budget 384
```

实验 43 在相同可见前缀比较按参考出场次数取首位、蒙特卡洛续打（Rollout）与采用 UCT 的蒙特卡洛树搜索（MCTS）。从第 16 手蓝方末禁或第 17 手红方第四选开始，双方各须新增两名英雄。终局值为新选英雄在参考期的出场次数之和，蓝方减红方。每一方都假定对手会使自己最不利。比较同一方的最坏回复保证值与全池最优保证值的差，越低越好。这个量只检验是否完成给定的假设目标，不能读成胜率损失、禁选正确率或真实选手意图。

手次、连续双选、系列赛消耗与多形态互斥沿用[模拟规则](#模拟决策的证据范围)。禁用针对对方尚可用的英雄。选人另要求有参考分路匹配，第四选时至少有一个搭档可补足五路。无可行动作时行动方在练习范围内无解，记为比所有正常差额更差的边界值，含该边界的局数单列为 `forced`。双方起点均须有可行双选。用标准库整数位集合表示池与分路，蓝方两手没有中间对手动作，压缩为无序双选枚举。独立测试对照未压缩的逐手穷举。评估需要精确核对形态、跨局消耗和同方连选，直接复用已有分路与搭档图，不另引入通用博弈求解器。

搜索默认 `--budget 96 --width 6 --seed 0`。每层取出场数靠前的六个可行选项，同分按英雄 ID。Rollout 在首层轮流分配次数，后续在各层前六项内均匀抽取。UCT 对未展开的子节点优先探索，之后按行动方对平均收益定符号，加上探索项 √(2 ln 父访问次数 / 子访问次数)，最后取访问最多的首手。每步重新生成候选，不继承观测局面的后续记录。首层截断即使完美搜索也无法挽回的差额见 `pruned`，UCT 在这批候选内的差额见 `within`。通过改变预算和随机种子复查波动。

### 完整 20 手重推

```bash
uv run --locked python -m assessment.full_draft --split development --repeats 5 --jobs 4
uv run --locked python -m assessment.full_draft --split replication --repeats 5 --jobs 4
uv run --locked python -m assessment.full_draft --split finals --repeats 5 --jobs 4
```

实验 44 只保留每局开打前按战队累计的往局消耗，完全重推该局的 20 手。三种决策策略各自对阵只看出场数的对手和考虑搭档的对手，两次分别控制蓝方和红方。搭档对手优先考虑能匹配空位的英雄，按出场数加上与已选英雄的同队次数排序，禁用时改查对方。搜索的续打策略固定，无法预知实际对手类型。每手都独立校验可选池，完成后另用分路匹配和互斥规则复核整条轨迹。此处更换当局行动不会影响下一道题的实际开局，跨局连续模拟另列。

参考期和两个可用池都相同的开局只计算一次，成绩仍按实际目标局加权。双方 5 人的出场次数之和作差，先在同一开局对调策略所控制的阵营，取两次的己方减对方平均值，再与直接热度策略作差。参考计数见 `reference_gain`。所有选择冻结后，改用目标窗口其他系列赛的出场次数重算，并除以这些比赛的小局数，见 `other_series_gain`。这检验对同窗其他对局偏好的适应性，不代表阵容强弱。任一镜像或重复未完成则只报告完成情况，完全没有其他场时不出跨场成绩。

默认单进程单个种子。上述命令用标准库进程池并行不同开局，种子 0–4 各运行一遍，同一局先对种子求均值再按场或整窗重抽。服务不参与推演，无需外部计算环境。只在一次重复中调整预算时用 `--budget`，首层和后续宽度用 `--width`。

### 已交付名单的搜索空间

实验 45 只在本机有实验 11 和 19 的完整批次时运行。开发和年度总决赛分别使用各自的批次。命令不支持实时调用。

```bash
uv run --locked python -m assessment.list_search --split finals --ban ban-finals --reserve reserve-finals
```

`batch` 是原题数。`measurable` 只计双方在起点都能完成阵容的局面，且包含原请求失败的题。全题统计有效交付、首选有延续路径和名单含最优选项的比例。只在首选可行时，才把首选的最坏回复差额分解为在原名单内重排能消除的部分 `rank_gap` 和必须另选英雄才能消除的部分 `list_gap`。与同题同长度的热度名单比较时，保留原始回答里没有延续路径的候选占用的名额。

### 留出整场后重新打分

实验 46 用 `uv run --locked python -m assessment.peer_search --split finals` 检查末禁和第四选的效果是否依赖原先的计数，另支持 `development` 和 `replication`。先用每题对应参考期的计数确定热度、Rollout、UCT 和精确解的首手。精确解并列取参考出场次数更多者，再按 ID。冻结选择后，用同一目标窗口中排除当前整个系列赛的其余局次更换评价权重。在同样的可行树上重新枚举每个首手的回复，允许对手改变策略。逐题相对事后最优保证值求差，再除以计数局数。没有其他场次或首手涉及无解边界时分别报告，不比较分数。

## Phase 7　全局 BP 资源

`uv run --locked python -m assessment.resources --split finals` 按战队跟踪本场之前各局的 Pick。可改用 `development`、`replication`。指标在每局开始时计算，包括本局，按 BO5 最多打满五局预留。不使用当局结果或实际系列赛结束局数。多形态英雄可用分路取并集，选用后所有形态消耗。分组沿用当轮，`seen` 只统计当前五人中有多少在参考期同队出现过。

实验 47 用二分匹配的 Hall 条件核对容量。若还需打 k 局，对五条分路的每个非空子集 S，至少需要 k × |S| 名能占用其中任一位置的不同英雄。五路共 31 个子集，直接枚举即可，无需求解器依赖。容量是能满足这一条件的最大整数局数，`slack` 是所有子集中最小的英雄数减需求数。该静态检查忽略未来对手的禁抢、选手个人限制和出场强弱，不能用作阵容质量评分。

### 最弱位置的保留条件

`uv run --locked python -m assessment.bottleneck --split finals` 在第 1 至 4 局的真实阵容中，每次只遮去一名英雄。若依据同窗参考与九名已选英雄、双方禁用和本方过往消耗，能够给出至少两名可补位候选，就比较这些候选。实际被遮英雄是否在池内不影响纳入。不同位置来自同一局，均值先在局内取平均再按系列赛重抽，计数仍按位置报告。

实验 48 假设打满第 5 局。保留本方已消耗的英雄，恢复当局双方禁用和对方占用。在后续所有可行阵容安排中，求最少出场那个位置的参考出场次数所能达到的最大值。参考次数按英雄统计，不按单个选手或单条分路。对任意分路子集，若需要 n 份资源，就找能覆盖其中任一分路的第 n 高出场数。取 31 个子集的最小值。一名候选在该子集前 n 名内，消耗后只需查看第 n+1 名。多形态按可覆盖该子集的最高计数合并。独立测试通过枚举删除和二分匹配验证。

主口径 `pressure=0`。另有两种合成压力情形，假设额外永久失去任意 2 或 5 组资源，要求每个子集额外留出对应数量。无法保证时计零。它们不代表下一局的实际 Ban。对比选当下最高出场、只在同热度英雄中保护后续、优先保护后续再看当前热度三种选择。报告后续下限改善和当下损失，不把两个不同目标直接相减。

### 把留人策略放进连续多局

`uv run --locked python -m assessment.series --split finals` 复算实验 49。可改为开发或双日复查。实验 48 的主口径下，只在优先留人会改变选择的位置上做对照。一次只换本方一人，双方其余已选保持不变。此后的所有局都从第一手重新推演，按战队扣除所有已选形态，禁用每局重置。分别假设下一局从蓝、红方开局，此后逐局交替。己方固定使用热度规则，对方分别用热度或搭档规则。两条路径都假设能打到第 5 局，仅作资源压力测试，不预测系列赛真实长度或胜负。

`reclaimed` 指后续己方实际选回所保留的那个英雄的比例，`minimum` 是后续实际选出英雄中最低参考出场数之差。`current`、`later` 和 `total` 报告本局改选、以后各局和整个区间的己方参考出场次数差。`difference` 另扣除对手变化，`other_series` 使用同窗其他系列赛的英雄出场频率重算双方差。正数表示改选后更高。每个对手分别运行，先平均两种开局，再在受影响局内平均，不把多条轨迹当成独立样本。任一路径未完成时只记录完成数，分数按整局排除。

### 多种赛程下的最大后悔值

`uv run --locked python -m assessment.series_risk --split finals` 复算实验 51。可改为 `development` 或 `replication`。适用人群与实验 48 相同。对每个可补位候选，从下一局开始分别以蓝方、红方开局并逐局换边，允许系列赛在比分可达的第 3、4、5 局结束。第三局开始前如双方各胜一局，最早只能在第四局结束。按队伍归属前两局的胜方，只在第三局使用这个条件。日历的 `third_game_sha256` 单独冻结这项条件，不将本局或之后的胜者用作决策输入。

每一列表示同一开局阵营和结束局数。每行对应一名候选，列值为本手出场次数加上后续各局双方的参考出场次数之差。其余九名当局英雄对所有行相同，省略不改变行间差额。每一列先求最高值，再与每个候选在这一列的值做差。一名候选在各列差额的最大值是它的最大后悔值。选该值最小者，并列取参考出场更多、ID 更小者。它衡量的是这些情形下错过的最大热度差，不能换算为胜率。情形由普通 BO5 的合理结束局数生成，不预估各情形发生概率。

规划时双方按热度行动。冻结首选后，让对手改用搭档规则，重新推演全部候选并重算各情形最优值。再保持复核轨迹不动，改用同一目标窗口中排除本场后每局的出场频率打分。若某一候选的某条路径不能完成，整道题报告为未完成，不从候选池悄悄删除该项。分母按位置列出，同一局先平均择位差额，再按场次或参考窗口抽样。对照包含未改变首选的题，`gain` 和 `peer_gain` 分别表示更换对手和进一步更换计数后，相对直接热度的最大后悔值下降量。

### 同一局面的跨局证据对照

```bash
uv run --locked python -m assessment.series_model --split finals
uv run --locked python -m assessment.series_model --split finals --run series-finals --live --jobs 4
uv run --locked python -m assessment.series_model --split finals --run series-finals
```

实验 52 取模拟红方末选题中仍可能有下一局、可推演全部候选的局面，另支持 `development` 和 `replication`。第一条只核对候选和对照。第二条使用已配置的模型服务，每题三次独立请求，可能产生费用。第三条离线复核完整批次。请求只含英雄、参考分路、参考出场数，另按条件提供模拟收益表。每列只对应一种假设情形，不提供实际后续行动、对局身份、选手、情况概率、赛果或复核权重。题目要求选一人以最小化最大后悔值，并列取参考出场更多、数字 ID 更小者。

三组使用同一份提示与候选顺序。`current` 不提供模拟表，`matrix` 提供原表，`shuffled` 按固定的散列顺序把完整的候选行循环错配，保留列和所有数字。所有组都按原模拟表衡量最优选择比例 `optimal`，允许并列。`followed` 按实际展示的表及破同分规则核对唯一答案。`misled` 仅限错配表指向的唯一答案在原表不再最优的题，报告仍严格照错表选的比例。失败计入这些比例的分母，另列有效交付率。

只在三组共同交付时比较最大后悔值。`planned` 来自原表，`opponent` 更换模拟对手，`peer` 进一步切换到同窗其他系列赛频率。后两项需要对应复核可用。规则按原表直接求解，热度按出场数取首位。配对差额为对照组减提供原表的模型组，正数表示提供原表后损失更小。后悔值达到最优时仍可能大于零。

### 每个比赛日只配一对系列赛

`uv run --locked python -m assessment.paired_series --split finals` 给实验 46 和 51 追加同日场次互斥的复核。可改用 `development`、`replication`。实验 53 只用赛程、分组和战队身份确定配对。同一个短期窗口内，每个比赛日最多配一对，四支战队不重复。前场须在后场计划开赛前结束。优先同一赛前分组标签，其次开赛时间差小，再取开赛较早的一对。首轮的「编号组」不代表同一个编号，也不换算为 S/A/B。

日历中的 `target_overlaps` 存放不能满足严格先后关系的目标场次对，格式为前场 ID、斜线、后场 ID，多个关系用空格分开。用分析快照运行审计时逐场核对。复核权重只使用选定后场的 Pick 频率，前场仍按原先冻结的参考期决策。前场同一局内的位置先平均，再在该系列赛内取平均，最后每对等权。`effect` 报告精确末段选择或跨局规划相对热度规则的改善。`leave_one_out` 是逐对删除后的均值范围。每个任务单独报分母。区间按配对或窗口重抽，跨局题只看可完成推演的位置。

### 以完整 Ban 集合核对真实跨局偏好

`uv run --locked python -m assessment.ban_set --split development`。预测第 2 至 5 局开始时，一方将禁用的五名英雄。不按手序猜答案。两队分别预测，不对两份预测做联合合法性声明。全局消耗按战队追踪，移除对手已经选用的所有形态，保留己方已用而对手仍能选的英雄。参考期禁用不完整或违反跨局限制的局不提供计数，但仍累积它们可核对的 Pick 消耗。

候选为完整参考局中被选或被禁过的英雄。按当前阵营和对手是否能用计算参考禁用次数 c 和可禁机会 n。基础权重 (c+1)/(n−c+1) 对零和全中两端各平滑一次。任一五人集合的概率正比于五项权重之积。归一化常数为所有 (1 + 权重 × x) 乘积中五次项的系数。用标准库计算前后缀系数即可得到每名英雄入选集合的边际概率，无需枚举全部组合或依赖额外求解器。测试和小池穷举对照。

主指标为每侧所有英雄入选概率与实际是否被禁的平方误差之和除以 5，范围为 0 到 2。未见英雄按概率零计错，不能剔除。整组负对数概率只在五名都在池内时报告，并单列覆盖。比较先在同一侧求差，再按系列赛或整窗重抽，减少一场多局和同局两方的重复影响。开局条件不包含当局的任何行动，不能据此评价已有前缀下下一手的质量。

实验 54 的固定加倍代码在提交 `ddb821a experiment(assessment): record failed repetition boost on unordered KPL bans`，已从运行入口移除。

实验 55 使用同一整组损失。当本队在这场 BO5 已经选过一个英雄而对手尚未选过时，该英雄只能由对手选到。对每个参考窗口学习一个权重乘数，允许它小于或大于一。每次留出一场参考系列赛，其他参考比赛提供基础权重。对留出场的第 2 至 5 局，按双方当时的消耗状态生成可禁池。拟合时对能核实权重的禁用数量作条件化。正式预测始终是五个。

设集合中只有对手能选的英雄有 r 个，权重再乘 exp(βr)。按 r 分组计算集合权重之和，拟合时要求观察到的总个数减去条件期望总数再减 β 为零。最后一项来自单位正态先验，用来缩减小样本下的极端倍数。导数严格递减，用二分法求解，无需通用优化器。最终用所有完整参考局计算基础权重，目标期内不再训练，只更新同场已消耗英雄。用 `--split replication` 或 `--split finals` 分别复算复查及年度总决赛。

### 模型能否利用双方可选与单方可选的差异

```bash
uv run --locked python -m assessment.ban_probabilities --split development
uv run --locked python -m assessment.ban_probabilities --split development --run probability-dev --live --jobs 4
uv run --locked python -m assessment.ban_probabilities --split development --run probability-dev
```

实验 56 先对每个第 2 至 5 局的单方开局配对英雄。按基础权重由高至低取只有对手能选的英雄，从双方能选的英雄里选对数权重差的绝对值最小者，同权重按数字 ID。每名英雄最多出现一次。独立散列决定左右、题序和两种题面的请求先后。两名英雄里假设恰好禁用一名，在实验 55 的五人集合分布下，左边入选的条件概率恰为左边权重除以两人权重之和，其他四个位置的组合权重相消。

每个单方开局的两种条件各问一次。模型看到当前阵营、配对英雄名和仅按阵营统计得到的左边基础概率（百分数保留两位）。一组额外展示每对中哪一方只能由对手选。两组使用同一提示，请求每对一个 0 至 100 的整数百分数，不传战队、人员、日期、局号、赛事 ID、当局禁选或赛果。每个开局的配对和请求不依赖当局答案，事后才按实际恰有一人被我方禁用的英雄对核对概率。

逐对计算二元 Brier 损失，先在同一单方局面平均，再按系列赛重抽。模型未交付或概率条数不对时整组回退到未舍入的基础概率。另报共同有效子集。补充消耗标记的改善等于仅有基础概率时的模型损失减去补充后的损失。`over_rule` 用加消耗的直接规则作对照。未提供批次只显示本地规则和覆盖，另支持 `--split replication` 和 `--split finals`。只有 `--live` 使用已配置的模型，可能产生费用。

### 固定英雄的同日配对

`uv run --locked python -m assessment.matched_bans --split finals`。实验 57 沿用实验 53 的互不重叠场对，另支持 `development`、`replication`。在两场都打到的第 2 至 5 局，固定局号、禁用方阵营和同一个参考池英雄。两场对手都能选，一场我方已经用过，另一场我方还能选。比较我方实际禁用的比例。全程不需要当局操作先后。

先在同局号同阵营内，分别平均前场我方已用与后场我方已用两种方向，二者再等权平均。若缺一个方向则不纳入。最后每个配对单独平均，各对等权。相比只按英雄数汇总，这样可以抵消同一场内固定的禁用倾向差。报告观察到的差异和两个预测方法对该差异的估计值，不用事后标签选取英雄或更新模型。
