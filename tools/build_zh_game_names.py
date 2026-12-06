#!/usr/bin/env python3
"""Regenerate ``configs/localization/zh-CN.game.json`` from the official
Mental Omega 3.3.6 Simplified Chinese language pack.

Source of the game data
-----------------------
Official language pack RAR::

    http://mentalomega.com/game/lang/MentalOmega336ChineseSimplified.rar

After extracting the RAR over a Mental Omega 3.3.6 installation the translated
game strings live in ``expandmo98.mix`` next to the game EXE.  That MIX stores
several CSF string tables back to back.

CSF format used by this pack
----------------------------
A table starts with::

    b' FSC'  u32 version(3)  u32 numlabels  u32 numstrings  u32 0  u32 0

followed by ``numlabels`` value-first records::

    b' LBL'  u32 1  u32 label_len  ASCII label
    b' RTS'  u32 char_len  char_len * 2 bytes  (each byte XOR 0xFF, UTF-16LE)

``WRTS`` may replace ``RTS``; it is followed by the same UTF-16LE value and then
``u32 sound_len`` plus an ASCII sound file name.  The header is 24 bytes per
table.  The MIX can contain duplicated/corrupt table copies (a stray ``b' FSC'``
signature); every candidate that fails strict validation is skipped and listed
in the coverage report.

Translation sources
-------------------
* Unit, building and support-power display names come from CSF ``name:<id>``
  labels.  The launcher keeps its own English display text, so the launcher
  unit ID is resolved to the real game type via the generated ``Randomizer*.ini``
  files (``[MORP<ID>]`` / ``[<ID>]`` sections, ``UIName=NAME:<label>``), and the
  label is then looked up in the pack.  NOSTR/custom UI names have no official
  translation and are reported as leftovers instead of being invented.
* Campaign / operation titles come from ``map:tit<mapcode>`` labels; briefings
  from ``brief:<code>``; load lines from ``loadmsg:<code>``.
* The launcher mission code is matched to a title label by suffix
  (``ABADAPPLE`` -> ``titbadapple``); one fuzzy ``difflib`` fallback covers
  ``AHEAVENHELL`` -> ``titheavenandhell``.
* Mission codes used by the 30 APRA2/fan missions (``A01``..``S12``,
  ``ACO1``..``SCO3``) have no official translation in the pack and are left out.

The tool is deterministic: all dictionaries are written with a stable key
order, and no timestamps or absolute paths are stored in the output.

Usage::

    python tools/build_zh_game_names.py --mix path/to/expandmo98.mix
    python tools/build_zh_game_names.py --mix path/to/expandmo98.mix --check

``--check`` only prints the coverage report and does not touch the catalog.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path

SCHEMA_VERSION = 1
OUTPUT_RELATIVE = Path('configs') / 'localization' / 'zh-CN.game.json'
SOURCE_URL = (
    'http://mentalomega.com/game/lang/'
    'MentalOmega336ChineseSimplified.rar'
)
GAME_VERSION = 'Mental Omega 3.3.6'
DEFAULT_MIX_NAME = 'expandmo98.mix'

CSF_MAGIC = b' FSC'
CSF_LABEL_MARKER = b' LBL'
CSF_VALUE_MARKERS = (b' RTS', b'WRTS')
CSF_HEADER_SIZE = 24
MAX_TABLE_LABELS = 200_000

# Mission codes of fan conversions shipped in some launcher configs (APRA2 and
# similar).  They have no official campaign strings in the language pack.
FAN_MISSION_RE = re.compile(r'^[AS](?:CO)?\d{1,2}$')

FACTION_NAMES_ZH = {
    'Allies': '同盟国联军',
    'Soviets': '苏维埃联盟',
    'Epsilon': '厄普西隆军',
    'Foehn': '焚风反抗军',
    'Neutral': '中立',
    'Other': '其他',
    'All Campaigns': '所有战役',
}

MISSION_TITLE_PREFIXES = {
    '盟军': 'Allied',
    '苏联': 'Soviet',
    '厄普西隆': 'Epsilon',
    '焚风': 'Foehn',
}

MISSION_TITLE_CAMPAIGN_RE = re.compile(
    r'^(盟军|苏联|厄普西隆|焚风)(\d{1,2})[：:](.+)$'
)
MISSION_TITLE_OPERATION_RE = re.compile(
    r'^(盟军|苏联|厄普西隆|焚风)特殊行动[：:](.+)$'
)
MISSION_TITLE_ENDING_RE = re.compile(r'^(盟军|苏联|厄普西隆|焚风)结局$')

TITLE_FUZZY_CUTOFF = 0.75

# Support-power / superweapon names are not reachable from the generated INI
# files, so their official CSF ``name:`` labels are pinned explicitly.  Every
# value below is taken verbatim from the language pack.
SUPERWEAPON_NAME_LABELS = {
    'LightningStormSpecial': 'storm',           # 闪电风暴
    'NukeSpecial': 'nuke',                      # 战术核弹攻击
    'PsychicDominatorSpecial': 'yappetz',       # 心灵支配仪
    'GreatTempestSpecial': 'greattempest',      # 顶点暴风
    'ChronoSphereSpecial': 'chrono',            # 超时空传送
    'IronCurtainSpecial': 'nairon',             # 铁幕装置
    'RageInductorSpecial': 'rage',              # 狂暴
}

# Aid/support powers whose in-game ``name:`` label could be matched to the
# superweapon ID without ambiguity.  Each mapping was reviewed against the label
# text; powers that only had a tooltip line, a parenthetical stack limit or a
# different object's name were intentionally left out and are reported as
# leftovers instead of being guessed.
AID_POWER_NAME_LABELS = {
    'AmericanParaDropSpecial': 'apara',         # 空降部队
    'BloodhoundsSpecial': 'bloodhounds',        # 空降猎犬小队
    'PaladinAidSpecial': 'paladinaid',          # 圣骑士增援
    'ForceShieldSpecial': 'forceshield',        # 力场护盾
    'TargetPainterSpecial': 'targetpainter',    # 目标锁定
    'SonarPulseSpecial': 'sonarpulse',          # 声呐脉冲
    'SpySatSpecial': 'spysat',                  # 侦察卫星
    'ChronoboostSpecial': 'chronoboost',        # 超时空加速
    'CryoshotSpecial': 'cryoshot',              # 冰锥
    'CryospearSpecial': 'cryospear',            # 冰枪
    'GlacialScreenSpecial': 'glacialscreen',    # 寒冰屏障
    'ChronoliftSpecial': 'chronolift',          # 超时空起重机
    'BackwarpSpecial': 'backwarp',              # 回溯
    'TankDropSpecial': 'tankdrop',              # 空降坦克
    'MotorAmbushSpecial': 'motorambush',        # 火炮机车突袭
    'TerrorDropSpecial': 'terrordrop',          # 恐怖机器人降临
    'EliteReservesSpecial': 'elitereserves',    # 精英预备队
    'SmokebombsSpecial': 'smokebombs',          # 烟雾弹空袭
    'EMPulsSpecial': 'empuls',                  # 电磁脉冲
    'OverchargeSpecial': 'overcharge',          # 磁能过载
    'WallbusterSpecial': 'wallbuster',          # 壁垒杀手导弹
    'IrradiateBetaSpecial': 'irradiatebeta',    # 放射性装甲贝塔
    'RadAttackSpecial': 'radattack',            # 辐射空袭
    'PackAttackSpecial': 'packattack',          # 辐射四联空袭
    'NuclearPathSpecial': 'nuclearpath',        # 核能奔涌
    'VisionSpecial': 'vision',                  # 心灵视界
    'TickTrapSpecial': 'ticktrap',              # 毒爆虱陷阱
    'HijackersSpecial': 'hijackers',            # 空降劫持者
    'KineticBarrierSpecial': 'kineticbarrier',  # 动能屏障
    'MutationSpecial': 'mutation',              # 基因震爆
    'ToxicStrikeSpecial': 'toxicstrike',        # 剧毒空袭
    'RegenDrugsSpecial': 'regendrugs',          # 恢复剂
    'WonderDrugsSpecial': 'wonderdrugs',        # 治疗剂
    'PsychicFlashSpecial': 'psychicflash',      # 心灵之火
    'MegaarenaSpecial': 'megaarena',            # 巨齿鲨竞技场
    'KnightfallSpecial': 'knightfall',          # 天降神兵
    'HarbingerSpecial': 'harbinger',            # 先锋炮艇机
    'SweeperDropSpecial': 'sweeperdrop',        # 空降扫荡者无人机
    'DecoyTeamSpecial': 'decoyteam',            # 诱饵小队
    'DecoySquadronSpecial': 'decoysquadron',    # 诱饵中队
    'MADMineSpecial': 'madmine',                # M.A.D.地雷
    'BoidBlitzSpecial': 'boidblitz',            # 造物惩击
    'ReconSortieSpecial': 'reconsortie',        # 侦察扫描
    'DevourerSpecial': 'devourer',              # 吞并
    'ChaosTouchSpecial': 'chaostouch',          # 迷幻之触
    'BlackoutMissileSpecial': 'blackoutmissile',  # 断路导弹
    'NanochargeSpecial': 'nanocharge',          # 纳米回复场
    'TechMissileSpecial': 'techmissile',        # 导弹攻击
    'TimeFreezeSpecial': 'timefreeze',          # 时间静止
    'BlackWidowSpecial': 'widow',               # 黑寡妇干扰机
    'BlackWidowAlphaSpecial': 'widowa',         # 黑寡妇干扰机阿尔法
    'RavenSpecial': 'ravens',                   # 侦察乌鸦
    'LibraCloneSpecial': 'libraclones',         # 天秤复制人
    'IllusionSpecial': 'shadowring',            # 暗影环绕
    'NanofiberSyncSpecial': 'nanofiber',        # 纳米纤维同步
    'MaintenanceSpecial': 'maint',              # 建筑维护
    'RisenMonolithSpecial': 'risen',            # 速成方尖碑
    'SignalJammerSpecial': 'sigjam',            # 信号干扰
    'SpinbladeSpecial': 'spin',                 # 加速旋塔
    'MagnetShiftSpecial': 'magnet',             # 磁力射线
    'DrakuvSpecial': 'rava',                    # 德拉库夫机动监狱
}

MISSION_TITLE_CONVENTIONS = (
    'Mission title key conventions: campaign titles are keyed by the '
    'normalised English title prefix ("Allied 05"); operation titles are keyed '
    '"Op: <English operation name>" using the official English mission title '
    'from the launcher mission catalogue (e.g. "Op: Digital Demon"); the four '
    'campaign endings are keyed "<Faction> Ending". Values are the Chinese '
    'title text without the faction/number prefix (endings keep their full '
    'text). "mission_titles_by_code" mirrors the same titles keyed by the '
    'uppercase launcher mission code and keeps the full Chinese display title '
    'verbatim (e.g. "盟军05：坏苹果"), which is what the runtime displays. '
    'The 30 APRA2/fan mission codes (A01-A12, S01-S12, ACO1-ACO3, SCO1-SCO3) '
    'have no official translation in the language pack and are omitted.'
)

CATALOG_DESCRIPTION = (
    'Simplified Chinese names for Mental Omega 3.3.6 game data (units, '
    'buildings, superweapons, support powers, campaign missions), generated '
    'from the official 心灵终结3.3.6 简体中文语言包 by '
    'tools/build_zh_game_names.py. Unit/building strings are keyed by the '
    'launcher English display text and resolve through the official CSF '
    '"name:" labels; superweapon and support-power reward names reuse the '
    'in-game support-power display name (the launcher\'s literal "Power" '
    'suffix is dropped because the Chinese game name has no such suffix). '
    'Mission briefing paragraphs are joined with blank lines and keep the '
    'official objective lines. '
    + MISSION_TITLE_CONVENTIONS
)


class CsfParseError(ValueError):
    """A CSF table candidate could not be validated."""


def _u32(data: bytes, position: int) -> int:
    if position + 4 > len(data):
        raise CsfParseError('truncated u32 at offset %d' % position)
    return struct.unpack_from('<I', data, position)[0]


def parse_csf_table(data: bytes, offset: int) -> dict:
    """Parse one value-first CSF table at ``offset`` and return label -> text."""
    if data[offset:offset + 4] != CSF_MAGIC:
        raise CsfParseError('missing FSC magic')
    version = _u32(data, offset + 4)
    numlabels = _u32(data, offset + 8)
    numstrings = _u32(data, offset + 12)
    reserved = _u32(data, offset + 16)
    language = _u32(data, offset + 20)
    if version != 3:
        raise CsfParseError('unsupported version %d' % version)
    if not 0 < numlabels <= MAX_TABLE_LABELS:
        raise CsfParseError('implausible label count %d' % numlabels)
    if numstrings != numlabels:
        raise CsfParseError(
            'label/string count mismatch %d/%d' % (numlabels, numstrings)
        )
    if reserved != 0 or language != 0:
        raise CsfParseError(
            'non-empty reserved header fields %d/%d' % (reserved, language)
        )

    labels: dict[str, str] = {}
    position = offset + CSF_HEADER_SIZE
    for index in range(numlabels):
        if data[position:position + 4] != CSF_LABEL_MARKER:
            raise CsfParseError(
                'missing LBL marker for label %d at offset %d'
                % (index, position)
            )
        position += 4
        flag = _u32(data, position)
        position += 4
        if flag != 1:
            raise CsfParseError(
                'unexpected label flag %d for label %d' % (flag, index)
            )
        label_length = _u32(data, position)
        position += 4
        if not 0 < label_length < 4096:
            raise CsfParseError(
                'implausible label length %d for label %d'
                % (label_length, index)
            )
        raw_label = data[position:position + label_length]
        position += label_length
        try:
            label = raw_label.decode('ascii')
        except UnicodeDecodeError as exc:
            raise CsfParseError(
                'non-ASCII label %d: %s' % (index, exc)
            ) from exc
        if any(ord(character) < 0x20 or ord(character) > 0x7E
               for character in label):
            raise CsfParseError('non-printable label %d' % index)

        marker = data[position:position + 4]
        position += 4
        if marker not in CSF_VALUE_MARKERS:
            raise CsfParseError(
                'unexpected value marker %r for label %r'
                % (marker, label)
            )
        char_length = _u32(data, position)
        position += 4
        if not 0 <= char_length <= 100_000:
            raise CsfParseError(
                'implausible string length %d for label %r'
                % (char_length, label)
            )
        raw_value = data[position:position + char_length * 2]
        if len(raw_value) != char_length * 2:
            raise CsfParseError('truncated string for label %r' % label)
        position += char_length * 2
        value = bytes(byte ^ 0xFF for byte in raw_value).decode(
            'utf-16le', 'strict'
        )
        if '\ufffd' in value:
            raise CsfParseError(
                'undecodable UTF-16 string for label %r' % label
            )
        if marker == b'WRTS':
            sound_length = _u32(data, position)
            position += 4
            if not 0 <= sound_length < 4096:
                raise CsfParseError(
                    'implausible sound length %d for label %r'
                    % (sound_length, label)
                )
            position += sound_length
        if label in labels and labels[label] != value:
            raise CsfParseError('conflicting duplicate label %r' % label)
        labels[label] = value
    return labels


class LabelIndex:
    """Label lookup with the CSF case conventions of this language pack.

    The pack stores unit names in two families: the mod's own lowercase
    ``name:<id>`` entries and older mixed-case ``Name:<ID>`` entries.  When the
    same case-folded label exists with different values, the lowercase
    ``name:`` entry wins (it belongs to the mod's translation table) and the
    ambiguity is reported.
    """

    def __init__(self, entries):
        self.exact: dict[str, str] = {}
        self.folded: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self.ambiguous: list[tuple[str, tuple[tuple[str, str], ...]]] = []
        for label, value in entries:
            previous = self.exact.get(label)
            if previous is not None and previous != value:
                raise CsfParseError(
                    'conflicting duplicate label %r across tables' % label
                )
            self.exact[label] = value
            self.folded[label.casefold()].append((label, value))
        for folded in sorted(self.folded):
            variants = self.folded[folded]
            if len({value for _label, value in variants}) > 1:
                self.ambiguous.append((folded, tuple(sorted(variants))))

    @staticmethod
    def _preference(item):
        label = item[0]
        return (0 if label.startswith('name:') else 1, label)

    def lookup_name_label(self, label_id: str):
        """Return ``(chinese_text, label_key)`` for a ``name:<id>`` reference."""
        label_id = str(label_id).strip()
        if not label_id:
            return None
        # CSF label lookup is case-insensitive for the game, so collect the
        # whole ``name:<id>`` case-folded family and then prefer the mod's own
        # lowercase ``name:`` entry over legacy ``Name:``/``NAME:`` entries.
        candidates = list(
            self.folded.get(('name:' + label_id).casefold(), ())
        )
        if not candidates:
            return None
        candidates.sort(key=self._preference)
        return candidates[0][1], candidates[0][0]

    def lookup_exact(self, label: str):
        value = self.exact.get(label)
        if value is not None:
            return value
        variants = self.folded.get(label.casefold())
        if not variants:
            return None
        variants = sorted(variants, key=self._preference)
        return variants[0][1]


def load_mix_labels(mix_path: Path):
    """Parse every embedded CSF table from a MIX and merge the labels."""
    data = mix_path.read_bytes()
    offsets = [
        match.start() for match in re.finditer(re.escape(CSF_MAGIC), data)
    ]
    tables: list[dict[str, str]] = []
    skipped: list[tuple[int, str]] = []
    for offset in offsets:
        try:
            tables.append(parse_csf_table(data, offset))
        except CsfParseError as exc:
            skipped.append((offset, str(exc)))
    merged: dict[str, str] = {}
    for table in tables:
        for label, value in table.items():
            previous = merged.get(label)
            if previous is not None and previous != value:
                raise CsfParseError(
                    'conflicting value for label %r across tables' % label
                )
            merged[label] = value
    return LabelIndex(sorted(merged.items())), {
        'size': len(data),
        'candidates': len(offsets),
        'tables': [(len(table),) for table in tables],
        'labels': len(merged),
        'skipped': skipped,
    }


def load_json(path: Path):
    with path.open('r', encoding='utf-8-sig') as handle:
        return json.load(handle)


def load_sections(path: Path):
    document = load_json(path)
    sections = document.get('sections')
    if not isinstance(sections, dict):
        return {}
    return sections


def parse_randomizer_inis(configs_dir: Path) -> dict:
    """Return ``section -> {uiname, name}`` from the generated Randomizer INIs."""
    sections: dict[str, dict[str, str]] = {}
    for path in sorted(configs_dir.glob('Randomizer*.ini')):
        current = None
        with path.open('r', encoding='utf-8', errors='replace') as handle:
            for raw_line in handle:
                line = raw_line.split(';', 1)[0].strip()
                if not line:
                    continue
                if line.startswith('[') and line.endswith(']'):
                    current = line[1:-1].strip()
                    sections.setdefault(current, {})
                    continue
                if current is None or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip().lower()
                if key in ('uiname', 'name'):
                    sections[current].setdefault(key, value.strip())
    return sections


class UnitNameResolver:
    """Resolve launcher unit IDs to official Chinese game names."""

    def __init__(self, sections: dict, label_index: LabelIndex):
        self.sections = sections
        self.label_index = label_index
        self.by_upper = {
            section.upper(): section for section in sections
        }

    def section_for(self, unit_id: str):
        unit_id = str(unit_id).strip()
        if not unit_id:
            return None
        for candidate in ('MORP' + unit_id, unit_id):
            section = self.by_upper.get(candidate.upper())
            if section is not None:
                return section
        return None

    def english_name(self, unit_id: str):
        section = self.section_for(unit_id)
        if section is None:
            return None
        fields = self.sections[section]
        return fields.get('name') or None

    def chinese_name(self, unit_id: str):
        """Return ``(chinese, label_key)`` or ``(None, reason)``."""
        section = self.section_for(unit_id)
        if section is None:
            return None, 'no_generated_ini_section'
        fields = self.sections[section]
        uiname = fields.get('uiname', '')
        prefix, _separator, label_id = uiname.partition(':')
        if prefix.lower() != 'name':
            return None, 'custom_ui_name'
        result = self.label_index.lookup_name_label(label_id)
        if result is None:
            return None, 'label_missing_in_pack'
        return result[0], result[1]


def _add_string(strings, conflicts, english, chinese, source):
    if not isinstance(english, str) or not english:
        return False
    english = english.strip()
    chinese = chinese.strip()
    if not english or not chinese:
        return False
    if english in strings:
        if strings[english] != chinese:
            conflicts.append((english, strings[english], chinese, source))
        return False
    strings[english] = chinese
    return True


def build_strings(repo: Path, resolver: UnitNameResolver, label_index: LabelIndex,
                  report: dict):
    unit_data = load_sections(repo / 'configs' / 'rewards' / 'unit_data.json')
    catalogue = load_sections(repo / 'configs' / 'rewards' / 'catalogue.json')
    shop = load_sections(repo / 'configs' / 'shop_mode.json')
    special_buildings = load_sections(
        repo / 'configs' / 'rewards' / 'special_buildings.json'
    )

    strings: dict[str, str] = {}
    conflicts: list[tuple] = []
    unmapped_units: list[tuple[str, str, str]] = []

    # English display name by launcher ID, highest-priority source wins.  It is
    # used for IDs that are referenced without their own display text.
    display_names: dict[str, str] = {}
    display_priority: dict[str, int] = {}

    def remember_display(unit_id, english, priority):
        unit_id = str(unit_id)
        if not english:
            return
        if display_priority.get(unit_id, -1) >= priority:
            return
        display_priority[unit_id] = priority
        display_names[unit_id] = english

    # --- faction unit rosters (authoritative launcher display names) -------
    rosters = unit_data.get('faction_unit_rosters', {})
    roster_total = 0
    roster_mapped = 0
    for faction in sorted(rosters):
        categories = rosters[faction]
        if not isinstance(categories, dict):
            continue
        for category in sorted(categories):
            units = categories[category]
            if not isinstance(units, dict):
                continue
            for unit_id in sorted(units):
                english = units[unit_id]
                roster_total += 1
                remember_display(unit_id, english, 100)
                chinese, info = resolver.chinese_name(unit_id)
                if chinese is None:
                    unmapped_units.append((unit_id, english, info))
                    continue
                if _add_string(strings, conflicts, english, chinese,
                               'unit_roster'):
                    roster_mapped += 1
    report['units'] = (roster_mapped, roster_total)

    # --- defensive buildings ------------------------------------------------
    defense = unit_data.get('faction_defense_rosters', {})
    defense_total = 0
    defense_mapped = 0
    unmapped_buildings: list[tuple[str, str, str]] = []
    for faction in sorted(defense):
        units = defense[faction]
        if not isinstance(units, dict):
            continue
        for unit_id in sorted(units):
            english = units[unit_id]
            defense_total += 1
            remember_display(unit_id, english, 100)
            chinese, info = resolver.chinese_name(unit_id)
            if chinese is None:
                unmapped_buildings.append((unit_id, english, info))
                continue
            if _add_string(strings, conflicts, english, chinese, 'defense'):
                defense_mapped += 1
    report['defense_buildings'] = (defense_mapped, defense_total)

    # --- special buildings --------------------------------------------------
    building_rows = special_buildings.get('buildings')
    special_building_total = 0
    special_building_mapped = 0
    if isinstance(building_rows, list):
        for row in building_rows:
            if not isinstance(row, dict):
                continue
            unit_id = row.get('id')
            english = row.get('name')
            if not unit_id or not english:
                continue
            special_building_total += 1
            remember_display(unit_id, english, 100)
            chinese, info = resolver.chinese_name(unit_id)
            if chinese is None:
                unmapped_buildings.append((unit_id, english, info))
                continue
            if _add_string(strings, conflicts, english, chinese,
                           'special_building'):
                special_building_mapped += 1
    report['special_buildings'] = (
        special_building_mapped, special_building_total
    )

    # --- alternative unit labels from unit_data ----------------------------
    unit_labels = unit_data.get('unit_labels', {})
    label_total = 0
    label_mapped = 0
    if isinstance(unit_labels, dict):
        for unit_id in sorted(unit_labels):
            english = unit_labels[unit_id]
            label_total += 1
            remember_display(unit_id, english, 95)
            chinese, _info = resolver.chinese_name(unit_id)
            if chinese is None:
                continue
            _add_string(strings, conflicts, english, chinese, 'unit_labels')
            label_mapped += 1
    report['unit_labels'] = (label_mapped, label_total)

    # --- heroes with limited build limits ----------------------------------
    heroes = unit_data.get('limited_hero_build_limits', {})
    hero_total = 0
    hero_mapped = 0
    unmapped_heroes: list[tuple[str, str, str]] = []
    if isinstance(heroes, dict):
        for unit_id in sorted(heroes):
            english = display_names.get(str(unit_id)) or resolver.english_name(
                unit_id
            )
            hero_total += 1
            chinese, info = resolver.chinese_name(unit_id)
            if chinese is None:
                unmapped_heroes.append(
                    (unit_id, english or '', info)
                )
                continue
            if english:
                _add_string(strings, conflicts, english, chinese, 'hero')
                hero_mapped += 1
    report['heroes'] = (hero_mapped, hero_total)

    # --- special reward units ----------------------------------------------
    special_ids = unit_data.get('special_reward_unit_ids', [])
    special_total = 0
    special_mapped = 0
    unmapped_special: list[tuple[str, str, str]] = []
    if isinstance(special_ids, list):
        for unit_id in sorted(str(value) for value in special_ids):
            english = display_names.get(unit_id) or resolver.english_name(
                unit_id
            )
            special_total += 1
            chinese, info = resolver.chinese_name(unit_id)
            if chinese is None:
                unmapped_special.append((unit_id, english or '', info))
                continue
            if english:
                _add_string(strings, conflicts, english, chinese,
                            'special_unit')
                special_mapped += 1
    report['special_units'] = (special_mapped, special_total)

    # --- remaining unit IDs referenced by launcher configs -----------------
    extra_ids: set[str] = set()
    for key in ('unit_base_stats', 'defense_base_stats', 'unit_sidebar_images',
                'buff_targets', 'unit_role_equivalence_groups'):
        value = unit_data.get(key)
        if isinstance(value, dict):
            extra_ids.update(str(item) for item in value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, list):
                    extra_ids.update(str(entry) for entry in item)
    for key in ('unit_target_prices',):
        value = shop.get(key)
        if isinstance(value, dict):
            extra_ids.update(str(item) for item in value)
    for key in ('unit_unlock_rewards', 'extra_unit_unlock_rewards'):
        rows = catalogue.get(key)
        if isinstance(rows, list):
            for row in rows:
                rules = row.get('rules') if isinstance(row, dict) else None
                if isinstance(rules, dict):
                    extra_ids.update(str(item) for item in rules)
    extra_mapped = 0
    extra_total = 0
    for unit_id in sorted(extra_ids):
        if unit_id in display_names:
            continue
        english = resolver.english_name(unit_id)
        if not english:
            continue
        extra_total += 1
        chinese, _info = resolver.chinese_name(unit_id)
        if chinese is None:
            continue
        _add_string(strings, conflicts, english, chinese, 'extra_unit')
        extra_mapped += 1
    report['extra_units'] = (extra_mapped, extra_total)

    # --- superweapons -------------------------------------------------------
    superweapon_rows: list[dict] = []
    for key in ('superweapon_unlock_rewards',
                'secondary_superweapon_unlock_rewards'):
        rows = catalogue.get(key)
        if isinstance(rows, list):
            superweapon_rows.extend(
                row for row in rows if isinstance(row, dict)
            )
    superweapon_total = 0
    superweapon_mapped = 0
    unmapped_superweapons: list[tuple[str, str]] = []
    for row in superweapon_rows:
        english = row.get('name')
        superweapon = row.get('superweapon')
        if not english or not superweapon:
            continue
        superweapon_total += 1
        label_id = SUPERWEAPON_NAME_LABELS.get(superweapon)
        chinese = (
            label_index.lookup_name_label(label_id)[0]
            if label_id else None
        )
        if not chinese:
            unmapped_superweapons.append((superweapon, english))
            continue
        if _add_string(strings, conflicts, english, chinese, 'superweapon'):
            superweapon_mapped += 1
    report['superweapons'] = (superweapon_mapped, superweapon_total)

    # --- aid / support powers ----------------------------------------------
    aid_rows = catalogue.get('aid_power_rewards')
    power_total = 0
    power_mapped = 0
    unmapped_powers: list[tuple[str, str]] = []
    if isinstance(aid_rows, list):
        for row in aid_rows:
            if not isinstance(row, dict):
                continue
            english = row.get('name')
            superweapon = row.get('superweapon')
            if not english or not superweapon:
                continue
            power_total += 1
            label_id = AID_POWER_NAME_LABELS.get(superweapon)
            chinese = (
                label_index.lookup_name_label(label_id)[0]
                if label_id else None
            )
            if not chinese:
                unmapped_powers.append((superweapon, english))
                continue
            if _add_string(strings, conflicts, english, chinese, 'power'):
                power_mapped += 1
    report['powers'] = (power_mapped, power_total)

    report['strings'] = len(strings)
    report['conflicts'] = conflicts
    report['unmapped'] = {
        'units': unmapped_units,
        'buildings': unmapped_buildings,
        'heroes': unmapped_heroes,
        'special_units': unmapped_special,
        'superweapons': unmapped_superweapons,
        'powers': unmapped_powers,
    }
    return strings


def build_missions(repo: Path, label_index: LabelIndex, report: dict):
    missions = load_sections(repo / 'configs' / 'missions.json')
    classifications = missions.get('build_classifications', {})
    if not isinstance(classifications, dict):
        classifications = {}
    all_codes = sorted(str(code) for code in classifications)
    fan_codes = [code for code in all_codes if FAN_MISSION_RE.match(code)]
    codes = [code for code in all_codes if not FAN_MISSION_RE.match(code)]

    # English mission titles (used online for operation names) come from the
    # launcher's shipped mission catalogue.  Missing entries only omit an
    # operation alias; the by-code titles never depend on them.
    english_titles: dict[str, str] = {}
    for candidate in (
        repo / 'Archipelago' / 'APWorld' / 'mental_omega' / 'catalogue.json',
        repo / 'Archipelago' / 'generation_missions.json',
    ):
        if not candidate.is_file():
            continue
        document = load_json(candidate)
        rows = document.get('missions') if isinstance(document, dict) else None
        if not isinstance(rows, list):
            rows = document if isinstance(document, list) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            code = row.get('code')
            title = row.get('title')
            if code and title and code not in english_titles:
                english_titles[str(code)] = str(title)

    title_labels = {
        label[len('map:tit'):].lower(): value
        for label, value in label_index.exact.items()
        if label.lower().startswith('map:tit')
    }
    ending_suffixes = {'allend', 'sovend', 'epsend', 'foeend'}
    mission_suffixes = [
        suffix for suffix in title_labels if suffix not in ending_suffixes
    ]

    code_to_suffix: dict[str, str] = {}
    simple_matches = 0
    fuzzy_matches: list[tuple[str, str]] = []
    unmatched_titles: list[str] = []
    for code in codes:
        matched = None
        for suffix in (code.lower(), code[1:].lower()):
            if suffix in title_labels:
                matched = suffix
                simple_matches += 1
                break
        if matched is None:
            pool = [suffix for suffix in mission_suffixes
                    if suffix not in code_to_suffix.values()]
            close = difflib.get_close_matches(
                code[1:].lower(), pool, n=2, cutoff=TITLE_FUZZY_CUTOFF
            )
            if len(close) == 1:
                matched = close[0]
                fuzzy_matches.append((code, matched))
            elif len(close) > 1:
                report.setdefault('ambiguous_titles', []).append(
                    (code, close)
                )
        if matched is None:
            unmatched_titles.append(code)
        else:
            code_to_suffix[code] = matched

    titles_by_code: dict[str, str] = {}
    for code in codes:
        suffix = code_to_suffix.get(code)
        if suffix is None:
            continue
        value = title_labels[suffix].strip()
        if value:
            titles_by_code[code] = value

    # Prefix-keyed titles (campaign "Allied 05", operations "Op: ...").
    titles_by_prefix: dict[str, str] = {}
    suffix_to_code = {
        suffix: code for code, suffix in code_to_suffix.items()
    }
    prefix_collisions: list[tuple[str, str]] = []
    unmapped_title_labels: list[str] = []
    for suffix in sorted(title_labels):
        value = title_labels[suffix].strip()
        if not value:
            continue
        ending = MISSION_TITLE_ENDING_RE.match(value)
        if ending:
            faction = MISSION_TITLE_PREFIXES[ending.group(1)]
            key = faction + ' Ending'
            if key in titles_by_prefix and titles_by_prefix[key] != value:
                prefix_collisions.append((key, suffix))
            else:
                titles_by_prefix[key] = value
            continue
        operation = MISSION_TITLE_OPERATION_RE.match(value)
        if operation:
            faction = MISSION_TITLE_PREFIXES[operation.group(1)]
            chinese_title = operation.group(2).strip()
            code = suffix_to_code.get(suffix)
            english = english_titles.get(code, '') if code else ''
            op_name = ''
            if ':' in english:
                op_name = english.split(':', 1)[1].strip()
            if op_name:
                key = 'Op: ' + op_name.title()
                if (key in titles_by_prefix
                        and titles_by_prefix[key] != chinese_title):
                    prefix_collisions.append((key, suffix))
                else:
                    titles_by_prefix[key] = chinese_title
            else:
                unmapped_title_labels.append(
                    '%s (%s, no English operation title)'
                    % (value, faction)
                )
            continue
        campaign = MISSION_TITLE_CAMPAIGN_RE.match(value)
        if campaign:
            faction = MISSION_TITLE_PREFIXES[campaign.group(1)]
            number = int(campaign.group(2))
            key = '%s %02d' % (faction, number)
            chinese_title = campaign.group(3).strip()
            if (key in titles_by_prefix
                    and titles_by_prefix[key] != chinese_title):
                prefix_collisions.append((key, suffix))
            else:
                titles_by_prefix[key] = chinese_title
            continue
        unmapped_title_labels.append(value)

    # Briefings and load lines keyed by the uppercase mission code.
    briefings_raw = {
        label[len('brief:'):].lower(): value
        for label, value in label_index.exact.items()
        if label.lower().startswith('brief:')
    }
    load_messages_raw = {
        label[len('loadmsg:'):].lower(): value
        for label, value in label_index.exact.items()
        if label.lower().startswith('loadmsg:')
    }

    def clean_block(text: str) -> str:
        text = str(text).replace('\r\n', '\n').replace('\r', '\n')
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    briefings: dict[str, str] = {}
    load_messages: dict[str, str] = {}
    for code in codes:
        briefing = briefings_raw.get(code.lower())
        if briefing:
            briefings[code] = clean_block(briefing)
        load_message = load_messages_raw.get(code.lower())
        if load_message:
            load_messages[code] = clean_block(load_message)

    report['fan_codes'] = fan_codes
    report['mission_codes'] = len(codes)
    report['titles_by_code'] = (len(titles_by_code), len(codes))
    report['titles_by_prefix'] = len(titles_by_prefix)
    report['title_simple_matches'] = simple_matches
    report['title_fuzzy_matches'] = fuzzy_matches
    report['unmatched_titles'] = unmatched_titles
    report['unmapped_title_labels'] = unmapped_title_labels
    report['title_prefix_collisions'] = prefix_collisions
    report['briefings'] = (len(briefings), len(codes))
    report['load_messages'] = (len(load_messages), len(codes))
    report['briefing_stats'] = {
        'with_objectives': sum(
            1 for text in briefings.values() if '任务目标' in text
        ),
        'with_blank_line_paragraphs': sum(
            1 for text in briefings.values() if '\n\n' in text
        ),
        'shortest': min((len(text) for text in briefings.values()), default=0),
        'longest': max((len(text) for text in briefings.values()), default=0),
    }
    return titles_by_prefix, titles_by_code, briefings, load_messages


def build_document(repo: Path, mix_path: Path):
    label_index, mix_report = load_mix_labels(mix_path)
    sections = parse_randomizer_inis(repo / 'configs')
    resolver = UnitNameResolver(sections, label_index)
    report: dict = {'mix': mix_report, 'ini_sections': len(sections)}
    index_report = {
        'labels': len(label_index.exact),
        'ambiguous_case_labels': len(label_index.ambiguous),
        'ambiguous_samples': label_index.ambiguous[:8],
    }
    strings = build_strings(repo, resolver, label_index, report)
    titles_by_prefix, titles_by_code, briefings, load_messages = build_missions(
        repo, label_index, report
    )

    document = {
        'schema_version': SCHEMA_VERSION,
        'description': CATALOG_DESCRIPTION,
        'sections': {
            'meta': {
                'language': 'zh-CN',
                'name': '简体中文',
                'source_language': 'en',
                'game': GAME_VERSION,
                'source': SOURCE_URL,
                'generator': 'tools/build_zh_game_names.py',
            },
            'strings': strings,
            'mission_titles': titles_by_prefix,
            'mission_titles_by_code': titles_by_code,
            'mission_briefings': briefings,
            'mission_load_messages': load_messages,
            'factions': dict(FACTION_NAMES_ZH),
        },
    }
    report['index'] = index_report
    report['output_strings'] = len(strings)
    report['output_titles'] = len(titles_by_prefix)
    report['output_titles_by_code'] = len(titles_by_code)
    report['output_briefings'] = len(briefings)
    report['output_load_messages'] = len(load_messages)
    return document, report


def format_report(report: dict, mix_path: Path) -> str:
    lines = ['Mental Omega zh-CN game-name coverage report']
    lines.append('  MIX: %s (%d bytes)' % (mix_path, report['mix']['size']))
    lines.append(
        '  CSF tables: %d candidate(s), %d parsed, %d skipped'
        % (
            report['mix']['candidates'],
            len(report['mix']['tables']),
            len(report['mix']['skipped']),
        )
    )
    for offset, reason in report['mix']['skipped']:
        lines.append('    skipped table at offset %d: %s' % (offset, reason))
    lines.append(
        '  labels: %d unique, %d case-variant ambiguity group(s)'
        % (
            report['index']['labels'],
            report['index']['ambiguous_case_labels'],
        )
    )
    for folded, variants in report['index']['ambiguous_samples']:
        rendered = ' | '.join(
            '%s=%s' % (label, value) for label, value in variants
        )
        lines.append('    case variant %s: %s' % (folded, rendered))
    lines.append('  generated INI sections: %d' % report['ini_sections'])
    lines.append(
        '  units (faction rosters): %d/%d'
        % (report['units'][0], report['units'][1])
    )
    lines.append(
        '  buildings (defense rosters): %d/%d'
        % (
            report['defense_buildings'][0],
            report['defense_buildings'][1],
        )
    )
    lines.append(
        '  buildings (special buildings): %d/%d'
        % (
            report['special_buildings'][0],
            report['special_buildings'][1],
        )
    )
    lines.append(
        '  special reward units: %d/%d'
        % (report['special_units'][0], report['special_units'][1])
    )
    lines.append(
        '  limited heroes: %d/%d'
        % (report['heroes'][0], report['heroes'][1])
    )
    lines.append(
        '  unit label aliases: %d/%d'
        % (report['unit_labels'][0], report['unit_labels'][1])
    )
    lines.append(
        '  extra unit IDs referenced by configs: %d/%d'
        % (report['extra_units'][0], report['extra_units'][1])
    )
    lines.append(
        '  superweapons: %d/%d'
        % (report['superweapons'][0], report['superweapons'][1])
    )
    lines.append(
        '  aid/support powers: %d/%d'
        % (report['powers'][0], report['powers'][1])
    )
    lines.append(
        '  mission titles by code: %d/%d (%d simple + %d fuzzy; fan codes '
        'skipped: %d)'
        % (
            report['titles_by_code'][0],
            report['titles_by_code'][1],
            report['title_simple_matches'],
            len(report['title_fuzzy_matches']),
            len(report['fan_codes']),
        )
    )
    for code, suffix in report['title_fuzzy_matches']:
        lines.append('    fuzzy title: %s -> map:tit%s' % (code, suffix))
    lines.append(
        '  mission title prefix keys: %d'
        % report['titles_by_prefix']
    )
    if report.get('unmatched_titles'):
        lines.append(
            '    unmatched mission codes: %s'
            % ', '.join(report['unmatched_titles'])
        )
    for label in report.get('unmapped_title_labels', []):
        lines.append('    unmapped title label: %s' % label)
    for key, suffix in report.get('title_prefix_collisions', []):
        lines.append(
            '    title prefix collision: %r also produced by tit%s'
            % (key, suffix)
        )
    for code, close in report.get('ambiguous_titles', []):
        lines.append(
            '    ambiguous fuzzy title for %s: %s' % (code, ', '.join(close))
        )
    lines.append(
        '  mission briefings: %d/%d'
        % (report['briefings'][0], report['briefings'][1])
    )
    stats = report.get('briefing_stats', {})
    if stats:
        lines.append(
            '    with objective lines: %d, with blank-line paragraphs: %d, '
            'length %d..%d chars'
            % (
                stats['with_objectives'],
                stats['with_blank_line_paragraphs'],
                stats['shortest'],
                stats['longest'],
            )
        )
    lines.append(
        '  mission load messages: %d/%d'
        % (report['load_messages'][0], report['load_messages'][1])
    )
    lines.append('  strings entries: %d' % report['output_strings'])
    if report['conflicts']:
        lines.append('  conflicting English strings resolved: %d'
                     % len(report['conflicts']))
        for english, kept, ignored, source in report['conflicts'][:5]:
            lines.append(
                '    %r kept %r over %r (%s)'
                % (english, kept, ignored, source)
            )
    unmapped = report.get('unmapped', {})
    for label, rows in (
        ('units', unmapped.get('units', [])),
        ('buildings', unmapped.get('buildings', [])),
        ('heroes', unmapped.get('heroes', [])),
        ('special units', unmapped.get('special_units', [])),
        ('superweapons', unmapped.get('superweapons', [])),
        ('powers', unmapped.get('powers', [])),
    ):
        if not rows:
            continue
        lines.append('  unmapped %s: %d (samples)' % (label, len(rows)))
        for row in rows[:8]:
            detail = ' [%s]' % row[2] if len(row) > 2 else ''
            lines.append(
                '    %s -> %s%s' % (row[0], row[1] or '?', detail)
            )
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            'Generate configs/localization/zh-CN.game.json from the official '
            'Mental Omega 3.3.6 Simplified Chinese CSF tables inside a MIX '
            'archive.'
        )
    )
    parser.add_argument(
        '--mix',
        required=True,
        type=Path,
        help='path to expandmo98.mix extracted from the zh-CN language pack',
    )
    parser.add_argument(
        '--repo',
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help='project root (default: parent directory of this script)',
    )
    parser.add_argument(
        '--check',
        action='store_true',
        help='only print the coverage report; do not write the catalog',
    )
    args = parser.parse_args(argv)

    mix_path = args.mix
    if not mix_path.is_file():
        parser.error('MIX file not found: %s' % mix_path)
    repo = args.repo
    if not (repo / 'configs').is_dir():
        parser.error('project root has no configs directory: %s' % repo)

    document, report = build_document(repo, mix_path)
    print(format_report(report, mix_path))

    if args.check:
        print('\n--check: no catalog written.')
        return 0

    output_path = repo / OUTPUT_RELATIVE
    output_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, indent=2) + '\n'
    output_path.write_text(text, encoding='utf-8')
    print('\nwrote %s (%d bytes)' % (output_path, len(text.encode('utf-8'))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
