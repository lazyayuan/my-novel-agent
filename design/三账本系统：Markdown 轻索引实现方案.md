下面是我直接改好的版本，可以替换你原来的 **「三账本系统实现方案」**。我保留你的“Markdown 轻索引”思路，只补了工程化必需字段、锁定策略、归档原因、工具校验，并修正了“三账本/四账本”和 `emotion` 的不一致问题。原稿里“三账本只做轻量索引、图谱存真实事实”的定位是正确核心，这里继续沿用。

------

# 三账本系统：Markdown 轻索引实现方案 V2.2

## 一、系统定位

三账本不承担事实存储职责。

三账本只负责记录当前仍然活跃的“剧情债务”和“操盘约束”。

具体事实、因果链、角色认知、物品设定、事件详情，全部交给知识图谱维护。

因此，本系统采用：

```text
账本 = 当前活跃剧情债的轻量索引层
图谱 = 所有事实、认知、因果、角色关系的真实存储层
```

账本不追求完整，不追求客观事实全量记录，只回答三个问题：

```text
1. 当前还有哪些欲望没偿还？
2. 当前还有哪些代价没收？
3. 当前有哪些信息差可利用或不可揭？
```

账本的价值不是“存设定”，而是给 Planner 和 Writer 提供当前章节必须遵守的操盘指令。

------

# 二、三本账的定义

## 1. 欲望账本 Desire Ledger

欲望账本记录的不是“真实读者想看什么”，而是：

```text
正文主动制造出的欲望承诺。
```

只要正文制造了悬念、压迫、羞辱、目标、谜团、危机、暧昧、仇恨、未完成动作，就等于产生了一条欲望账。

例如：

```text
赵玄阳羞辱林默
→ 产生欲望：林默反击赵玄阳

师姐偷偷给林默下追踪香
→ 产生欲望：林默什么时候发现师姐的小动作

城主误以为林默是古族后裔
→ 产生欲望：这个误判什么时候被利用或翻车
```

欲望账本不站在读者视角猜测，而是站在结构视角判断：

```text
正文已经欠下了什么承诺？
```

### 核心操作

每章写完后，LedgerUpdaterAgent 只判断三件事：

```text
新增欲望 → add
抬高欲望 → update
偿还欲望 → archive
```

如果本章制造了新的悬挂点，就新增。

如果本章加强了已有悬挂点，就更新。

如果本章完成了悬挂点，就归档。

### 节奏底线

欲望账本服务于连载节奏，因此必须避免两种情况：

```text
1. 连续多章只新增，不偿还
   → 读者憋死，产生“作者只会吊胃口”的疲劳感。

2. 一次性全部偿还
   → 情绪断崖，后续没有牵引力。
```

理想节奏是：

```text
新增 → 抬高 → 偿还 → 派生新欲望
```

例如：

```text
林默反击赵玄阳
→ 偿还后派生：
赵玄阳败后报复林默
赵家注意到林默
城主进一步误判林默背景
```

------

## 2. 代价账本 Cost Ledger

代价账本记录主角“欠了什么”。

它的作用是保证爽点不是白给的。

凡是主角获得了明显收益，都要判断是否产生代价：

```text
用了禁术 → 身体债 / 精神债
骗了配角 → 情感债 / 信任债
拿了机缘 → 因果债 / 仇恨债
借了势力 → 人情债 / 身份暴露债
杀了敌人 → 阵营仇恨债
强行突破 → 根基损伤债
```

代价账本不记录完整代价机制。

例如“诅咒之刃污染林默”的完整设定应该在知识图谱里：

```text
item:cursed_blade
cost:cursed_blade_pollution
event:ch037_lin_uses_cursed_blade
char:lin_mo
```

代价账本只记录：

```text
当前有一笔代价债还没收。
```

### 核心操作

每章写完后，LedgerUpdaterAgent 判断：

```text
主角是否获得了爽点、胜利、资源、信任、身份优势？
如果有，这个收益是否有成本？
```

代价账本同样只保留三种操作：

```text
新增代价 → add
加重 / 暗示 / 转嫁代价 → update
收债完成 → archive
```

例如：

```text
林默使用诅咒之刃击败赵玄阳
→ 新增 COST-009：诅咒之刃污染代价

林默梦中听到低语
→ update COST-009：代价开始显化

林默因污染误伤同伴
→ archive COST-009
→ 新增 COST-018：深层污染代价
```

