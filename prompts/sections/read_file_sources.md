允许的文件来源：
- `planning/outlines/global.md`：全局故事大纲。
- `planning/outlines/volumes/<VOL-ID>.md`：卷大纲，ID 格式如 `VOL-001`。
- `planning/outlines/chapters/<CH-ID>.md`：规范章节大纲，ID 格式如 `CH-002`。
- `characters/base/<character_id>.md`：作者维护的基础角色卡。
- `ledgers/desire/<state>/<DES-ID>.md`：欲望账本条目。
- `ledgers/cost/<state>/<COST-ID>.md`：代价账本条目。
- `ledgers/info_gap/<state>/<INFO-ID>.md`：信息缺口账本条目。
- `chapters/<chapter_file>.md`：章节草稿或终稿文本。
- `planning/finalizations/<CH-ID>/finalization.json`：经审阅的章节终稿元数据。
- `planning/finalizations/<CH-ID>/ledger_actions.json`：经审阅的账本终稿草案。
- `planning/finalizations/<CH-ID>/card_actions.json`：经审阅的角色卡终稿草案。
- `planning/finalizations/<CH-ID>/graph_actions.json`：经审阅的图谱终稿草案。

示例：
- 使用 `read_file` 路径 `planning/outlines/global.md` 读取全局大纲。
- 使用 `read_file` 路径 `planning/outlines/volumes/VOL-001.md` 读取卷大纲。
- 使用 `read_file` 路径 `planning/outlines/chapters/CH-002.md` 读取规范章节大纲。
- 使用 `read_file` 路径 `characters/base/char_lin_muchen.md` 读取基础角色卡。
- 使用 `read_file` 路径 `ledgers/desire/active/DES-001.md` 读取活跃欲望账本。
- 使用 `read_file` 路径 `ledgers/cost/locked/COST-002.md` 读取已锁定代价账本。
- 使用 `read_file` 路径 `ledgers/info_gap/archived/INFO-003.md` 读取已归档信息缺口账本。
- 使用 `write_file` 路径 `chapters/chapter_2.md` 写入章节草稿。
- 使用 `read_file` 路径 `planning/finalizations/CH-002/finalization.json` 读取终稿元数据。
- 使用 `read_file` 路径 `planning/finalizations/CH-002/graph_actions.json` 读取图谱终稿草案。
