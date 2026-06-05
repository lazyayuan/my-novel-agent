# Graph Viewer Enhancement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enhance the Graph tab in finalization_viewer.html with action type grouping, improved node display, relationship grouping with Chinese labels, and entity node modal popups.

**Architecture:** All changes are in a single HTML file (`finalization_viewer.html`). The existing `renderGraphTab()` function will be rewritten to group actions by type. New helper functions handle relationship grouping, entity modals, and TimePoint formatting. Existing `computeLineDiff()` and `renderCollapseGroup()` are reused.

**Tech Stack:** Vanilla HTML/CSS/JavaScript, no dependencies.

---

### Task 1: Add CSS for Modal and New Styles

**Files:**
- Modify: `finalization_viewer.html:1-367` (CSS section)

- [ ] **Step 1: Add modal overlay and card CSS**

Add after the existing `.drop-active` rule (line 366):

```css
/* ── Entity Modal ── */
.modal-overlay {
  position: fixed; top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.6); z-index: 1000;
  display: flex; align-items: center; justify-content: center;
}
.modal-card {
  background: var(--bg-surface); border: 1px solid var(--border);
  border-radius: 12px; width: 420px; max-height: 80vh;
  overflow-y: auto; box-shadow: 0 8px 32px rgba(0,0,0,0.4);
}
.modal-header {
  padding: 16px 20px; border-bottom: 1px solid var(--border);
  display: flex; align-items: center; gap: 10px;
}
.modal-header .modal-icon { font-size: 20px; }
.modal-header .modal-kind {
  font-size: 11px; font-weight: 700; padding: 2px 8px;
  border-radius: 4px; text-transform: uppercase; letter-spacing: 0.5px;
}
.modal-header .modal-id {
  font-family: 'Cascadia Code', 'Fira Code', monospace;
  font-size: 12px; color: var(--text-muted); flex: 1;
}
.modal-header .modal-close {
  cursor: pointer; font-size: 18px; color: var(--text-muted);
  background: none; border: none; padding: 4px 8px;
}
.modal-header .modal-close:hover { color: var(--text); }
.modal-body { padding: 16px 20px; }
.modal-field {
  margin-bottom: 12px;
}
.modal-field-name {
  font-size: 11px; font-weight: 600; color: var(--text-muted);
  text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 4px;
}
.modal-field-value {
  font-size: 13px; color: var(--text); line-height: 1.6;
}
.modal-section {
  margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--border);
}
.modal-section-title {
  font-size: 12px; font-weight: 600; color: var(--text-dim); margin-bottom: 8px;
}

/* ── Action Group Header ── */
.action-group {
  margin-bottom: 16px; background: var(--bg-surface);
  border: 1px solid var(--border); border-radius: 8px; overflow: hidden;
}
.action-group-header {
  padding: 12px 16px; font-size: 14px; font-weight: 600;
  color: var(--text); cursor: pointer; display: flex;
  align-items: center; justify-content: space-between;
  transition: background 0.15s;
}
.action-group-header:hover { background: var(--bg-hover); }
.action-group-header .group-icon { margin-right: 8px; }
.action-group-header .group-count {
  font-size: 11px; background: var(--bg-card);
  padding: 2px 8px; border-radius: 10px; color: var(--text-muted);
}
.action-group-body { border-top: 1px solid var(--border); }
.action-group-body.collapsed { display: none; }

/* ── Relationship Item ── */
.rel-row {
  padding: 4px 12px; font-size: 12px; display: flex;
  align-items: center; gap: 6px; border-bottom: 1px solid #21262d;
}
.rel-row:last-child { border-bottom: none; }
.rel-row .rel-from {
  font-family: 'Cascadia Code', 'Fira Code', monospace;
  font-size: 11px; color: var(--text-muted); min-width: 100px;
}
.rel-row .rel-arrow { color: var(--text-muted); font-size: 11px; }
.rel-row .rel-to {
  font-family: 'Cascadia Code', 'Fira Code', monospace;
  font-size: 11px; color: var(--accent); cursor: pointer;
  min-width: 100px;
}
.rel-row .rel-to:hover { text-decoration: underline; }
.rel-row .rel-label {
  font-size: 11px; font-weight: 600; margin-left: auto;
}

/* ── Node Badge ── */
.node-badge {
  font-size: 11px; font-weight: 700; padding: 1px 6px;
  border-radius: 3px; margin-right: 4px;
}
.node-badge.new { background: #3fb95033; color: #56d364; }
.node-badge.update { background: #d2992233; color: #e3b341; }
```