代价账不是为了惩罚主角，而是为了让爽点有重量。

### 代价账硬规则

```text
没有实际付出，不允许归档代价账。
```

如果主角只是“意识到有风险”，这只能 update，不能 archive。

只有当代价真正被收取，例如受伤、失控、失信、结仇、暴露、欠人情、失去资源，才能归档原代价账。

------

## 3. 信息差账本 Info Gap Ledger

信息差账本记录全局层面的“知道 / 不知道 / 误以为”。

它不能只放在角色卡里，因为信息差经常跨角色、跨阵营、跨章节发挥作用。

典型信息差包括：

```text
读者知道，但主角不知道。
主角知道，但反派不知道。
反派误以为什么。
配角误以为什么。
所有人都误判了什么。
某两个人知道真相，但其他人不知道。
```

信息差是打脸、反转、身份错位、阴谋感的重要来源。

例如：

```text
城主误以为林默是古族后裔。
林默知道城主误会了自己。
赵玄阳不知道城主为什么护着林默。
读者知道林默在借势装下去。
```

完整认知矩阵不放在 Markdown 账本里，而应该放在知识图谱里。

图谱负责：

```text
truth: 林默不是古族后裔
city_lord believes: 林默是古族后裔
lin_mo knows: 城主误会了
zhao_xuanyang does_not_know: 城主护短原因
reader knows: 林默在借势
```

信息差账本只记录：

```text
当前有一个可利用 / 不可揭的信息差。
```

### 核心操作

信息差账本同样只保留三种操作：

```text
新增信息差 → add
加深 / 利用 / 边缘暴露 → update
揭开 / 失效 / 转化 → archive
```

例如：

```text
CH-036：城主看到诅咒之刃，误以为林默是古族后裔
→ add INFO-004

CH-037：城主因为误判而护短
→ update INFO-004

CH-045：城主发现林默是假背景
→ archive INFO-004
→ add INFO-011：城主知道林默是假背景，但外人不知道
```

信息差账尤其重要，因为它会向 Writer 注入禁忌：

```text
城主不能知道林默不是古族后裔。
赵玄阳不能理解城主护短的真实原因。
林默不能主动把真相解释清楚。
旁白不能提前把误判逻辑讲透。
```

这些禁忌是防止角色开天眼的关键。

------

# 三、目录结构设计

三账本统一采用 Markdown 文件管理。

目录表达账本类型和调度状态：

```text
ledgers/
  desire/
    active/
      DES-004.md
    locked/
    archived/

  cost/
    active/
      COST-009.md
    locked/
    archived/

  info_gap/
    active/
      INFO-004.md
    locked/
    archived/
```

状态含义：

```text
active
当前可以被 Planner 调用，可以参与章节规划。

locked
当前不能偿还、不能揭露、不能改变状态。
但必须作为禁忌和约束传给 Writer。

archived
已经偿还、收债、揭露、转化或失效。
默认不参与当前规划。
```

程序从路径推断类型和状态。

例如：

```text
ledgers/desire/active/DES-004.md
```

自动推断为：

```text
ledger_type = desire
status = active
```

因此 Markdown 文件内部不需要再写 `type` 和 `status`。

------

# 四、统一 Markdown 文件协议

欲望账、代价账、信息差账统一使用同一种 Markdown 协议。

```md
---
id: XXX-000
created_chapter: CH-000
last_touched_chapter: CH-000
graph_refs:
  - xxx:xxx
linked: {}
exposure_policy:
  can_use: true
  can_reveal: true
  can_intensify: true
  can_transform: true
---

# 标题

## 操盘备注
一句话说明这条账的戏剧用途。

## 可用方式
- 用法一。
- 用法二。

## 禁忌
- 禁忌一。
- 禁忌二。

## 操盘记录
- CH-000：发生了什么。
```

------

# 五、字段解释

## 1. `id`

```yaml
id: DES-004
```

账项唯一编号。

常见前缀：

```text
DES  欲望账
COST 代价账
INFO 信息差账
```

硬规则：

```text
DES-* 只能放在 ledgers/desire/
COST-* 只能放在 ledgers/cost/
INFO-* 只能放在 ledgers/info_gap/
```

