# 小说助手 Neo4j 图数据库设计 V2.0

## 一、核心原则

图数据库不是设定集。

图数据库负责回答五个问题：

```text
1. 发生了什么？
2. 发生后世界状态变成什么？
3. 谁知道什么？
4. 谁误以为什么？
5. 这件事产生了什么剧情债务？
```

三账本继续保持轻量调度层，图谱负责真实事实层。这个边界和你现有三账本方案是一致的：账本管操盘，图谱管事实。

------

# 二、总体分层

```text
Neo4j 图谱分 6 层：

1. 文本层
   Novel / Volume / Chapter / Scene

2. 事件层
   Event

3. 实体层
   Character / Faction / Location / Item / Concept / WorldRule

4. 状态层
   State

5. 认知层
   Truth / Belief / Secret / InfoGap

6. 操盘映射层
   LedgerRef / Hook / Payoff
```

------

# 三、节点设计

## 1. 文本层节点

### Novel

整本小说。

```cypher
(:Novel {
  id,
  title,
  genre,
  premise,
  status
})
```

### Volume

卷。

```cypher
(:Volume {
  id,
  title,
  order,
  summary,
  core_conflict
})
```

### Chapter

章。

```cypher
(:Chapter {
  id,
  title,
  order,
  summary,
  word_count,
  status
})
```

### Scene

场景容器。

```cypher
(:Scene {
  id,
  chapter_id,
  order,
  title,
  summary,
  pov_character_id,
  location_id,
  time_label
})
```

注意：
Scene 不等于事件。Scene 是容器，Event 才是“发生了什么”。

------

## 2. 事件层节点

### Event

小说里真正发生的事情。

```cypher
(:Event {
  id,
  type,
  title,
  summary,
  chapter_id,
  scene_id,
  order,
  importance,
  is_confirmed
})
```

`type` 建议枚举：

```text
action          行动
conflict        冲突
conversation    对话
decision        决策
revelation      揭示
mislead         误导
transaction     交易
movement        移动
relationship    关系变化
inner_change    心理变化
```

例如：

```text
EVT-037-01：赵玄阳当众逼迫林默
EVT-037-02：林默使用诅咒之刃反击
EVT-037-03：城主误判林默身份并护短
```

------

## 3. 实体层节点

### Character

人物。

```cypher
(:Character {
  id,
  name,
  aliases,
  role,
  status,
  short_profile,
  current_location_id,
  current_goal,
  first_appear_chapter,
  last_seen_chapter
})
```

### Faction

组织 / 阵营 / 家族 / 公司 / 门派。

```cypher
(:Faction {
  id,
  name,
  type,
  summary,
  status
})
```

### Location

地点。

```cypher
(:Location {
  id,
  name,
  type,
  summary,
  parent_location_id
})
```

### Item

物品。

```cypher
(:Item {
  id,
  name,
  type,
  summary,
  status,
  current_holder_id
})
```

### Concept

抽象概念。

用于身份、传言、制度、头衔、秘密名称等。

```cypher
(:Concept {
  id,
  name,
  type,
  summary
})
```

例如：

```text
古族后裔
禁忌血脉
城主继承权
赵家脸面
```

### WorldRule

世界规则。

```cypher
(:WorldRule {
  id,
  name,
  type,
  summary,
  constraint_text,
  severity
})
```

这个节点暂时不做战力，只存通用规则：

```text
贵族不得公开处决平民
城主府不得介入家族私斗
诅咒之物使用后必有副作用
```

------

## 4. 状态层节点

### State

这是 V2 最重要的节点之一。

所有“当前状态”都不应该只写在 Character / Item 属性里，而应该有历史状态节点。

```cypher
(:State {
  id,
  type,
  subject_id,
  value,
  summary,
  valid_from_chapter,
  valid_from_event,
  valid_to_chapter,
  valid_to_event,
  is_current
})
```

`type` 建议枚举：

```text
location_state       位置状态
possession_state     持有状态
relationship_state   关系状态
injury_state         伤势状态
emotion_state        情绪状态
goal_state           目标状态
reputation_state     名声状态
identity_state       身份状态
promise_state        承诺状态
risk_state           风险状态
```

例如：