- [ ] **Step 2: Verify CSS is valid**

Open `finalization_viewer.html` in browser, check no CSS parse errors in console.

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add CSS for modal and action group styles"
```

---

### Task 2: Add Data Structure Helpers

**Files:**
- Modify: `finalization_viewer.html:1070-1072` (before renderGraphTab)

- [ ] **Step 1: Add relationship type mapping and entity type config**

Add before `renderGraphTab()` function:

```javascript
// ══════════════════════════════════════════════════════════
// Graph Enhancement Constants
// ══════════════════════════════════════════════════════════

const REL_GROUP_MAP = {
  HAS_SCENE: { group: '结构', label: '包含场景' },
  HAS_EVENT: { group: '结构', label: '包含事件' },
  HAS_TIMEPOINT: { group: '结构', label: '包含时间点' },
  AT_TIME: { group: '时空', label: '发生于时间' },
  OCCURS_AT: { group: '时空', label: '发生于地点' },
  VALID_FROM: { group: '时空', label: '生效于' },
  INVOLVES: { group: '角色', label: '涉及角色' },
  OF_CHARACTER: { group: '角色', label: '属于角色' },
  MENTIONS: { group: '提及', label: '提及' },
  SOURCE_EVENT: { group: '因果', label: '来源事件' },
  FORMED_AT: { group: '因果', label: '形成于' },
  DIRECT_CAUSE: { group: '因果', label: '直接导致' },
  ENABLES: { group: '因果', label: '促成' },
  MOTIVATES: { group: '因果', label: '激发' },
  INTENSIFIES_LEDGER: { group: '账本', label: '强化账本' },
  CREATES_LEDGER: { group: '账本', label: '创建账本' },
  LINKS_LEDGER: { group: '账本', label: '关联账本' },
};

const REL_GROUP_ICONS = {
  '结构': '🏗️', '时空': '🕐', '角色': '👤',
  '提及': '💬', '因果': '⚡', '账本': '📚',
};

const ENTITY_TYPE_CONFIG = {
  Location: { icon: '📍', fields: ['name', 'location_type', 'island', 'description'] },
  Character: { icon: '👤', fields: ['name', 'aliases', 'description'] },
  Concept: { icon: '💡', fields: ['name', 'description'] },
  Timeline: { icon: '⏱️', fields: ['name', 'description'] },
};

const NODE_KIND_ICONS = {
  Chapter: '📖', Scene: '🎬', Event: '⚡', TimePoint: '🕐',
  Truth: '✅', Character: '👤', Location: '📍', Concept: '💡',
  Timeline: '⏱️', State: '📍', Belief: '🧠', InfoGap: '❓',
};

let entityModalStack = [];
```

- [ ] **Step 2: Verify no syntax errors**

Open in browser, check console for JS errors.

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add graph enhancement constants and mappings"
```

---

### Task 3: Add Entity Modal Functions

**Files:**
- Modify: `finalization_viewer.html` (after renderCollapseGroup, before getRelClass)

- [ ] **Step 1: Add renderEntityModal function**

