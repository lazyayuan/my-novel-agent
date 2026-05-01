from __future__ import annotations

from typing import Any, Dict, List


def node(kind: str, node_id: str, **props: Any) -> Dict[str, Any]:
    payload = {"op": "upsert_node", "node": {"kind": kind, "id": node_id}}
    payload["node"].update(props)
    return payload


def rel(from_id: str, to_id: str, rel_type: str, **props: Any) -> Dict[str, Any]:
    return {
        "op": "upsert_relationship",
        "from_id": from_id,
        "to_id": to_id,
        "type": rel_type,
        "properties": props,
    }


def state(subject_id: str, subject_kind: str, state_id: str, state_type: str, **props: Any) -> Dict[str, Any]:
    payload = {
        "op": "replace_current_state",
        "subject_id": subject_id,
        "subject_kind": subject_kind,
        "state": {
            "id": state_id,
            "type": state_type,
            "subject_id": subject_id,
            "valid_from_chapter": "CH-001",
            "source_chapter": "CH-001",
            "confidence": 0.9,
        },
    }
    payload["state"].update(props)
    return payload


def belief(holder_id: str, belief_id: str, **props: Any) -> Dict[str, Any]:
    payload = {
        "op": "record_belief",
        "holder_id": holder_id,
        "belief": {
            "id": belief_id,
            "holder_id": holder_id,
            "kind": "Belief",
            "is_active": True,
            "source_chapter": "CH-001",
        },
    }
    payload["belief"].update(props.pop("belief_props", {}))
    payload.update(props)
    return payload


def info_gap(gap_id: str, **props: Any) -> Dict[str, Any]:
    payload = {
        "op": "record_info_gap",
        "info_gap": {
            "id": gap_id,
            "kind": "InfoGap",
            "status": "active",
            "created_chapter": "CH-001",
            "source_chapter": "CH-001",
        },
    }
    payload["info_gap"].update(props.pop("info_gap_props", {}))
    payload.update(props)
    return payload


def ledger_ref(ledger_id: str, ledger_type: str, title: str, event_id: str, relationship: str) -> Dict[str, Any]:
    return {
        "op": "link_ledger_ref",
        "event_id": event_id,
        "relationship": relationship,
        "ledger": {
            "id": ledger_id,
            "ledger_type": ledger_type,
            "title": title,
            "status": "active",
            "source_chapter": "CH-001",
            "confidence": 1.0,
        },
    }