```text
STATE-037-01
type: possession_state
subject: 诅咒之刃
value: 当前由林默持有
valid_from_event: EVT-037-02
is_current: true
STATE-037-02
type: reputation_state
subject: 林默
value: 在赵玄阳眼中疑似有强大背景
valid_from_event: EVT-037-03
is_current: true
```

------

## 5. 认知层节点

这是防止 AI 开天眼的核心。

### Truth

客观真相。

```cypher
(:Truth {
  id,
  summary,
  truth_type,
  established_chapter,
  established_event,
  is_active
})
```

例如：

```text
TRUTH-004：林默不是古族后裔
```

### Belief

某个角色相信的东西。

```cypher
(:Belief {
  id,
  holder_id,
  summary,
  belief_type,
  confidence,
  source_event_id,
  is_true,
  is_active
})
```

例如：

```text
BELIEF-004：城主认为林默是古族后裔
```

### Secret

秘密。

```cypher
(:Secret {
  id,
  summary,
  importance,
  status,
  created_chapter
})
```

`status`：

```text
hidden
partially_exposed
revealed
expired
```

### InfoGap

图谱里的信息差结构。

```cypher
(:InfoGap {
  id,
  title,
  summary,
  status,
  created_chapter,
  related_ledger_id
})
```

注意：
Markdown 里的 `INFO-004` 是账本项。
Neo4j 里的 `InfoGap` 是认知结构。

这能避免账本和图谱互相污染。

------

## 6. 操盘映射层节点

### LedgerRef

图谱里不存完整账本，但要能引用账本。

```cypher
(:LedgerRef {
  id,
  ledger_type,
  title,
  status
})
```

`ledger_type`：

```text
desire
cost
info_gap
```

例如：

```text
LEDGER-DES-004
LEDGER-COST-009
LEDGER-INFO-004
```

### Hook

钩子。

```cypher
(:Hook {
  id,
  title,
  summary,
  chapter_id,
  status
})
```

### Payoff

偿还 / 回收。

```cypher
(:Payoff {
  id,
  title,
  summary,
  chapter_id,
  payoff_type
})
```

------

# 四、关系设计

## 1. 文本结构关系

```cypher
(:Novel)-[:HAS_VOLUME]->(:Volume)
(:Volume)-[:HAS_CHAPTER]->(:Chapter)
(:Chapter)-[:HAS_SCENE]->(:Scene)
(:Scene)-[:HAS_EVENT]->(:Event)
```

------

## 2. 事件参与关系

```cypher
(:Event)-[:INVOLVES]->(:Character)
(:Event)-[:INVOLVES]->(:Item)
(:Event)-[:OCCURS_AT]->(:Location)
(:Event)-[:MENTIONS]->(:Concept)
(:Event)-[:USES_RULE]->(:WorldRule)
```

------

## 3. 状态变化关系

```cypher
(:Event)-[:ESTABLISHES]->(:State)
(:Event)-[:CHANGES]->(:State)
(:State)-[:OF_CHARACTER]->(:Character)
(:State)-[:OF_ITEM]->(:Item)
(:State)-[:OF_FACTION]->(:Faction)
(:State)-[:REPLACES]->(:State)
```

例如：

```text
EVT-037-02 建立 STATE：林默持有诅咒之刃
新 State REPLACES 旧 State：诅咒之刃无人持有
```

------

## 4. 认知关系

```cypher
(:Character)-[:BELIEVES]->(:Belief)
(:Belief)-[:ABOUT]->(:Character)
(:Belief)-[:ABOUT]->(:Item)
(:Belief)-[:ABOUT]->(:Concept)
(:Belief)-[:SOURCE_EVENT]->(:Event)

(:Belief)-[:CONTRADICTS]->(:Truth)
(:Belief)-[:MATCHES]->(:Truth)

(:Character)-[:KNOWS_TRUTH]->(:Truth)
(:Character)-[:DOES_NOT_KNOW]->(:Truth)

(:Secret)-[:KNOWN_BY]->(:Character)
(:Secret)-[:HIDDEN_FROM]->(:Character)
```

这部分就是认知锁。

Writer 写某角色视角时，只能读取：

```text
该角色 BELIEVES 的内容
该角色 KNOWS_TRUTH 的内容
该角色不知道的 Truth 禁止写进心理活动
```

这正好承接你原来“角色卡认知锁”的设计。