```javascript
function renderEntityModal(nodeId, allNodeActions, allRelActions) {
  // Find node in allNodeActions
  let nodeData = null;
  for (const a of allNodeActions) {
    const merged = { ...(a.node || {}), ...(a.new || {}) };
    if (merged.id === nodeId) {
      nodeData = merged;
      break;
    }
  }

  const config = ENTITY_TYPE_CONFIG[nodeData?.kind] || null;
  const icon = config?.icon || NODE_KIND_ICONS[nodeData?.kind] || '❓';
  const kind = nodeData?.kind || 'Unknown';

  let html = `<div class="modal-overlay" onclick="closeEntityModal(event)">
    <div class="modal-card" onclick="event.stopPropagation()">
      <div class="modal-header">
        <span class="modal-icon">${icon}</span>
        <span class="modal-kind kind-${kind.toLowerCase()}">${esc(kind)}</span>
        <span class="modal-id">${esc(nodeId)}</span>
        <button class="modal-close" onclick="closeEntityModal()">✕</button>
      </div>
      <div class="modal-body">`;

  if (nodeData && config) {
    // Show fields
    for (const field of config.fields) {
      const val = nodeData[field];
      if (val !== undefined && val !== null && val !== '') {
        const display = Array.isArray(val) ? val.join(', ') : String(val);
        html += `<div class="modal-field">
          <div class="modal-field-name">${esc(field)}</div>
          <div class="modal-field-value">${esc(display)}</div>
        </div>`;
      }
    }
  } else {
    html += `<div style="color:var(--text-muted);font-size:13px">节点详情不可用（未在本章定义）</div>`;
  }

  // Show relationships involving this node
  const incoming = allRelActions.filter(r => r.to_id === nodeId);
  const outgoing = allRelActions.filter(r => r.from_id === nodeId);

  if (incoming.length || outgoing.length) {
    html += `<div class="modal-section">
      <div class="modal-section-title">关联关系 (${incoming.length + outgoing.length})</div>`;

    for (const r of incoming) {
      const info = REL_GROUP_MAP[r.type] || { label: r.type };
      html += `<div class="rel-row">
        <span class="rel-from">${esc(r.from_id)}</span>
        <span class="rel-arrow">→</span>
        <span class="rel-to" onclick="openEntityFromModal('${esc(r.from_id)}')">${esc(nodeId)}</span>
        <span class="rel-label" style="color:var(--text-muted)">${esc(info.label)}</span>
      </div>`;
    }
    for (const r of outgoing) {
      const info = REL_GROUP_MAP[r.type] || { label: r.type };
      html += `<div class="rel-row">
        <span class="rel-from">${esc(nodeId)}</span>
        <span class="rel-arrow">→</span>
        <span class="rel-to" onclick="openEntityFromModal('${esc(r.to_id)}')">${esc(r.to_id)}</span>
        <span class="rel-label" style="color:var(--text-muted)">${esc(info.label)}</span>
      </div>`;
    }
    html += `</div>`;
  }

  html += `</div></div></div>`;
  return html;
}

function openEntityModal(nodeId, allNodeActions, allRelActions) {
  const modalHtml = renderEntityModal(nodeId, allNodeActions, allRelActions);
  const container = document.getElementById('entityModalContainer');
  container.innerHTML = modalHtml;
  entityModalStack = [{ nodeId, allNodeActions, allRelActions }];
}

function openEntityFromModal(nodeId) {
  if (!entityModalStack.length) return;
  const ctx = entityModalStack[entityModalStack.length - 1];
  const modalHtml = renderEntityModal(nodeId, ctx.allNodeActions, ctx.allRelActions);
  const container = document.getElementById('entityModalContainer');
  container.innerHTML = modalHtml;
  entityModalStack.push({ nodeId, ...ctx });
}

function closeEntityModal(event) {
  if (event && event.target !== event.currentTarget) return;
  if (entityModalStack.length > 1) {
    entityModalStack.pop();
    const ctx = entityModalStack[entityModalStack.length - 1];
    const modalHtml = renderEntityModal(ctx.nodeId, ctx.allNodeActions, ctx.allRelActions);
    document.getElementById('entityModalContainer').innerHTML = modalHtml;
  } else {
    entityModalStack = [];
    document.getElementById('entityModalContainer').innerHTML = '';
  }
}
```

- [ ] **Step 2: Add modal container div to HTML body**

In the HTML body, add before the closing `</body>` tag (around line 403):

```html
<div id="entityModalContainer"></div>
```

- [ ] **Step 3: Test modal opens**

Open in browser, manually call `openEntityModal('su_yan', [], [])` in console to verify modal renders.