------

## 2. `created_chapter`

```yaml
created_chapter: CH-034
```

表示这条账第一次被创建的章节。

用途：

```text
计算账龄。
判断某条欲望是否拖太久。
判断某个代价是否长期没有收取。
判断某个信息差是否长期没有利用。
```

------

## 3. `last_touched_chapter`

```yaml
last_touched_chapter: CH-037
```

表示这条账最后一次被更新、利用、加息、暗示或触碰的章节。

用途：

```text
计算 idle 章节数。
避免账本长期无人处理。
给 Planner 提供优先级。
```

程序可以自动计算：

```text
age = current_chapter - created_chapter
idle = current_chapter - last_touched_chapter
```

------

## 4. `graph_refs`

```yaml
graph_refs:
  - desire:lin_counter_zhao
  - event:ch034_zhao_humiliates_lin
  - char:lin_mo
```

关联知识图谱节点。

账本不存事实细节，只存引用。

需要具体事实时，由上下文装配器去图谱查询。

------

## 5. `linked`

`linked` 用于记录这条账会牵动哪些其他账。

统一结构如下：

```yaml
linked:
  parent:
    - DES-001
  desire:
    - DES-005
  cost:
    - COST-009
  info_gap:
    - INFO-004
  blocks:
    - INFO-008
```

字段含义：

```text
parent
这条账从哪条账派生而来。

desire
处理本账时可能牵动的欲望账。

cost
处理本账时可能触发或收取的代价账。

info_gap
处理本账时可能利用、加深或揭开的信息差账。

blocks
本账存在时，阻止哪些账被提前处理。
```

示例：

```yaml
linked:
  info_gap:
    - INFO-004
  cost:
    - COST-009
```

含义：

```text
处理 DES-004 林默反击赵玄阳
可能牵动 INFO-004 城主误判林默背景
可能触发 COST-009 诅咒之刃污染代价
```

------

## 6. `exposure_policy`

`exposure_policy` 用于控制这条账在当前阶段的可操作权限。

```yaml
exposure_policy:
  can_use: true
  can_reveal: false
  can_intensify: true
  can_transform: false
```

字段含义：

```text
can_use
Planner 是否可以使用这条账制造剧情。

can_reveal
是否允许本章揭开、偿还、收债或结束这条账。

can_intensify
是否允许本章加息、加重、暗示、边缘暴露。

can_transform
是否允许本章把这条账转化成另一条新账。
```

示例：

```yaml
exposure_policy:
  can_use: true
  can_reveal: false
  can_intensify: true
  can_transform: false
```

含义：

```text
本章可以利用这个信息差。
本章可以加深这个信息差。
但本章不能揭开真相，也不能把它转化成新局面。
```

------

# 六、账本归档原因

`archive` 不只是“删除”或“完成”。

不同账本的归档含义不同。

因此所有 archive 操作必须声明 `archive_reason`。

```json
{
  "op": "archive",
  "id": "INFO-004",
  "archive_reason": "transformed",
  "reason": "城主发现林默是假背景，但选择继续替他隐瞒，旧信息差转化为新信息差。"
}
```

统一枚举：

```text
repaid        欲望已偿还
collected     代价已收取
revealed      信息差已揭开
expired       账项自然失效
transformed   旧账转化为新账
merged        被合并进另一条账
invalidated   因剧情调整而作废
```

使用规则：

```text
DES 归档通常使用 repaid / transformed / merged / invalidated
COST 归档通常使用 collected / transformed / merged / invalidated
INFO 归档通常使用 revealed / expired / transformed / merged / invalidated
```

------

# 七、标准账本示例

## 示例一：欲望账

```md
---
id: DES-004
created_chapter: CH-034
last_touched_chapter: CH-037
graph_refs:
  - desire:lin_counter_zhao
  - event:ch034_zhao_humiliates_lin
  - char:lin_mo
linked:
  info_gap:
    - INFO-004
  cost:
    - COST-009
exposure_policy:
  can_use: true
  can_reveal: true
  can_intensify: true
  can_transform: true
---

# 林默反击赵玄阳

## 操盘备注
赵玄阳当众羞辱林默后形成的反击承诺，是当前小高潮的主要爽点债。

## 可用方式
- 让林默在公开场合第一次压制赵玄阳。
- 让赵玄阳搬出更高层后台，反而触发城主误判护短。
- 偿还后派生赵家报复或城主拉拢新欲望。

## 禁忌
- 不要让赵玄阳无代价退场。
- 不要一次性把赵家线全部清空。
- 不要让城主知道林默是假背景。

## 操盘记录
- CH-034：赵玄阳当众羞辱林默，新增反击欲望。
- CH-036：赵玄阳继续施压，反击欲望加息。
- CH-037：林默当众压制赵玄阳，欲望部分偿还，准备派生赵家报复。
```