------

## 5. 信息差关系

```cypher
(:InfoGap)-[:HAS_TRUTH]->(:Truth)
(:InfoGap)-[:HAS_BELIEF]->(:Belief)
(:InfoGap)-[:VISIBLE_TO]->(:Character)
(:InfoGap)-[:HIDDEN_FROM]->(:Character)
(:InfoGap)-[:VISIBLE_TO_READER]->(:Novel)
(:InfoGap)-[:CREATED_BY]->(:Event)
(:InfoGap)-[:USED_BY]->(:Event)
(:InfoGap)-[:REVEALED_BY]->(:Event)
(:InfoGap)-[:REFS_LEDGER]->(:LedgerRef)
```

例如：

```text
INFOGAP-004：城主误判林默身份

HAS_TRUTH -> 林默不是古族后裔
HAS_BELIEF -> 城主认为林默是古族后裔
HIDDEN_FROM -> 赵玄阳
VISIBLE_TO_READER -> 小说读者
REFS_LEDGER -> LEDGER-INFO-004
```

------

## 6. 因果关系

不要只用 `CAUSES`。

建议使用：

```cypher
(:Event)-[:DIRECT_CAUSE]->(:Event)
(:Event)-[:ENABLES]->(:Event)
(:Event)-[:MOTIVATES]->(:Event)
(:Event)-[:ESCALATES]->(:Event)
(:Event)-[:PREVENTS]->(:Event)
(:Event)-[:MISLEADS]->(:Belief)
(:Event)-[:REVEALS]->(:Truth)
(:Event)-[:CREATES_LEDGER]->(:LedgerRef)
(:Event)-[:PAYS_OFF_LEDGER]->(:LedgerRef)
(:Event)-[:INTENSIFIES_LEDGER]->(:LedgerRef)
```

这比原来的 `CAUSES` 更适合小说。原设计里已经有 Scene 因果链，但颗粒度还不够。

------

## 7. 人物关系

```cypher
(:Character)-[:MEMBER_OF]->(:Faction)
(:Character)-[:KNOWS]->(:Character)
(:Character)-[:ALLY_OF]->(:Character)
(:Character)-[:ENEMY_OF]->(:Character)
(:Character)-[:OWES]->(:Character)
(:Character)-[:PROTECTS]->(:Character)
(:Character)-[:SUSPECTS]->(:Character)
```

这些关系可以带属性：

```cypher
{
  trust: 60,
  hostility: 30,
  since_chapter: "CH-012",
  last_changed_chapter: "CH-037",
  is_current: true
}
```

------

# 五、第37章示例

假设剧情是：

```text
赵玄阳羞辱林默。
林默使用诅咒之刃反击。
城主看到诅咒之刃，误以为林默是古族后裔。
城主护短。
赵玄阳误以为林默背后真有大势力。
```

图谱应该这样表达：

```text
Chapter CH-037
  HAS_SCENE Scene CH-037-S01
    HAS_EVENT EVT-037-01：赵玄阳羞辱林默
    HAS_EVENT EVT-037-02：林默使用诅咒之刃反击
    HAS_EVENT EVT-037-03：城主误判并护短
```

事件产生状态：

```text
EVT-037-02
  ESTABLISHES State：林默当前持有诅咒之刃
  ESTABLISHES State：赵玄阳败于林默
```

事件产生认知：

```text
EVT-037-03
  MISLEADS Belief：城主认为林默是古族后裔
```

认知对应真相：

```text
Belief：城主认为林默是古族后裔
  CONTRADICTS
Truth：林默不是古族后裔
```

事件产生账本映射：

```text
EVT-037-01
  CREATES_LEDGER DES-004：林默反击赵玄阳

EVT-037-02
  PAYS_OFF_LEDGER DES-004
  CREATES_LEDGER COST-009：诅咒之刃污染代价

EVT-037-03
  INTENSIFIES_LEDGER INFO-004：城主误判林默身份
  CREATES_LEDGER DES-005：赵玄阳败后报复
```

------

# 六、上下文检索方式

## Writer 写章节前，不查整张图

只查五类子图：

```text
1. 当前章节 / 场景上下文
2. 在场人物当前状态
3. 在场人物认知锁
4. 相关事件因果链
5. 相关账本映射
```