- [ ] **Step 4: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add entity modal popup functions"
```

---

### Task 4: Add Relationship Grouping Helper

**Files:**
- Modify: `finalization_viewer.html` (after entity modal functions)

- [ ] **Step 1: Add renderRelationshipsGroup function**

```javascript
function renderRelationshipsGroup(relActions) {
  // Group by relationship type
  const groups = {};
  for (const r of relActions) {
    const info = REL_GROUP_MAP[r.type] || { group: '其他', label: r.type };
    const g = info.group;
    if (!groups[g]) groups[g] = [];
    groups[g].push({ ...r, label: info.label });
  }

  // Render each group
  let html = '';
  const groupOrder = ['结构', '时空', '角色', '提及', '因果', '账本', '其他'];
  for (const gName of groupOrder) {
    const items = groups[gName];
    if (!items || !items.length) continue;

    const icon = REL_GROUP_ICONS[gName] || '🔗';
    const groupId = 'rel_' + gName;

    html += `<div class="collapse-group">
      <div class="collapse-group-header" onclick="toggleCollapseGroup('${groupId}')">
        <span>${icon} ${gName}关系</span>
        <span class="group-count">${items.length}</span>
      </div>
      <div class="collapse-group-body collapsed" id="${groupId}">`;

    for (const r of items) {
      const isEntity = ENTITY_TYPE_CONFIG[getNodeKind(r.to_id)] !== undefined;
      const toClass = isEntity ? 'rel-to' : '';
      const toOnclick = isEntity ? `onclick="openEntityModal('${esc(r.to_id)}', _currentNodeActions, _currentRelActions)"` : '';

      html += `<div class="rel-row">
        <span class="rel-from">${esc(r.from_id)}</span>
        <span class="rel-arrow">→</span>
        <span class="${toClass}" ${toOnclick}>${esc(r.to_id)}</span>
        <span class="rel-label">${esc(r.label)}</span>
      </div>`;
    }

    html += `</div></div>`;
  }

  return html;
}

function getNodeKind(nodeId) {
  // Look up in global entity map (set during renderGraphTab)
  return (window._entityKindMap || {})[nodeId] || '';
}
```

- [ ] **Step 2: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add relationship grouping helper with Chinese labels"
```

---

### Task 5: Rewrite renderGraphTab with Action Type Grouping

**Files:**
- Modify: `finalization_viewer.html:1073-1242` (renderGraphTab function)

- [ ] **Step 1: Replace renderGraphTab function**

Replace the entire `renderGraphTab` function with:

```javascript
function renderGraphTab(p) {
  const actions = p.graph_actions || [];
  if (!actions.length) return '<div style="color:var(--text-muted);padding:20px">无 graph 操作</div>';

  // Separate by operation type
  const newNodeActions = [];  // upsert_node, old is empty
  const updateNodeActions = []; // upsert_node, old has data
  const relActions = actions.filter(a => a.op === 'upsert_relationship');
  const stateActions = actions.filter(a => a.op === 'replace_current_state');
  const beliefActions = actions.filter(a => a.op === 'record_belief');
  const infoGapActions = actions.filter(a => a.op === 'record_info_gap');
  const ledgerRefActions = actions.filter(a => a.op === 'link_ledger_ref');

  // Split upsert_node into new vs update
  for (const a of actions) {
    if (a.op !== 'upsert_node') continue;
    const old = a.old || {};
    if (Object.keys(old).length === 0) {
      newNodeActions.push(a);
    } else {
      updateNodeActions.push(a);
    }
  }

  // Build merged node helper
  const getMergedNode = (a) => ({ ...(a.node || {}), ...(a.new || {}) });

  // Build entity kind map for relationship display
  window._entityKindMap = {};
  for (const a of [...newNodeActions, ...updateNodeActions]) {
    const merged = getMergedNode(a);
    if (merged.id && merged.kind) window._entityKindMap[merged.id] = merged.kind;
  }

  // Store current actions for modal callbacks
  window._currentNodeActions = [...newNodeActions, ...updateNodeActions];
  window._currentRelActions = relActions;

  // Summary bar
  let html = `<div class="summary-bar">
    <span class="s-item">🆕 <span class="s-num">${newNodeActions.length}</span> 新增节点</span>
    <span class="s-item">🔄 <span class="s-num">${updateNodeActions.length}</span> 更新节点</span>
    <span class="s-item">🔗 <span class="s-num">${relActions.length}</span> 关系</span>
    <span class="s-item">📍 <span class="s-num">${stateActions.length}</span> 状态</span>
    <span class="s-item">🧠 <span class="s-num">${beliefActions.length}</span> 信念</span>
    <span class="s-item">❓ <span class="s-num">${infoGapActions.length}</span> 信息缺口</span>
    <span class="s-item">📚 <span class="s-num">${ledgerRefActions.length}</span> 账本关联</span>
  </div>`;

  // Group 1: New Nodes (hierarchical tree)
  if (newNodeActions.length) {
    html += renderNewNodesGroup(newNodeActions, getMergedNode);
  }

  // Group 2: Update Nodes (with diff)
  if (updateNodeActions.length) {
    html += renderUpdateNodesGroup(updateNodeActions, getMergedNode);
  }

  // Group 3: Relationships (grouped by type)
  if (relActions.length) {
    html += `<div class="action-group">
      <div class="action-group-header" onclick="toggleActionGroup('grp_rels')">
        <span><span class="group-icon">🔗</span> 新增关系</span>
        <span class="group-count">${relActions.length}</span>
      </div>
      <div class="action-group-body" id="grp_rels">
        ${renderRelationshipsGroup(relActions)}
      </div>
    </div>`;
  }

  // Group 4: States
  if (stateActions.length) {
    html += renderCollapseGroup('状态更新', '📍', stateActions, a => {
      const s = a.state || {};
      return `<span class="ci-id">${esc(s.id || '?')}</span>
        <span class="ci-detail">${esc(s.value || '')}</span>
        <span class="ci-value" style="color:var(--orange)">${esc(s.type || '?')}</span>
        <span class="ci-value">subject: ${esc(s.subject_id || '?')}</span>`;
    });
  }

  // Group 5: Beliefs
  if (beliefActions.length) {
    html += renderCollapseGroup('信念记录', '🧠', beliefActions, a => {
      const b = a.belief || {};
      return `<span class="ci-id">${esc(b.id || '?')}</span>
        <span class="ci-detail">${esc(b.summary || '')}</span>
        <span class="ci-value" style="color:var(--purple)">holder: ${esc(b.holder_id || '?')}</span>
        <span class="ci-value" style="color:var(--yellow)">conf: ${b.confidence || '?'}</span>`;
    });
  }

  // Group 6: Info Gaps
  if (infoGapActions.length) {
    html += renderCollapseGroup('信息缺口', '❓', infoGapActions, a => {
      const ig = a.info_gap || {};
      return `<span class="ci-id">${esc(ig.id || '?')}</span>
        <span class="ci-detail">${esc(ig.question || '')}</span>
        <span class="ci-value" style="color:var(--red)">${esc(ig.status || '?')}</span>`;
    });
  }

  // Group 7: Ledger Refs
  if (ledgerRefActions.length) {
    html += renderCollapseGroup('账本关联', '📚', ledgerRefActions, a => {
      const ledger = a.ledger || {};
      return `<span class="ci-id">${esc(a.event_id || '?')}</span>
        <span class="ci-arrow">→</span>
        <span class="ci-value" style="color:var(--green)">${esc(ledger.id || '?')}</span>
        <span class="tag-item ${ledger.ledger_type === 'desire' ? 'green' : ledger.ledger_type === 'cost' ? 'orange' : 'blue'}">${esc(ledger.ledger_type || '?')}</span>
        <span class="ci-value">${esc(a.relationship || '?')}</span>`;
    });
  }

  return html;
}
```

- [ ] **Step 2: Add toggleActionGroup function**

```javascript
function toggleActionGroup(id) {
  const el = document.getElementById(id);
  if (el) el.classList.toggle('collapsed');
}
```

- [ ] **Step 3: Test grouping renders**

Open in browser, verify summary bar shows correct counts, groups are collapsible.