------

## 示例二：代价账

```md
---
id: COST-009
created_chapter: CH-037
last_touched_chapter: CH-037
graph_refs:
  - cost:cursed_blade_pollution
  - item:cursed_blade
  - event:ch037_lin_uses_cursed_blade
  - char:lin_mo
linked:
  desire:
    - DES-004
  info_gap:
    - INFO-004
exposure_policy:
  can_use: true
  can_reveal: false
  can_intensify: true
  can_transform: false
---

# 诅咒之刃污染代价

## 操盘备注
林默借诅咒之刃获得压制赵玄阳的爽点，但必须埋下精神污染和失控风险。

## 可用方式
- 让林默短暂听到低语。
- 让伤口出现异常黑纹。
- 让旁人误以为这是古族血脉反应，继续加深 INFO-004。

## 禁忌
- 不要立刻让林默彻底失控。
- 不要让污染代价无声消失。
- 不要在没有实际代价的情况下归档。

## 操盘记录
- CH-037：林默使用诅咒之刃击败赵玄阳，新增污染代价。
```

------

## 示例三：信息差账

```md
---
id: INFO-004
created_chapter: CH-036
last_touched_chapter: CH-037
graph_refs:
  - info_gap:city_lord_misreads_lin_origin
  - char:city_lord
  - char:lin_mo
  - item:cursed_blade
linked:
  desire:
    - DES-004
  cost:
    - COST-009
exposure_policy:
  can_use: true
  can_reveal: false
  can_intensify: true
  can_transform: false
---

# 城主误判林默是古族后裔

## 操盘备注
城主把林默的诅咒之刃误读成古族信物，因此对林默产生过度忌惮和拉拢心理。

## 可用方式
- 让城主主动替林默解围。
- 让城主把林默的虚张声势解读成藏拙。
- 让赵玄阳误以为林默背后真有大势力。

## 禁忌
- 城主不能知道林默是假背景。
- 赵玄阳不能理解城主护短的真实原因。
- 林默不能主动把真相解释清楚。
- 旁白不能提前把误判逻辑讲透。

## 操盘记录
- CH-036：城主看到诅咒之刃，误以为林默是古族后裔。
- CH-037：城主因误判而护短，信息差加深。
```

------

# 八、核心工具设计

账本系统拆成两个核心工具。

------

## 工具一：`get_ledger_brief`

### 定位

供 Planner 调用。

Planner 不应该直接读一堆散落的 Markdown 文件。

它只需要一个加工好的、绝对干净的上下文块。

宿主程序在后台扫描 `active/` 和 `locked/` 目录，过滤掉不需要的字段，拼装成 Brief 返回。

### Tool Schema

```json
{
  "name": "get_ledger_brief",
  "description": "获取当前所有活跃和锁定的三账本摘要，用于章节规划。不返回已归档账本。",
  "parameters": {
    "type": "object",
    "properties": {
      "ledger_types": {
        "type": "array",
        "items": {
          "type": "string",
          "enum": ["desire", "cost", "info_gap"]
        },
        "description": "指定需要拉取的账本类型，默认全拉。"
      },
      "include_locked": {
        "type": "boolean",
        "description": "是否包含 locked 账本，默认 true。"
      },
      "max_items_per_type": {
        "type": "integer",
        "description": "每类账本最多返回多少条，默认 10。"
      }
    }
  }
}
```

### LLM 调用示例

```json
{
  "ledger_types": ["desire", "info_gap"],
  "include_locked": true,
  "max_items_per_type": 10
}
```

### 返回格式

`get_ledger_brief` 不返回原始 Markdown，而返回固定格式 Brief：