例如写城主出场时，查：

```cypher
MATCH (c:Character {id:"char_city_lord"})-[:BELIEVES]->(b:Belief)
OPTIONAL MATCH (b)-[:CONTRADICTS]->(t:Truth)
RETURN b.summary, b.confidence, t.summary
```

返回给 Writer：

```text
城主当前认知：
- 他相信林默是古族后裔。
- 他不知道林默其实不是古族后裔。
- 写城主视角时，不能让他意识到林默是在装。
```

------

# 七、每章写完后的更新流程

```text
1. LLM 抽取 Event
2. Event 挂到 Scene
3. 抽取实体变化
4. 写入 State
5. 抽取角色认知变化
6. 写入 Belief / Truth / InfoGap
7. 抽取因果关系
8. 写入 DIRECT_CAUSE / MISLEADS / REVEALS 等
9. 生成 LedgerRef 映射
10. 交给三账本系统决定 Markdown 账本如何更新
```

注意：
Neo4j 不直接决定三账本怎么归档。
Neo4j 只告诉 LedgerUpdaterAgent：

```text
这一章发生了什么事实。
哪些账本被触发。
哪些账本可能被偿还。
哪些信息差被利用或揭开。
```

------

# 八、第一版索引建议



# 九. 时间线层节点

### Timeline

表示一条时间线。

```
(:Timeline {
  id,
  name,
  type,        // main / character / faction / subplot / flashback
  summary,
  is_primary
})
```

常见类型：

```
main        主时间线
character   某个角色个人时间线
faction     某个势力时间线
subplot     支线时间线
flashback   回忆线
dream       梦境线
prophecy    预言线
```

------

### TimePoint

表示故事内部的一个确定时间点。

```
(:TimePoint {
  id,
  label,          // 第三日黄昏 / 王都历102年春 / CH-037后半夜
  global_order,   // 全书故事内排序
  local_order,    // 所属时间线内排序
  calendar_text,  // 可选：王都历102年三月初七
  chapter_id,
  scene_id,
  certainty       // exact / estimated / unknown
})
```

说明：

```
global_order 用于全书排序。
local_order 用于多线并行。
label 给人看。
certainty 表示时间是否精确。
```

------

### TimeSpan

表示持续一段时间的事件或状态。

```
(:TimeSpan {
  id,
  label,          // 林默昏迷三日 / 赵家围城七天
  duration_text,
  start_order,
  end_order,
  certainty
})
```

用于处理：

```
旅途三天
闭关七日
昏迷一夜
战争持续半月
人物失踪十年
```

```cypher
CREATE CONSTRAINT character_id IF NOT EXISTS
FOR (n:Character) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT event_id IF NOT EXISTS
FOR (n:Event) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT state_id IF NOT EXISTS
FOR (n:State) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT belief_id IF NOT EXISTS
FOR (n:Belief) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT truth_id IF NOT EXISTS
FOR (n:Truth) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT chapter_id IF NOT EXISTS
FOR (n:Chapter) REQUIRE n.id IS UNIQUE;

CREATE INDEX event_chapter IF NOT EXISTS
FOR (n:Event) ON (n.chapter_id);

CREATE INDEX state_current IF NOT EXISTS
FOR (n:State) ON (n.is_current);

CREATE INDEX belief_active IF NOT EXISTS
FOR (n:Belief) ON (n.is_active);
```



```cy
Timeline  管多条时间线
TimePoint 管精确时间点
TimeSpan  管持续时间段

Event 必须 AT_TIME
Scene 必须 AT_TIME / DURING
State 必须 VALID_FROM / VALID_TO
Belief 必须 FORMED_AT / INVALIDATED_AT
Truth 必须 ESTABLISHED_AT
因果关系必须通过时间顺序校验
```



# 十、V2.0 最终模型总结

这一版核心是：

```text
Chapter / Scene 负责文本结构
Event 负责发生了什么
State 负责世界状态怎么变
Truth 负责客观真相
Belief 负责角色认知
InfoGap 负责信息差结构
LedgerRef 负责和三账本联动
Evidence 后续负责证据回溯
```

第一版可以先不做 Evidence，也可以先做轻量字段：

```text
source_quote
source_chapter
source_scene
confidence
```

等系统稳定后再单独升级证据层。