from pathlib import Path
import json
import math
import re

from json_tools import extract_json

VERSION = "1.0.0"

TIME = r"\d{1,3}:[0-5]\d:[0-5]\d(?:[.,]\d{1,3})?"
RANGE_RE = re.compile(
    r"(" + TIME + r")\s*[-–—−]\s*(" + TIME + r")"
)
SOURCE_RE = re.compile(r"\b(VIDEO_\d{2,})\b", re.I)
SOURCE_LINE_RE = re.compile(
    r"^\[(VIDEO_\d{2,})\]\s*\|\s*(.+?)\s*\|\s*(" + TIME + r")\s*$",
    re.I,
)


def stamp(value):
    n = max(0, int(value))
    return f"{n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}"


def clock(value):
    total = max(0.0, float(value))
    cs = int(round(total * 100))
    sec, cs = divmod(cs, 100)
    h, rem = divmod(sec, 3600)
    m, sec = divmod(rem, 60)
    base = f"{h:02}:{m:02}:{sec:02}"
    return base + (f".{cs:02}" if cs else "")


def parse_clock(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().replace(",", ".")
    parts = text.split(":")
    if len(parts) == 2:
        minutes, seconds = parts
        return int(minutes) * 60 + float(seconds)
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return float(text)


def clean_title(value):
    title = re.sub(r"[\[\]\r\n#*_`]", "", str(value or "Сцена"))
    title = re.sub(SOURCE_RE, "", title)
    title = re.sub(r"\d+:\d+:\d+(?:[.,]\d+)?", "", title)
    return " ".join(title.split())[:100] or "Сцена"


def clean_reason(value):
    reason = " ".join(str(value or "").split())
    reason = re.sub(r"[\[\]\r\n#*_`]", "", reason)
    return reason[:240]


def make_sources(paths, durations):
    result = []
    for index, path in enumerate(paths):
        duration = float(durations[index]) if durations else 0.0
        resolved = str(Path(path).resolve())
        result.append({
            "id": f"VIDEO_{index + 1:02d}",
            "path": resolved,
            "name": Path(path).name,
            "duration": duration,
        })
    return result


def duration_map(sources):
    if isinstance(sources, dict):
        return {
            str(key).upper(): float(value)
            for key, value in sources.items()
        }
    return {
        str(item["id"]).upper(): float(item.get("duration", 0))
        for item in sources
    }


def manifest_text(sources):
    lines = ["### ИСТОЧНИКИ"]
    for item in sources:
        lines.append(
            f"[{item['id']}] | {item['path']} | {clock(item['duration'])}"
        )
    return "\n".join(lines)


def prepare_events(data):
    windows = {}
    for event in data.get("events", []):
        time = float(event.get("time", 0))
        kind = event.get("type", "")
        window = int(time // 15) * 15
        if window not in windows:
            windows[window] = {
                "motion": 0,
                "scene": 0,
                "loud": [],
                "highlight": [],
                "laughter": [],
                "silence": [],
            }
        bucket = windows[window]
        if kind == "motion":
            bucket["motion"] += 1
        elif kind == "scene":
            bucket["scene"] += 1
        elif kind == "loud":
            bucket["loud"].append(stamp(time))
        elif kind == "highlight":
            bucket["highlight"].append(stamp(time))
        elif kind == "laughter":
            bucket["laughter"].append(
                f"{stamp(time)} ({float(event.get('score', 0)):.2f})"
            )
        elif kind == "silence":
            length = float(event.get("duration", 0))
            if length >= 3:
                bucket["silence"].append(
                    f"{stamp(time)} ({length:.1f} сек.)"
                )
    result = []
    for window, bucket in sorted(windows.items()):
        parts = []
        if bucket["motion"]:
            parts.append(f"движений: {bucket['motion']}")
        if bucket["scene"]:
            parts.append(f"смен сцен: {bucket['scene']}")
        if bucket["loud"]:
            parts.append("громко: " + ", ".join(bucket["loud"]))
        if bucket["highlight"]:
            parts.append(
                "движение со звуком: " + ", ".join(bucket["highlight"])
            )
        if bucket["laughter"]:
            parts.append("смех: " + ", ".join(bucket["laughter"]))
        if bucket["silence"]:
            parts.append("паузы: " + ", ".join(bucket["silence"]))
        if parts:
            result.append(f"[{stamp(window)}] " + "; ".join(parts))
    return "\n".join(result)


def transcript_snippet(data, start, end, limit=260):
    if not isinstance(data, dict):
        return ""
    pieces = []
    for segment in data.get("segments", []):
        a = float(segment.get("start", 0))
        b = float(segment.get("end", a))
        if b <= start or a >= end:
            continue
        text = " ".join(str(segment.get("text", "")).split())
        if text:
            pieces.append(text)
    result = " ".join(pieces)
    return result[:limit] + ("…" if len(result) > limit else "")


def _source_blocks(entry, budget):
    source_id = entry["id"]
    header = (
        f"### ИСТОЧНИК {source_id} | {entry['name']} | "
        f"длительность {stamp(entry['duration'])}"
    )
    lines = []
    if entry.get("transcript"):
        lines.extend(str(entry["transcript"]).splitlines())
    if entry.get("events"):
        if lines:
            lines.append("")
        lines.append("КАРТА СОБЫТИЙ (окна по 15 секунд):")
        lines.extend(str(entry["events"]).splitlines())
    if not lines:
        lines = ["(текстовых данных по этому файлу нет)"]

    available = max(2000, budget - len(header) - 40)
    blocks = []
    current = []
    size = 0
    for line in lines:
        piece = line if len(line) <= available else line[:available]
        if current and size + len(piece) + 1 > available:
            blocks.append("\n".join(current))
            current = []
            size = 0
        current.append(piece)
        size += len(piece) + 1
    if current:
        blocks.append("\n".join(current))
    result = []
    for index, block in enumerate(blocks, 1):
        title = header
        if len(blocks) > 1:
            title += f" (часть {index})"
        result.append((title + "\n" + block, source_id))
    return result


def build_material_chunks(entries, budget=110000):
    pieces = []
    for entry in entries:
        pieces.extend(_source_blocks(entry, budget))
    chunks = []
    current = []
    current_size = 0
    current_ids = []
    for text, source_id in pieces:
        if current and current_size + len(text) + 2 > budget:
            chunks.append({
                "text": "\n\n".join(current),
                "sources": list(dict.fromkeys(current_ids)),
            })
            current = []
            current_size = 0
            current_ids = []
        current.append(text)
        current_size += len(text) + 2
        current_ids.append(source_id)
    if current:
        chunks.append({
            "text": "\n\n".join(current),
            "sources": list(dict.fromkeys(current_ids)),
        })
    return chunks


def _score(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        match = re.fullmatch(
            r"\s*(\d+(?:[.,]\d+)?)\s*(?:/\s*10)?\s*",
            value,
        )
        if not match:
            return None
        number = float(match.group(1).replace(",", "."))
    else:
        return None
    return max(1, min(10, int(round(number))))


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return parse_clock(value)
        except (TypeError, ValueError):
            return None
    return None


def decode_groups(text, sources, default_source=None, max_groups=160):
    durations = duration_map(sources)
    data = extract_json(text)
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект JSON.")
    raw_groups = data.get("groups")
    if not isinstance(raw_groups, list):
        raise ValueError("В ответе нет списка groups.")
    if len(raw_groups) > max_groups:
        raw_groups = raw_groups[:max_groups]

    result = []
    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        score = _score(group.get("score"))
        clips = group.get("clips")
        if score is None or not isinstance(clips, list) or not clips:
            continue
        selected = []
        covered = {}
        replayed = {}
        previous_replay = False
        for clip in clips:
            if len(selected) >= 8:
                break
            if not isinstance(clip, dict):
                continue
            source = str(
                clip.get("source") or default_source or ""
            ).upper()
            if source not in durations:
                continue
            a = _number(clip.get("start"))
            b = _number(clip.get("end"))
            if a is None or b is None:
                continue
            duration = durations[source]
            if duration > 0:
                if a >= duration:
                    continue
                b = min(b, duration)
            if a < 0 or b <= a:
                continue
            a = round(a, 2)
            b = round(b, 2)
            if b - a < 0.2:
                continue
            effect = str(clip.get("effect", "none")).lower()
            if effect not in ("none", "zoom", "bw"):
                effect = "none"
            replay = clip.get("replay", False)
            if not isinstance(replay, bool):
                replay = bool(replay)
            source_covered = covered.setdefault(source, [])
            source_replayed = replayed.setdefault(source, [])
            if replay:
                valid = (
                    b - a <= 4.05
                    and not previous_replay
                    and any(
                        x - 0.01 <= a and y + 0.01 >= b
                        for x, y in source_covered
                    )
                    and not any(
                        a < y and b > x
                        for x, y in source_replayed
                    )
                )
                if not valid:
                    continue
                source_replayed.append((a, b))
            else:
                if any(
                    a < y and b > x
                    for x, y in source_covered
                ):
                    continue
                source_covered.append((a, b))
            selected.append({
                "source": source,
                "start": a,
                "end": b,
                "effect": effect,
                "replay": replay,
            })
            previous_replay = replay
        if selected:
            result.append({
                "title": clean_title(group.get("title", "Сцена")),
                "score": score,
                "reason": clean_reason(group.get("reason", "")),
                "clips": selected,
                "duration": sum(
                    c["end"] - c["start"] for c in selected
                ),
            })
    return result


def dedupe_groups(groups):
    kept = {}
    order = []
    for group in groups:
        signature = tuple(sorted(
            (
                c["source"],
                round(c["start"], 2),
                round(c["end"], 2),
                bool(c["replay"]),
            )
            for c in group["clips"]
        ))
        previous = kept.get(signature)
        if previous is None:
            kept[signature] = group
            order.append(signature)
        elif (
            group["score"] > previous["score"]
            or (
                group["score"] == previous["score"]
                and len(group["reason"]) > len(previous["reason"])
            )
        ):
            kept[signature] = group
    return [kept[key] for key in order]


def _collides(group, used):
    for clip in group["clips"]:
        if clip["replay"]:
            continue
        source = clip["source"]
        a, b = clip["start"], clip["end"]
        for x, y in used.get(source, []):
            if a < y and b > x:
                return True
    return False


def _mark_used(group, used):
    for clip in group["clips"]:
        if not clip["replay"]:
            used.setdefault(clip["source"], []).append(
                (clip["start"], clip["end"])
            )


def choose_groups(groups, limit=0, humor=False, minimum=None):
    if minimum is None:
        minimum = 6 if humor else 4
    candidates = [
        (index, group)
        for index, group in enumerate(groups)
        if group["score"] >= minimum
        and (limit <= 0 or group["duration"] <= limit + 0.05)
    ]
    candidates.sort(
        key=lambda pair: (-pair[1]["score"], pair[1]["duration"])
    )
    used = {}
    compatible = []
    for index, group in candidates:
        if _collides(group, used):
            continue
        compatible.append((index, group))
        _mark_used(group, used)
    if not compatible:
        return []
    if limit <= 0:
        return [group for _, group in sorted(compatible)]
    budget = int(math.floor(limit + 1e-6))
    states = {0: (0.0, ())}
    for index, group in compatible:
        length = group["duration"]
        slots = max(1, int(math.ceil(length - 1e-6)))
        value = (
            group["score"] ** 2
            * math.sqrt(min(length, 30))
            + group["score"] * 0.15
        )
        for spent, (old_score, picked) in list(states.items()):
            new_time = spent + slots
            if new_time > budget:
                continue
            new_score = old_score + value
            previous = states.get(new_time)
            if previous is None or new_score > previous[0]:
                states[new_time] = (new_score, picked + (index,))
    best = max(states, key=lambda t: (states[t][0], t))
    indices = sorted(states[best][1])
    return [groups[i] for i in indices]


def select_ordered(groups, order, limit=0, humor=False, minimum=None):
    if minimum is None:
        minimum = 6 if humor else 4
    used = {}
    chosen = []
    seen = set()
    total = 0.0
    for index in order:
        if index in seen or not 0 <= index < len(groups):
            continue
        seen.add(index)
        group = groups[index]
        if group["score"] < minimum:
            continue
        if limit > 0 and total + group["duration"] > limit + 0.05:
            continue
        if _collides(group, used):
            continue
        _mark_used(group, used)
        chosen.append(group)
        total += group["duration"]
    return chosen


def total_duration(groups):
    return sum(
        c["end"] - c["start"]
        for group in groups
        for c in group["clips"]
    )


def build_plan(groups, limit, sources, humor=False):
    output = [
        manifest_text(sources),
        "",
        "### ОБЩАЯ ИДЕЯ",
        f"AutoCut AI Multi-Reel v{VERSION}",
        f"Лимит в секундах: {int(limit) if limit else 0}",
        "",
        "### ВСТУПЛЕНИЕ",
        "Нет.",
        "",
        "### ПЛАН МОНТАЖА",
    ]
    number = 0
    total = 0.0
    for group in groups:
        for clip in group["clips"]:
            number += 1
            tags = [f"[{clip['source']}]"]
            if clip.get("replay"):
                tags.append("[REPLAY]")
            if clip.get("effect") == "zoom":
                tags.append("[ZOOM]")
            if clip.get("effect") == "bw":
                tags.append("[BW]")
            a = clip["start"]
            b = clip["end"]
            total += b - a
            output.extend([
                "",
                f"#### Эпизод {number}. "
                + " ".join(tags)
                + " "
                + group["title"],
                f"[{clock(a)}-{clock(b)}]",
                f"Оценка режиссёра: {group['score']}/10",
            ])
            if group.get("reason"):
                output.append(f"Причина: {group['reason']}")
    output.extend([
        "",
        "### ЧТО ВЫРЕЗАТЬ",
        "Все остальные материалы.",
        "",
        "### ИТОГ",
        f"Фрагментов: {number}",
        f"Продолжительность: {clock(total)}",
    ])
    return "\n".join(output), total


def process_result(
    text,
    sources,
    limit,
    humor=False,
    default_source=None,
):
    groups = decode_groups(text, sources, default_source=default_source)
    groups = dedupe_groups(groups)
    selected = choose_groups(groups, limit, humor)
    if not selected:
        raise ValueError(
            "Нет подходящих законченных сцен в пределах лимита.\n"
            "Попробуйте изменить пожелания или длительность."
        )
    plan, total = build_plan(selected, limit, sources, humor)
    if limit > 0 and total > limit + 0.05:
        raise ValueError("Нарушен лимит длительности.")
    return plan, total, len(groups), len(selected)


def build_cards(groups, entries_by_source):
    cards = []
    for index, group in enumerate(groups, 1):
        ref = f"{index:03d}"
        lines = [
            f"[{ref}] | оценка {group['score']}/10 | {group['title']}"
        ]
        if group.get("reason"):
            lines.append("Причина: " + group["reason"])
        for clip in group["clips"]:
            flags = [clip["effect"]]
            if clip["replay"]:
                flags.append("replay")
            lines.append(
                f"- {clip['source']}: "
                f"{clock(clip['start'])}-{clock(clip['end'])} "
                f"({'; '.join(flags)})"
            )
            entry = entries_by_source.get(clip["source"], {})
            snippet = transcript_snippet(
                entry.get("transcript_data"),
                clip["start"],
                clip["end"],
            )
            if snippet:
                lines.append(f"  Текст: {snippet}")
        cards.append("\n".join(lines))
    return "\n\n".join(cards)


def parse_sources(text):
    result = {}
    section = None
    for raw in str(text).splitlines():
        line = raw.strip()
        lower = re.sub(r"[#*_`]", "", line).strip().lower()
        if lower.startswith("источники"):
            section = "sources"
            continue
        if lower.startswith((
            "общая идея",
            "вступление",
            "план монтажа",
            "что вырезать",
            "итог",
        )):
            section = None
            continue
        if section == "sources":
            match = SOURCE_LINE_RE.match(line)
            if match:
                result[match.group(1).upper()] = {
                    "path": match.group(2),
                    "duration": parse_clock(match.group(3)),
                }
    return result


def ranges(text):
    result = []
    for match in RANGE_RE.finditer(text):
        start = parse_clock(match.group(1))
        end = parse_clock(match.group(2))
        if end > start:
            result.append((start, end))
    return result


def parse_plan(text, remove_cuts=True):
    section = None
    pending = None
    intro = []
    episodes = []
    cuts = []
    for raw in str(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        clean = re.sub(r"[#*_`]", "", line).strip()
        lower = clean.lower()
        if lower.startswith("источники"):
            section = "sources"
            pending = None
            continue
        if lower.startswith("общая идея"):
            section = None
            continue
        if lower.startswith("вступление"):
            section = "intro"
            pending = None
            continue
        if lower.startswith("план монтажа"):
            section = "episodes"
            pending = None
            continue
        if lower.startswith("что вырезать"):
            section = "cuts"
            pending = None
            continue
        if lower.startswith(("музыка и атмосфера", "итог")):
            section = None
            pending = None
            continue
        if section == "sources":
            continue
        source_match = SOURCE_RE.search(line)
        source = (
            source_match.group(1).upper() if source_match else None
        )
        if section == "intro":
            if lower.startswith((
                "эффекты:",
                "звук:",
                "визуальная проверка:",
            )):
                section = None
                continue
            for start, end in ranges(clean):
                intro.append({
                    "start": start,
                    "end": end,
                    "title": "Вступление",
                    "source": source,
                })
        elif section == "episodes":
            if re.match(r"эп[ие]зод\s*№?\s*\d+", lower):
                pending = (clean, source)
            if pending is not None:
                found = ranges(clean)
                if found:
                    start, end = found[0]
                    episodes.append({
                        "start": start,
                        "end": end,
                        "title": pending[0],
                        "source": source or pending[1],
                    })
                    pending = None
        elif section == "cuts":
            for start, end in ranges(clean):
                cuts.append((source, start, end))
    selected = intro + episodes
    result = []
    for clip in selected:
        pieces = [(clip["start"], clip["end"])]
        if remove_cuts:
            for cut_source, cut_start, cut_end in cuts:
                if cut_source and clip.get("source") and (
                    cut_source != clip["source"]
                ):
                    continue
                remaining = []
                for start, end in pieces:
                    if cut_end <= start or cut_start >= end:
                        remaining.append((start, end))
                        continue
                    if start < cut_start:
                        remaining.append((start, cut_start))
                    if end > cut_end:
                        remaining.append((cut_end, end))
                pieces = remaining
        for start, end in pieces:
            if end > start:
                item = {
                    "start": start,
                    "end": end,
                    "title": clip["title"],
                }
                if clip.get("source"):
                    item["source"] = clip["source"]
                result.append(item)
    return result