```md
# Ledger Brief

## Desire / Active

- DES-004｜林默反击赵玄阳
  - use: 本章可部分偿还，制造第一次公开压制。
  - taboo: 不要一次性杀死赵玄阳；不要清空赵家线。
  - linked: INFO-004, COST-009
  - age: 3 chapters
  - idle: 1 chapter
  - graph_refs: desire:lin_counter_zhao, event:ch034_zhao_humiliates_lin

## Cost / Active

- COST-009｜诅咒之刃污染代价
  - use: 可用低语、黑纹、短暂失控暗示代价。
  - taboo: 不要立刻彻底失控；不要无代价归档。
  - linked: DES-004, INFO-004
  - age: 0 chapters
  - idle: 0 chapters
  - graph_refs: cost:cursed_blade_pollution, item:cursed_blade

## Info Gap / Active

- INFO-004｜城主误判林默是古族后裔
  - use: 可以让城主护短、拉拢、过度解读。
  - taboo: 城主不能知道林默是假背景；旁白不能提前讲透。
  - exposure_policy: can_use=true, can_reveal=false, can_intensify=true, can_transform=false
  - linked: DES-004, COST-009
  - age: 1 chapter
  - idle: 0 chapters
  - graph_refs: info_gap:city_lord_misreads_lin_origin
```

------

## 工具二：`update_ledgers`

### 定位

供 LedgerUpdaterAgent 调用。

封装所有增删改查逻辑，让 LLM 脱离文件系统操作。

LLM 只输出 JSON actions。

宿主程序负责：

```text
创建文件
移动文件
生成 ID
追加操盘记录
更新 last_touched_chapter
校验字段
检查账本数量
触发熔断警告
```

### Tool Schema

```json
{
  "name": "update_ledgers",
  "description": "每章写完后，批量更新三账本状态。支持新增、修改、归档、锁定、解锁。文件操作由系统自动完成。",
  "parameters": {
    "type": "object",
    "properties": {
      "chapter_id": {
        "type": "string",
        "description": "当前章节 ID，例如 CH-037。"
      },
      "actions": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "op": {
              "type": "string",
              "enum": ["add", "update", "archive", "lock", "unlock"],
              "description": "操作类型。"
            },
            "ledger": {
              "type": "string",
              "enum": ["desire", "cost", "info_gap"],
              "description": "账本类型。add 时必填，其他操作可由 id 前缀推断。"
            },
            "id": {
              "type": ["string", "null"],
              "description": "账本 ID。add 时填 null，由系统自动生成；其他操作必填。"
            },
            "title": {
              "type": "string",
              "description": "账本标题。add 时必填。"
            },
            "graph_refs": {
              "type": "array",
              "items": { "type": "string" },
              "description": "关联图谱节点。add 时必填。"
            },
            "linked": {
              "type": "object",
              "description": "关联其他账本 ID。"
            },
            "exposure_policy": {
              "type": "object",
              "properties": {
                "can_use": { "type": "boolean" },
                "can_reveal": { "type": "boolean" },
                "can_intensify": { "type": "boolean" },
                "can_transform": { "type": "boolean" }
              },
              "description": "调度权限。add 或 update 时可填写。"
            },
            "note": {
              "type": "string",
              "description": "操盘备注或更新说明。"
            },
            "usage": {
              "type": "array",
              "items": { "type": "string" },
              "description": "可用方式。add 时填写。"
            },
            "taboo": {
              "type": "array",
              "items": { "type": "string" },
              "description": "禁忌事项。add 或 lock 时填写。"
            },
            "archive_reason": {
              "type": "string",
              "enum": [
                "repaid",
                "collected",
                "revealed",
                "expired",
                "transformed",
                "merged",
                "invalidated"
              ],
              "description": "归档原因。archive 时必填。"
            },
            "reason": {
              "type": "string",
              "description": "归档、锁定、解锁原因。archive / lock / unlock 时必填。"
            }
          },
          "required": ["op"]
        }
      }
    },
    "required": ["chapter_id", "actions"]
  }
}
```

------

# 九、`update_ledgers` 调用示例

第 37 章写完后：