- [ ] **Step 4: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): rewrite renderGraphTab with action type grouping"
```

---

### Task 6: Add renderNewNodesGroup Function

**Files:**
- Modify: `finalization_viewer.html` (after renderGraphTab)

- [ ] **Step 1: Add renderNewNodesGroup function**

```javascript
function renderNewNodesGroup(nodeActions, getMergedNode) {
  // Build hierarchy: Chapter → Scene → Event/TimePoint
  const chapters_nodes = nodeActions.filter(a => getMergedNode(a).kind === 'Chapter');
  const scenes = nodeActions.filter(a => getMergedNode(a).kind === 'Scene');
  const events = nodeActions.filter(a => getMergedNode(a).kind === 'Event');
  const timepoints = nodeActions.filter(a => getMergedNode(a).kind === 'TimePoint');
  const truths = nodeActions.filter(a => getMergedNode(a).kind === 'Truth');

  // Build scene → events/timepoints map
  const sceneEvents = {};
  const sceneTimepoints = {};
  for (const a of events) {
    const node = getMergedNode(a);
    const sid = node.scene_id || node.source_scene || '';
    if (!sceneEvents[sid]) sceneEvents[sid] = [];
    sceneEvents[sid].push(a);
  }
  for (const a of timepoints) {
    const node = getMergedNode(a);
    const sid = node.scene_id || '';
    if (!sceneTimepoints[sid]) sceneTimepoints[sid] = [];
    sceneTimepoints[sid].push(a);
  }

  let html = `<div class="action-group">
    <div class="action-group-header" onclick="toggleActionGroup('grp_new_nodes')">
      <span><span class="group-icon">🆕</span> 新增节点</span>
      <span class="group-count">${nodeActions.length}</span>
    </div>
    <div class="action-group-body" id="grp_new_nodes">`;

  html += '<div class="graph-tree">';

  // Chapter nodes
  for (const ch of chapters_nodes) {
    const node = getMergedNode(ch);
    html += `<div class="graph-node chapter-node">`;
    html += renderGraphNodeHeader(node, 'new');
    html += '<div class="graph-node-body open">';

    // Scenes under this chapter
    const chapterScenes = scenes.filter(a => {
      const n = getMergedNode(a);
      return n.chapter_id === node.id || n.source_chapter === node.id;
    }).sort((a, b) => (getMergedNode(a).order || 0) - (getMergedNode(b).order || 0));

    for (const sc of chapterScenes) {
      const sceneNode = getMergedNode(sc);
      html += `<div class="graph-node scene-node">`;
      html += renderGraphNodeHeader(sceneNode, 'new');

      const myEvents = (sceneEvents[sceneNode.id] || []).sort((a, b) => (getMergedNode(a).order || 0) - (getMergedNode(b).order || 0));
      const myTps = sceneTimepoints[sceneNode.id] || [];

      html += '<div class="graph-node-body open">';

      // Timepoints first
      for (const tp of myTps) {
        const tpNode = getMergedNode(tp);
        html += `<div class="graph-node time-node">`;
        html += renderGraphNodeHeader(tpNode, 'new');
        html += `</div>`;
      }

      // Events
      for (const ev of myEvents) {
        const evNode = getMergedNode(ev);
        html += `<div class="graph-node event-node">`;
        html += renderGraphNodeHeader(evNode, 'new');
        html += `</div>`;
      }

      html += '</div>'; // scene body
      html += '</div>'; // scene node
    }

    html += '</div>'; // chapter body
    html += '</div>'; // chapter node
  }

  // Truths (not under scenes)
  if (truths.length) {
    for (const tr of truths) {
      const trNode = getMergedNode(tr);
      html += `<div class="graph-node" style="border-left-color:var(--yellow)">`;
      html += renderGraphNodeHeader(trNode, 'new');
      html += `</div>`;
    }
  }

  html += '</div>'; // graph-tree
  html += '</div></div>'; // action-group-body, action-group
  return html;
}
```

- [ ] **Step 2: Test new nodes group renders**

Open in browser, verify Chapter → Scene → Event/TimePoint hierarchy displays.

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add renderNewNodesGroup with hierarchical tree"
```

---

### Task 7: Add renderUpdateNodesGroup Function

**Files:**
- Modify: `finalization_viewer.html` (after renderNewNodesGroup)

- [ ] **Step 1: Add renderUpdateNodesGroup function**