CHAPTER_1_ACTIONS: List[Dict[str, Any]] = [
    node(
        "Novel",
        "NOVEL-MAIN",
        title="七年后的风",
        genre="都市情感",
        premise="七年后的重逢让三个人重新面对青春时期的怯懦、错过与未说出口的心意。",
        status="drafting",
    ),
    node(
        "Volume",
        "VOL-001",
        title="旧风重逢",
        order=1,
        summary="林暮晨在平淡生活中重新遇见苏晚晴，并被沈听雨的暗线牵动。",
        core_conflict="主角能否从回避走向面对。",
    ),
    node(
        "Timeline",
        "TL-MAIN",
        name="主时间线",
        type="main",
        summary="七年后重逢主线的故事内时间顺序。",
        is_primary=True,
    ),
    node(
        "Chapter",
        "CH-001",
        title="七年后的风",
        order=1,
        summary="林暮晨在午休时走进晚晴咖啡，与七年前分开的苏晚晴重逢；傍晚又看见一个疑似沈听雨的身影。",
        word_count=0,
        status="draft",
    ),
    node(
        "Scene",
        "SCN-001-01",
        chapter_id="CH-001",
        order=1,
        title="平淡而回避的日常",
        summary="林暮晨在出租屋醒来，上班，拒绝同事邀约，呈现长期回避的人际模式。",
        pov_character_id="char_lin_muchen",
        location_id="loc_qingshi_design",
        time_label="CH-001 早晨至中午",
    ),
    node(
        "Scene",
        "SCN-001-02",
        chapter_id="CH-001",
        order=2,
        title="晚晴咖啡重逢",
        summary="林暮晨走进新开的晚晴咖啡，发现店主是苏晚晴，两人以成年人式克制对话。",
        pov_character_id="char_lin_muchen",
        location_id="loc_wanqing_cafe",
        time_label="CH-001 午休",
    ),
    node(
        "Scene",
        "SCN-001-03",
        chapter_id="CH-001",
        order=3,
        title="公司里的暗涌",
        summary="林暮晨回到公司后无法集中，搜索苏晚晴的社交账号却没有点关注。",
        pov_character_id="char_lin_muchen",
        location_id="loc_qingshi_design",
        time_label="CH-001 下午",
    ),
    node(
        "Scene",
        "SCN-001-04",
        chapter_id="CH-001",
        order=4,
        title="第二个身影的预告",
        summary="林暮晨傍晚经过写字楼，看见一晃而过的熟悉身影，夜里又在毕业照里看到沈听雨。",
        pov_character_id="char_lin_muchen",
        location_id="loc_office_building",
        time_label="CH-001 傍晚至夜晚",
    ),
    node(
        "TimePoint",
        "TP-001-01",
        label="CH-001 早晨至中午",
        global_order=1010,
        local_order=1,
        calendar_text="第一章早晨至中午",
        chapter_id="CH-001",
        scene_id="SCN-001-01",
        certainty="estimated",
    ),
    node(
        "TimePoint",
        "TP-001-02",
        label="CH-001 午休",
        global_order=1020,
        local_order=2,
        calendar_text="第一章午休",
        chapter_id="CH-001",
        scene_id="SCN-001-02",
        certainty="estimated",
    ),
    node(
        "TimePoint",
        "TP-001-03",
        label="CH-001 下午",
        global_order=1030,
        local_order=3,
        calendar_text="第一章下午",
        chapter_id="CH-001",
        scene_id="SCN-001-03",
        certainty="estimated",
    ),
    node(
        "TimePoint",
        "TP-001-04",
        label="CH-001 傍晚至夜晚",
        global_order=1040,
        local_order=4,
        calendar_text="第一章傍晚至夜晚",
        chapter_id="CH-001",
        scene_id="SCN-001-04",
        certainty="estimated",
    ),
    node("Character", "char_lin_muchen", name="林暮晨", aliases=["小林"], role="protagonist", status="active", short_profile="23岁平面设计师，内敛回避，长期困在七年前的自责里。", current_location_id="loc_rental_room", current_goal="想弥补过去却害怕再次伤害苏晚晴", first_appear_chapter="CH-001", last_seen_chapter="CH-001"),
    node("Character", "char_su_wanqing", name="苏晚晴", aliases=["晚晴"], role="female_lead_a", status="active", short_profile="林暮晨初中时的前女友，如今经营晚晴咖啡，温柔但克制。", current_location_id="loc_wanqing_cafe", current_goal="维持体面，保护已经修补过的生活", first_appear_chapter="CH-001", last_seen_chapter="CH-001"),
    node("Character", "char_shen_tingyu", name="沈听雨", aliases=[], role="female_lead_b", status="foreshadowed", short_profile="林暮晨初中时的暗恋者，第一章只以疑似身影和毕业照暗示。", current_location_id="loc_office_building", current_goal="未揭示", first_appear_chapter="CH-001", last_seen_chapter="CH-001"),
    node("Location", "loc_city", name="未命名城市", type="city", summary="三人七年后重逢的现代城市。"),
    node("Location", "loc_rental_room", name="林暮晨出租屋", type="home", summary="一室一厅，像暂时落脚处而不是家。", parent_location_id="loc_city"),
    node("Location", "loc_qingshi_design", name="青石设计", type="company", summary="林暮晨工作快三年的小型设计工作室。", parent_location_id="loc_city"),
    node("Location", "loc_wanqing_cafe", name="晚晴咖啡", type="cafe", summary="苏晚晴经营的新咖啡店，靠近林暮晨公司。", parent_location_id="loc_city"),
    node("Location", "loc_office_building", name="傍晚写字楼", type="office_building", summary="林暮晨下班路上看见熟悉身影的写字楼。", parent_location_id="loc_city"),
    node("Concept", "concept_seven_year_wound", name="七年前的旧伤", type="emotional_debt", summary="林暮晨的怯懦与苏晚晴的受伤构成当前主线的情感债。"),
    node("Concept", "concept_missed_courage", name="未说出口的勇气", type="theme", summary="主角从回避到面对的成长主题。"),
    node("Concept", "concept_second_shadow", name="第二个身影", type="foreshadowing", summary="沈听雨正式出场前的悬念种子。"),
    node("Event", "EVT-001-01", type="inner_change", title="林暮晨维持回避式日常", summary="他拒绝同事邀约，继续把自己封在低社交、低波动的生活里。", chapter_id="CH-001", scene_id="SCN-001-01", order=1, importance=3, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-01", confidence=1.0),
    node("Event", "EVT-001-02", type="revelation", title="林暮晨在晚晴咖啡重逢苏晚晴", summary="他走进咖啡店后发现柜台后的人是七年前分开的苏晚晴。", chapter_id="CH-001", scene_id="SCN-001-02", order=2, importance=5, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-02", confidence=1.0),
    node("Event", "EVT-001-03", type="conversation", title="两人克制地说好久不见", summary="两人用礼貌对话压住七年的情绪，递咖啡时手指短暂停顿。", chapter_id="CH-001", scene_id="SCN-001-02", order=3, importance=5, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-02", confidence=1.0),
    node("Event", "EVT-001-04", type="decision", title="林暮晨搜索苏晚晴但没有关注", summary="他找到苏晚晴的社交账号，确认她生活看似平稳，却不敢留下主动靠近的痕迹。", chapter_id="CH-001", scene_id="SCN-001-03", order=4, importance=4, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-03", confidence=1.0),
    node("Event", "EVT-001-05", type="mislead", title="电梯里一晃而过的熟悉身影", summary="林暮晨下班路上看见疑似熟人的长发身影，但无法确认身份。", chapter_id="CH-001", scene_id="SCN-001-04", order=5, importance=5, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-04", confidence=1.0),
    node("Event", "EVT-001-06", type="revelation", title="毕业照唤起沈听雨暗线", summary="夜里，毕业照上苏晚晴旁边的沈听雨让林暮晨想起另一段未接住的话。", chapter_id="CH-001", scene_id="SCN-001-04", order=6, importance=4, is_confirmed=True, source_chapter="CH-001", source_scene="SCN-001-04", confidence=1.0),
    node("Truth", "TRUTH-001", summary="苏晚晴如今经营晚晴咖啡，并在重逢时主动维持成年人式体面。", truth_type="current_fact", established_chapter="CH-001", established_event="EVT-001-02", is_active=True, source_chapter="CH-001", source_scene="SCN-001-02", confidence=1.0),
    node("Truth", "TRUTH-002", summary="电梯里一晃而过的身影与沈听雨暗线相关，但林暮晨在第一章不能确认。", truth_type="foreshadowing", established_chapter="CH-001", established_event="EVT-001-05", is_active=True, source_chapter="CH-001", source_scene="SCN-001-04", confidence=0.8),
    node("Truth", "TRUTH-003", summary="林暮晨七年前的退缩伤害了苏晚晴，也把自己困在长期自责里。", truth_type="emotional_truth", established_chapter="CH-001", established_event="EVT-001-03", is_active=True, source_chapter="CH-001", source_scene="SCN-001-02", confidence=0.9),
    node("Secret", "SECRET-001", summary="苏晚晴这七年的具体经历与真实伤口仍未揭示。", importance=5, status="hidden", created_chapter="CH-001", source_chapter="CH-001", confidence=1.0),
    node("Secret", "SECRET-002", summary="林暮晨自卑的深层根源仍未揭示。", importance=5, status="hidden", created_chapter="CH-001", source_chapter="CH-001", confidence=1.0),
    rel("NOVEL-MAIN", "TL-MAIN", "HAS_TIMELINE"),
    rel("NOVEL-MAIN", "VOL-001", "HAS_VOLUME"),
    rel("VOL-001", "CH-001", "HAS_CHAPTER"),
    rel("TL-MAIN", "TP-001-01", "HAS_TIMEPOINT"),
    rel("TL-MAIN", "TP-001-02", "HAS_TIMEPOINT"),
    rel("TL-MAIN", "TP-001-03", "HAS_TIMEPOINT"),
    rel("TL-MAIN", "TP-001-04", "HAS_TIMEPOINT"),
    rel("CH-001", "SCN-001-01", "HAS_SCENE"),
    rel("CH-001", "SCN-001-02", "HAS_SCENE"),
    rel("CH-001", "SCN-001-03", "HAS_SCENE"),
    rel("CH-001", "SCN-001-04", "HAS_SCENE"),
    rel("SCN-001-01", "TP-001-01", "AT_TIME"),
    rel("SCN-001-02", "TP-001-02", "AT_TIME"),
    rel("SCN-001-03", "TP-001-03", "AT_TIME"),
    rel("SCN-001-04", "TP-001-04", "AT_TIME"),
    rel("SCN-001-01", "EVT-001-01", "HAS_EVENT"),
    rel("SCN-001-02", "EVT-001-02", "HAS_EVENT"),
    rel("SCN-001-02", "EVT-001-03", "HAS_EVENT"),
    rel("SCN-001-03", "EVT-001-04", "HAS_EVENT"),
    rel("SCN-001-04", "EVT-001-05", "HAS_EVENT"),
    rel("SCN-001-04", "EVT-001-06", "HAS_EVENT"),
    rel("EVT-001-01", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-01", "loc_qingshi_design", "OCCURS_AT"),
    rel("EVT-001-02", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-02", "char_su_wanqing", "INVOLVES"),
    rel("EVT-001-02", "loc_wanqing_cafe", "OCCURS_AT"),
    rel("EVT-001-03", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-03", "char_su_wanqing", "INVOLVES"),
    rel("EVT-001-03", "concept_seven_year_wound", "MENTIONS"),
    rel("EVT-001-04", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-04", "char_su_wanqing", "MENTIONS"),
    rel("EVT-001-05", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-05", "char_shen_tingyu", "MENTIONS"),
    rel("EVT-001-05", "loc_office_building", "OCCURS_AT"),
    rel("EVT-001-05", "concept_second_shadow", "MENTIONS"),
    rel("EVT-001-06", "char_lin_muchen", "INVOLVES"),
    rel("EVT-001-06", "char_su_wanqing", "MENTIONS"),
    rel("EVT-001-06", "char_shen_tingyu", "MENTIONS"),
    rel("EVT-001-02", "EVT-001-03", "DIRECT_CAUSE"),
    rel("EVT-001-03", "EVT-001-04", "MOTIVATES"),
    rel("EVT-001-05", "EVT-001-06", "ENABLES"),
    rel("EVT-001-01", "TP-001-01", "AT_TIME"),
    rel("EVT-001-02", "TP-001-02", "AT_TIME"),
    rel("EVT-001-03", "TP-001-02", "AT_TIME"),
    rel("EVT-001-04", "TP-001-03", "AT_TIME"),
    rel("EVT-001-05", "TP-001-04", "AT_TIME"),
    rel("EVT-001-06", "TP-001-04", "AT_TIME"),
    rel("TRUTH-001", "TP-001-02", "ESTABLISHED_AT"),
    rel("TRUTH-002", "TP-001-04", "ESTABLISHED_AT"),
    rel("TRUTH-003", "TP-001-02", "ESTABLISHED_AT"),
    state("char_lin_muchen", "Character", "STATE-001-01", "emotion_state", value="被重逢击穿防线，自责与靠近冲动同时抬头", summary="林暮晨表面维持平静，内里被苏晚晴重新牵动。", valid_from_event="EVT-001-03"),
    state("char_lin_muchen", "Character", "STATE-001-02", "goal_state", value="想弥补过去但暂时只敢观察和试探", summary="他搜索苏晚晴账号却不敢关注。", valid_from_event="EVT-001-04"),
    state("char_su_wanqing", "Character", "STATE-001-03", "emotion_state", value="表面礼貌克制，内心仍有波澜", summary="她说好久不见时迅速恢复体面，但递咖啡的停顿暴露暗涌。", valid_from_event="EVT-001-03"),
    state("char_shen_tingyu", "Character", "STATE-001-04", "reputation_state", value="作为疑似身影与毕业照记忆被预告", summary="沈听雨尚未正式进入当前情节，只以悬念存在。", valid_from_event="EVT-001-06"),
    rel("STATE-001-01", "TP-001-02", "VALID_FROM"),
    rel("STATE-001-02", "TP-001-03", "VALID_FROM"),
    rel("STATE-001-03", "TP-001-02", "VALID_FROM"),
    rel("STATE-001-04", "TP-001-04", "VALID_FROM"),
    belief(
        "char_lin_muchen",
        "BELIEF-001",
        belief_props={
            "summary": "林暮晨相信自己贸然靠近苏晚晴可能再次伤害她。",
            "belief_type": "fear",
            "confidence": 0.78,
            "source_event_id": "EVT-001-04",
            "is_true": None,
        },
        about_ids=["char_su_wanqing", "concept_seven_year_wound"],
        source_event_id="EVT-001-04",
    ),
    belief(
        "char_lin_muchen",
        "BELIEF-002",
        belief_props={
            "summary": "林暮晨只觉得电梯里的身影熟悉，但不能确认那就是沈听雨。",
            "belief_type": "uncertainty",
            "confidence": 0.35,
            "source_event_id": "EVT-001-05",
            "is_true": None,
        },
        about_ids=["char_shen_tingyu", "concept_second_shadow"],
        source_event_id="EVT-001-05",
        contradicts_truth_id="TRUTH-002",
    ),
    belief(
        "char_su_wanqing",
        "BELIEF-003",
        belief_props={
            "summary": "苏晚晴相信维持礼貌和距离是保护自己的方式。",
            "belief_type": "self_protection",
            "confidence": 0.72,
            "source_event_id": "EVT-001-03",
            "is_true": None,
        },
        about_ids=["char_lin_muchen", "concept_seven_year_wound"],
        source_event_id="EVT-001-03",
    ),
    rel("BELIEF-001", "TP-001-03", "FORMED_AT"),
    rel("BELIEF-002", "TP-001-04", "FORMED_AT"),
    rel("BELIEF-003", "TP-001-02", "FORMED_AT"),
    ledger_ref("DES-001", "desire", "弥补过去的错误", "EVT-001-02", "CREATES_LEDGER"),
    ledger_ref("DES-002", "desire", "重新靠近苏晚晴却害怕再次伤害她", "EVT-001-03", "CREATES_LEDGER"),
    ledger_ref("DES-003", "desire", "苏晚晴假装无所谓", "EVT-001-03", "CREATES_LEDGER"),
    ledger_ref("COST-001", "cost", "重逢动摇林暮晨的心理防线", "EVT-001-02", "CREATES_LEDGER"),
    ledger_ref("COST-002", "cost", "靠近可能揭开苏晚晴的旧伤造成二次伤害", "EVT-001-03", "CREATES_LEDGER"),
    ledger_ref("COST-003", "cost", "不行动则永远困在过去无法获得自由", "EVT-001-04", "CREATES_LEDGER"),
    ledger_ref("INFO-001", "info_gap", "苏晚晴这七年的经历与内心状态", "EVT-001-02", "CREATES_LEDGER"),
    ledger_ref("INFO-002", "info_gap", "电梯里一晃而过的身影是谁？", "EVT-001-05", "CREATES_LEDGER"),
    ledger_ref("INFO-003", "info_gap", "林暮晨自卑的深层根源", "EVT-001-01", "CREATES_LEDGER"),
    info_gap(
        "INFOGAP-001",
        info_gap_props={
            "title": "苏晚晴这七年的经历与内心状态",
            "summary": "林暮晨和读者都不知道苏晚晴七年间经历了什么，以及她是否真正愈合。",
            "related_ledger_id": "INFO-001",
        },
        hidden_from=["char_lin_muchen"],
        created_by="EVT-001-02",
        ledger_id="INFO-001",
    ),
    info_gap(
        "INFOGAP-002",
        info_gap_props={
            "title": "电梯里一晃而过的身影是谁？",
            "summary": "林暮晨只捕捉到熟悉感，读者被引导期待沈听雨正式登场。",
            "related_ledger_id": "INFO-002",
        },
        truth_ids=["TRUTH-002"],
        belief_ids=["BELIEF-002"],
        hidden_from=["char_lin_muchen"],
        created_by="EVT-001-05",
        ledger_id="INFO-002",
    ),
    info_gap(
        "INFOGAP-003",
        info_gap_props={
            "title": "林暮晨自卑的深层根源",
            "summary": "主角为何在亲密关系中退缩仍未揭示，需要后续通过回忆或当前情境挖掘。",
            "related_ledger_id": "INFO-003",
        },
        hidden_from=["char_lin_muchen", "char_su_wanqing"],
        created_by="EVT-001-01",
        ledger_id="INFO-003",
    ),
]


CHAPTER_1_GRAPH_SEED = {
    "name": "CH-001 seeded cognitive graph",
    "project_id": "my-novel-agent",
    "chapter_id": "CH-001",
    "description": "人工固化第一章图谱种子：文本结构、事件、实体、状态、认知锁、三账本映射。",
    "actions": CHAPTER_1_ACTIONS,
}