```json
{
  "chapter_id": "CH-037",
  "actions": [
    {
      "op": "archive",
      "id": "DES-004",
      "archive_reason": "repaid",
      "reason": "林默已当众击败赵玄阳，反击欲望完成主要偿还。"
    },
    {
      "op": "add",
      "ledger": "desire",
      "id": null,
      "title": "赵玄阳败后报复林默",
      "graph_refs": [
        "desire:zhao_revenge_lin",
        "event:ch037_zhao_defeated"
      ],
      "linked": {
        "parent": ["DES-004"],
        "info_gap": ["INFO-004"]
      },
      "exposure_policy": {
        "can_use": true,
        "can_reveal": true,
        "can_intensify": true,
        "can_transform": true
      },
      "note": "林默击败赵玄阳，但赵玄阳未退场，形成新的报复欲望。",
      "usage": [
        "让赵玄阳向家族告状。",
        "让赵家派人试探林默真实背景。",
        "让城主继续因误判而护短。"
      ],
      "taboo": [
        "不要让赵玄阳立刻消失。",
        "不要让赵家线无声断掉。"
      ]
    },
    {
      "op": "update",
      "id": "INFO-004",
      "note": "城主护短使误判继续加深，赵玄阳进一步相信林默背后有大势力。",
      "exposure_policy": {
        "can_use": true,
        "can_reveal": false,
        "can_intensify": true,
        "can_transform": false
      }
    },
    {
      "op": "add",
      "ledger": "cost",
      "id": null,
      "title": "林默被迫维持古族后裔伪装",
      "graph_refs": [
        "cost:lin_forced_to_maintain_fake_identity",
        "info_gap:city_lord_misreads_lin_origin",
        "char:lin_mo"
      ],
      "linked": {
        "parent": ["INFO-004"],
        "desire": ["DES-005"]
      },
      "exposure_policy": {
        "can_use": true,
        "can_reveal": false,
        "can_intensify": true,
        "can_transform": true
      },
      "note": "城主误判带来短期收益，但林默必须继续维持假背景，形成身份压力代价。",
      "usage": [
        "让林默不得不继续装深沉。",
        "让城主提出超出林默能力范围的请求。",
        "让林默因伪装获得资源，同时背上更大风险。"
      ],
      "taboo": [
        "不要让林默轻易解释真相。",
        "不要让身份压力没有后续代价。"
      ]
    }
  ]
}
```

------

# 十、宿主程序后台行为

`update_ledgers` 被调用后，宿主程序自动执行：

```text
1. 检查 action 字段合法性。
2. 根据 ledger 类型生成新 ID。
3. 根据 id 前缀校验账本目录。
4. 新增账本时写入 Markdown 模板。
5. update 时追加操盘记录，不覆盖旧记录。
6. archive 时移动文件到 archived/。
7. lock 时移动文件到 locked/。
8. unlock 时移动文件回 active/。
9. 自动更新 last_touched_chapter。
10. 自动计算 age 和 idle。
11. 检查 active 数量是否超过阈值。
12. 触发节奏熔断警告。
```

------

# 十一、硬校验规则

## 1. add 校验

```text
add 时必须包含：
- ledger
- title
- graph_refs
- note
```

否则拒绝执行。

------

## 2. update 校验

```text
update 时必须包含：
- id
- note
```

并且只能追加操盘记录，不允许覆盖旧记录。

------

## 3. archive 校验

```text
archive 时必须包含：
- id
- archive_reason
- reason
```

并且：

```text
DES 归档不能使用 collected。
COST 归档不能使用 repaid。
INFO 归档不能使用 collected / repaid。
```

------

## 4. cost 归档校验

代价账归档必须检测是否真的发生了代价支付。

例如以下情况可以归档：

```text
林默因污染失控。
林默失去某个盟友信任。
林默被迫欠下城主人情。
林默身份暴露风险实际扩大。
林默身体受到明确损伤。
```

以下情况不能归档：

```text
林默只是感觉有点不安。
旁白只是暗示未来可能出事。
作者暂时不想写这条线。
```

不能归档时，只能 update。

------

## 5. info_gap 归档校验

信息差归档必须说明结局类型：

```text
revealed      真相已揭开
expired       信息差已经失去戏剧价值
transformed   转化成新的信息差
merged        合并进更大的信息差
invalidated   因剧情调整作废
```

如果是 `transformed`，必须同时新增一条新 INFO 或相关 DES / COST。

------

## 6. desire 归档校验