```javascript
function renderUpdateNodesGroup(nodeActions, getMergedNode) {
  let html = `<div class="action-group">
    <div class="action-group-header" onclick="toggleActionGroup('grp_update_nodes')">
      <span><span class="group-icon">🔄</span> 更新节点</span>
      <span class="group-count">${nodeActions.length}</span>
    </div>
    <div class="action-group-body" id="grp_update_nodes">`;

  for (const a of nodeActions) {
    const node = a.node || {};
    const old = a.old || {};
    const newFields = a.new || {};
    const kind = node.kind || '?';
    const id = node.id || '';
    const kindClass = `kind-${kind.toLowerCase()}`;

    html += `<div class="action-card">
      <div class="action-card-header" onclick="toggleCard(this)">
        <span class="node-badge update">↻</span>
        <span class="node-kind ${kindClass}">${esc(kind)}</span>
        <span class="action-id">${esc(id)}</span>
      </div>
      <div class="action-card-body">`;

    // Show diff for each changed field
    const allKeys = new Set([...Object.keys(old), ...Object.keys(newFields)]);
    for (const key of allKeys) {
      if (key === 'kind' || key === 'id' || key === 'uid' || key === 'project_id') continue;
      const oldVal = old[key];
      const newVal = newFields[key];

      if (JSON.stringify(oldVal) === JSON.stringify(newVal)) continue;

      html += `<div class="diff-field">
        <div class="diff-field-name">${esc(key)}</div>`;

      if (typeof oldVal === 'string' && typeof newVal === 'string') {
        const diff = computeLineDiff(oldVal, newVal);
        for (const line of diff) {
          if (line.type === 'del') {
            html += `<div class="diff-line del">- ${esc(line.text)}</div>`;
          } else if (line.type === 'add') {
            html += `<div class="diff-line add">+ ${esc(line.text)}</div>`;
          } else {
            html += `<div class="diff-line ctx">  ${esc(line.text)}</div>`;
          }
        }
      } else {
        if (oldVal !== undefined) {
          html += `<div class="diff-line del">- ${esc(JSON.stringify(oldVal))}</div>`;
        }
        if (newVal !== undefined) {
          html += `<div class="diff-line add">+ ${esc(JSON.stringify(newVal))}</div>`;
        }
      }
      html += `</div>`;
    }

    html += `</div></div>`;
  }

  html += '</div></div>'; // action-group-body, action-group
  return html;
}
```

- [ ] **Step 2: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): add renderUpdateNodesGroup with diff display"
```

---

### Task 8: Update renderGraphNodeHeader for Better Display

**Files:**
- Modify: `finalization_viewer.html:1244-1292` (renderGraphNodeHeader function)

- [ ] **Step 1: Replace renderGraphNodeHeader function**

```javascript
function renderGraphNodeHeader(node, badgeType) {
  const kind = node.kind || '?';
  const id = node.id || '';
  const kindClass = `kind-${kind.toLowerCase()}`;

  // Format title based on node kind
  let title = '';
  if (kind === 'TimePoint') {
    // TimePoint: display (calendar_date)
    const display = node.display || '';
    const calDate = node.calendar_date || '';
    title = display ? `${display}` : '';
    if (calDate) title += ` (${calDate})`;
    if (!title) title = id;
  } else {
    title = node.title || node.summary || node.question || node.label || node.name || '';
  }

  // Badge
  let badgeHtml = '';
  if (badgeType === 'new') {
    badgeHtml = '<span class="node-badge new">○</span>';
  } else if (badgeType === 'update') {
    badgeHtml = '<span class="node-badge update">↻</span>';
  }

  // Meta info
  let metaHtml = '';
  if (node.importance) {
    const stars = '★'.repeat(Math.min(node.importance, 5));
    metaHtml += `<span class="importance">${stars}</span>`;
  }
  if (node.type) metaHtml += `<span class="type-tag">${esc(node.type)}</span>`;
  if (node.is_confirmed) metaHtml += `<span class="confirmed">✓</span>`;
  if (node.certainty) metaHtml += `<span class="type-tag">${esc(node.certainty)}</span>`;

  let html = `<div class="graph-node-header" onclick="toggleGraphNode(this)">
    ${badgeHtml}
    <span class="node-kind ${kindClass}">${esc(kind)}</span>
    <span class="node-id">${esc(id)}</span>
    <span class="node-title">${esc(title).slice(0, 80)}</span>
    <span class="node-meta">${metaHtml}</span>
  </div>`;

  // Body: show summary/description/source_quote
  html += `<div class="graph-node-body open">`;
  if (node.source_quote) {
    html += `<div class="source-quote">${esc(node.source_quote)}</div>`;
  }
  if (node.summary && kind !== 'TimePoint') {
    html += `<div class="summary-text">${esc(node.summary)}</div>`;
  }
  if (node.description) {
    html += `<div class="summary-text">${esc(node.description)}</div>`;
  }
  // Scene extra info
  if (kind === 'Scene') {
    const extras = [];
    if (node.location_id) extras.push(`📍 ${esc(node.location_id)}`);
    if (node.pov_character_id) extras.push(`👤 ${esc(node.pov_character_id)}`);
    if (extras.length) {
      html += `<div style="font-size:12px;color:var(--text-muted);margin-top:4px">${extras.join(' · ')}</div>`;
    }
  }
  html += `</div>`;

  return html;
}
```

- [ ] **Step 2: Test TimePoint display**

Open in browser, verify TimePoint shows `display (calendar_date)` format.

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): update renderGraphNodeHeader with improved display"
```