欲望账归档必须说明是否派生新牵引力。

如果归档后没有任何新欲望、新代价、新信息差，系统应发出警告：

```text
警告：当前章节偿还 DES-004 后没有派生新牵引力，可能导致追读动力下降。
```

------

# 十二、节奏熔断规则

为了避免账本堆积，宿主程序需要定期检查：

```text
active/desire 数量 > 7
→ 警告：欲望账过多，读者可能疲劳。下一章必须偿还或合并。

active/cost 数量 > 7
→ 警告：代价账过多，主角欠债过重。下一章必须收取或转化。

active/info_gap 数量 > 7
→ 警告：信息差过多，认知状态可能混乱。下一章必须利用、锁定或归档。
```

同时检查 idle：

```text
DES 超过 5 章未 touched
→ 下一章必须处理：偿还、加息、合并或归档。

COST 超过 8 章未 touched
→ 下一章必须暗示、加重、收取或转化。

INFO 超过 8 章未 touched
→ 下一章必须利用、锁定、揭露、转化或归档。
```

------

# 十三、Planner 使用规则

Planner 每次规划章节前，必须调用：

```json
{
  "ledger_types": ["desire", "cost", "info_gap"],
  "include_locked": true
}
```

Planner 收到 Ledger Brief 后，必须输出本章账本策略：

```yaml
chapter_ledger_strategy:
  desire:
    primary:
      id: DES-004
      action: partial_repay
      reason: 反击赵玄阳已积压 3 章，本章必须给出爽点。
    secondary:
      id: DES-005
      action: seed
      reason: 偿还 DES-004 后派生赵家报复欲望。

  cost:
    primary:
      id: COST-009
      action: intensify
      reason: 林默使用诅咒之刃，需要表现污染代价。

  info_gap:
    primary:
      id: INFO-004
      action: use_and_intensify
      reason: 利用城主误判护短，但不能揭开真相。
```

Planner 禁止输出与 `exposure_policy` 冲突的计划。

例如：

```yaml
INFO-004:
  can_reveal: false
```

那么 Planner 不能安排：

```text
城主发现林默是假背景。
```

------

# 十四、Writer 使用规则

Writer 不直接读取完整账本。

Writer 只接收上下文装配器整理后的约束：

```text
本章必须处理：
- DES-004：林默反击赵玄阳，至少部分偿还。
- COST-009：诅咒之刃污染代价必须暗示。
- INFO-004：城主误判林默是古族后裔，可以利用，但不能揭开。

本章禁忌：
- 城主不能知道林默是假背景。
- 赵玄阳不能理解城主护短原因。
- 林默不能主动解释真相。
- 旁白不能提前讲透误判逻辑。
- 赵玄阳不能无代价退场。
```

Writer 的职责是：

```text
执行账本策略。
遵守认知锁。
制造情绪表达。
完成网文语感。
设计断章钩子。
```

Writer 禁止擅自新增或偿还重大账项。

如果写作过程中自然产生新账，只能在章节结束后交给 LedgerUpdaterAgent 判断是否入账。

------

# 十五、LedgerUpdaterAgent 使用规则

每章正文完成后，LedgerUpdaterAgent 必须阅读：

```text
1. 本章章纲
2. 本章正文
3. 本章 Ledger Brief
4. 本章 Writer 输出摘要
5. 本章审计报告
```

然后判断：

```text
1. 本章新增了哪些欲望？
2. 本章抬高了哪些欲望？
3. 本章偿还了哪些欲望？
4. 本章新增了哪些代价？
5. 本章加重或暗示了哪些代价？
6. 本章实际收取了哪些代价？
7. 本章新增了哪些信息差？
8. 本章利用或加深了哪些信息差？
9. 本章揭开、失效或转化了哪些信息差？
```

最后只输出 `update_ledgers` JSON，不直接操作文件系统。

------

# 十六、最终原则

三账本系统的最终原则是：

```text
账本轻，图谱重。
账本管债务，图谱管事实。
账本管操盘，图谱管真相。
账本给 Planner 方向，图谱给 Writer 事实。
账本负责追读牵引，审计官负责防止崩盘。
```

三账本不是设定集。

三账本是连载发动机。

它只维护当前仍然能制造爽点、压力、误判、反转和追读欲望的剧情债务。