---

### Task 9: Update renderCollapseGroup for Reuse

**Files:**
- Modify: `finalization_viewer.html:1294-1309` (renderCollapseGroup function)

- [ ] **Step 1: Update renderCollapseGroup to accept custom id**

```javascript
function renderCollapseGroup(title, icon, items, renderFn, customId) {
  const id = customId || ('cg_' + title.replace(/\s/g, '_'));
  let html = `<div class="action-group">
    <div class="action-group-header" onclick="toggleActionGroup('${id}')">
      <span><span class="group-icon">${icon}</span> ${title}</span>
      <span class="group-count">${items.length}</span>
    </div>
    <div class="action-group-body collapsed" id="${id}">`;

  for (const item of items) {
    html += `<div class="collapse-item">${renderFn(item)}</div>`;
  }

  html += `</div></div>`;
  return html;
}
```

- [ ] **Step 2: Verify old collapse groups still work**

Check that state/belief/infoGap/ledgerRef groups render correctly.

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): update renderCollapseGroup for action group reuse"
```

---

### Task 10: Integration Test and Cleanup

**Files:**
- Modify: `finalization_viewer.html` (cleanup)

- [ ] **Step 1: Remove old getRelClass function**

The `getRelClass` function is no longer needed since we use `REL_GROUP_MAP` now. Remove it (around line 1311-1318).

- [ ] **Step 2: Full integration test**

1. Open `finalization_viewer.html` in browser
2. Select project root directory
3. Verify all 7 action groups appear in summary bar
4. Click each group header to expand/collapse
5. Verify new nodes show hierarchical tree with summaries
6. Verify update nodes show diff (if any exist)
7. Verify relationships grouped by type with Chinese labels
8. Click a relationship target (e.g., `su_yan`) → modal opens
9. Click another entity in modal → recursive modal
10. Click outside modal → closes

- [ ] **Step 3: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat(viewer): complete graph viewer enhancement"
```

---

### Task 11: Update getRelClass to Include New Types

**Files:**
- Modify: `finalization_viewer.html` (getRelClass function)

- [ ] **Step 1: Add VALID_FORM to getRelClass**

```javascript
function getRelClass(type) {
  if (['HAS_SCENE', 'HAS_EVENT', 'HAS_TIMEPOINT'].includes(type)) return 'rel-structure';
  if (['AT_TIME', 'OCCURS_AT', 'VALID_FROM'].includes(type)) return 'rel-spatiotemporal';
  if (['INVOLVES', 'OF_CHARACTER'].includes(type)) return 'rel-character';
  if (['DIRECT_CAUSE', 'ENABLES', 'MOTIVATES', 'SOURCE_EVENT', 'FORMED_AT'].includes(type)) return 'rel-causal';
  if (['INTENSIFIES_LEDGER', 'CREATES_LEDGER', 'LINKS_LEDGER'].includes(type)) return 'rel-ledger';
  if (['MENTIONS'].includes(type)) return 'rel-truth';
  return 'rel-structure';
}
```

- [ ] **Step 2: Commit**

```bash
git add finalization_viewer.html
git commit -m "fix(viewer): add missing relationship types to getRelClass"
```
