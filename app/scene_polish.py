"""Постобработка выбранных сцен: смех, контекст и склейка соседних моментов."""

from __future__ import annotations

import math


DEFAULT_BEFORE = 2.2
DEFAULT_AFTER = 3.0
DEFAULT_MERGE_GAP = 4.0
DEFAULT_LAUGH_TAIL = 5.0


class NoLaughterError(ValueError):
    """Строгий отбор не нашёл ни одной сцены со смехом."""


def stamp(value):
    value = max(0, int(round(float(value))))
    return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"


def clip_source(clip):
    return str(clip.get("source") or "").strip().upper()


def group_duration(group):
    return sum(
        max(0.0, float(clip.get("end", 0)) - float(clip.get("start", 0)))
        for clip in group.get("clips", [])
    )


def laughter_events(entry):
    if not isinstance(entry, dict):
        return []
    data = entry.get("events_data")
    if not isinstance(data, dict):
        return []
    result = []
    for event in data.get("events", []):
        if event.get("type") != "laughter":
            continue
        try:
            start = float(event.get("time", 0))
            length = max(0.0, float(event.get("duration", 0)))
        except (TypeError, ValueError):
            continue
        result.append({
            "time": start,
            "end": start + length,
            "duration": length,
            "score": float(event.get("score", 0) or 0),
        })
    return result


def has_laughter(
    group,
    entries,
    max_tail=DEFAULT_LAUGH_TAIL,
    tail_window=DEFAULT_LAUGH_TAIL,
):
    """Проверить, что смех звучит в конце сцены, а не в её начале.

    Смех в первых секундах часто относится к предыдущей шутке. Принимаем
    только реакцию, которая заканчивается не раньше чем за 5 секунд до
    конца сцены (или начинается не позже чем через 5 секунд после него).
    """
    by_source = {}
    for clip in group.get("clips", []):
        if clip.get("replay"):
            continue
        by_source.setdefault(clip_source(clip), []).append(clip)

    for source, clips in by_source.items():
        entry = entries.get(source)
        if not entry:
            continue
        start = min(float(clip.get("start", 0)) for clip in clips)
        end = max(float(clip.get("end", 0)) for clip in clips)
        if end - start < 0.1:
            continue
        reaction_from = end - tail_window
        for event in laughter_events(entry):
            if (
                event["end"] > start
                and event["time"] >= start - 1.5
                and event["end"] >= reaction_from
                and event["time"] <= end + max_tail
            ):
                return True
    return False


def _merge_intervals(items, merge_gap):
    """items: [start, end, index, clip]; вернуть объединённые интервалы."""
    if not items:
        return []
    items = sorted(items, key=lambda item: (item[0], item[1]))
    merged = []
    for start, end, index, clip in items:
        if merged and start <= merged[-1][1] + merge_gap:
            target = merged[-1]
            target[1] = max(target[1], end)
            target[2] = min(target[2], index)
            # эффект первого фрагмента сохраняем
        else:
            merged.append([start, end, index, clip])
    return merged


def expand_group(
    group,
    entries,
    before=DEFAULT_BEFORE,
    after=DEFAULT_AFTER,
    merge_gap=0.6,
    laugh_tail=DEFAULT_LAUGH_TAIL,
):
    """Добавить подводку и реакцию, объединить пересекшиеся фрагменты."""
    clips = list(group.get("clips", []))
    normal_by_source = {}
    replays = []

    for index, clip in enumerate(clips):
        if clip.get("replay"):
            replays.append((index, dict(clip)))
            continue
        source = clip_source(clip)
        normal_by_source.setdefault(source, []).append((index, clip))

    normal = []
    for source, items in normal_by_source.items():
        entry = entries.get(source) or {}
        duration = float(entry.get("duration", 0) or 0)
        laughs = laughter_events(entry)
        intervals = []
        for index, clip in items:
            start = max(0.0, float(clip.get("start", 0)) - before)
            end = float(clip.get("end", 0)) + after
            if duration > 0:
                end = min(duration, end)

            # Если в хвосте слышен смех, обязательно захватываем реакцию.
            for event in laughs:
                if (
                    event["time"] <= float(clip.get("end", 0)) + laugh_tail
                    and event["end"] >= float(clip.get("start", 0)) - 1.0
                ):
                    end = max(end, event["end"] + 0.5)
                    if duration > 0:
                        end = min(duration, end)

            if end - start < 0.3:
                continue
            intervals.append([start, end, index, dict(clip)])

        for start, end, index, clip in _merge_intervals(intervals, merge_gap):
            clip["start"] = round(start, 3)
            clip["end"] = round(end, 3)
            normal.append((index, clip))

    result_clips = [
        clip for _, clip in sorted(normal + replays, key=lambda item: item[0])
    ]
    result = dict(group)
    result["clips"] = result_clips
    result["duration"] = group_duration(result)
    return result


def merge_neighbor_groups(
    groups,
    entries,
    max_gap=DEFAULT_MERGE_GAP,
):
    """Склеить соседние сцены одного источника в одну цельную сцену."""
    result = []
    merged_count = 0

    for group in groups:
        target = None
        for candidate in result:
            if _groups_touch(candidate, group, max_gap):
                target = candidate
                break
        if target is None:
            result.append(dict(group, clips=list(group.get("clips", []))))
            continue

        target["clips"] = _merge_clips(
            target.get("clips", []) + group.get("clips", []),
            merge_gap=1.25,
        )
        target["duration"] = group_duration(target)
        target["score"] = max(
            float(target.get("score", 0) or 0),
            float(group.get("score", 0) or 0),
        )
        if group.get("reason") and group["reason"] != target.get("reason"):
            target["reason"] = (
                str(target.get("reason", "")) or ""
            )
        merged_count += 1

    return result, merged_count


def _groups_touch(left, right, max_gap):
    left_by_source = _clips_by_source(left)
    right_by_source = _clips_by_source(right)
    for source in set(left_by_source) & set(right_by_source):
        for a in left_by_source[source]:
            for b in right_by_source[source]:
                gap = max(
                    float(a.get("start", 0)),
                    float(b.get("start", 0)),
                ) - min(
                    float(a.get("end", 0)),
                    float(b.get("end", 0)),
                )
                if gap <= max_gap:
                    return True
    return False


def _clips_by_source(group):
    result = {}
    for clip in group.get("clips", []):
        if clip.get("replay"):
            continue
        result.setdefault(clip_source(clip), []).append(clip)
    return result


def _merge_clips(clips, merge_gap=0.05):
    normal = []
    replays = []
    for index, clip in enumerate(clips):
        if clip.get("replay"):
            replays.append((index, dict(clip)))
        else:
            normal.append((index, dict(clip)))

    merged = []
    by_source = {}
    for index, clip in normal:
        by_source.setdefault(clip_source(clip), []).append((index, clip))
    for source, items in by_source.items():
        intervals = [
            [
                float(clip.get("start", 0)),
                float(clip.get("end", 0)),
                index,
                clip,
            ]
            for index, clip in items
        ]
        for start, end, index, clip in _merge_intervals(
            intervals,
            merge_gap,
        ):
            clip["start"] = round(start, 3)
            clip["end"] = round(end, 3)
            merged.append((index, clip))
    merged.extend(replays)
    merged.sort(key=lambda item: item[0])
    return [clip for _, clip in merged]


def _value(group):
    length = max(0.1, group_duration(group))
    score = float(group.get("score", 0) or 0)
    return (score * score) * math.sqrt(min(length, 30.0))


def fit_budget(groups, limit):
    """Уложить сцены в строгий лимит, сохраняя порядок лучших сцен."""
    if not limit or limit <= 0:
        return list(groups), 0

    result = list(groups)
    dropped = 0
    limit = float(limit)

    while result and sum(group_duration(item) for item in result) > limit + 0.05:
        if len(result) == 1:
            # Одна слишком длинная сцена. Сначала жертвуем подводкой,
            # чтобы сохранить реакцию и смех в конце.
            group = dict(result[0])
            clips = [dict(clip) for clip in group.get("clips", [])]
            excess = sum(group_duration(item) for item in result) - limit
            for clip in clips:
                if excess <= 0:
                    break
                if clip.get("replay"):
                    continue
                start = float(clip.get("start", 0))
                cut = min(max(0.0, start), excess)
                if cut > 0:
                    clip["start"] = round(start + cut, 3)
                    excess -= cut
            for clip in reversed(clips):
                if excess <= 0:
                    break
                if clip.get("replay"):
                    continue
                length = float(clip.get("end", 0)) - float(clip.get("start", 0))
                cut = min(max(0.0, length - 0.3), excess)
                if cut > 0:
                    clip["end"] = round(float(clip["end"]) - cut, 3)
                    excess -= cut
            # Удаляем пустые фрагменты.
            clips = [
                clip for clip in clips
                if float(clip.get("end", 0)) - float(clip.get("start", 0)) >= 0.25
            ]
            group["clips"] = clips
            group["duration"] = group_duration(group)
            return [group] if clips else [], dropped + 1

        lowest_index = min(
            range(len(result)),
            key=lambda index: (_value(result[index]), index),
        )
        result.pop(lowest_index)
        dropped += 1

    return result, dropped


def polish_groups(
    groups,
    entries,
    strict_laughter=False,
    before=DEFAULT_BEFORE,
    after=DEFAULT_AFTER,
    merge_gap=DEFAULT_MERGE_GAP,
    limit=0,
    vlog=False,
    use_events=True,
    use_laughter=True,
):
    """Полный проход постобработки выбранных сцен."""
    if vlog:
        strict_laughter = False
        before, after, merge_gap = 1.5, 2.2, 3.0

    gated_out = 0
    if strict_laughter:
        filtered = []
        for group in groups:
            if has_laughter(group, entries):
                filtered.append(group)
            else:
                gated_out += 1
        groups = filtered

    expanded = [
        expand_group(
            group,
            entries,
            before=before,
            after=after,
        )
        for group in groups
    ]

    merged_count = 0
    if merge_gap and merge_gap > 0:
        expanded, merged_count = merge_neighbor_groups(
            expanded,
            entries,
            max_gap=merge_gap,
        )

    fitted, trimmed = fit_budget(expanded, limit)
    return fitted, {
        "gated_out": gated_out,
        "merged": merged_count,
        "trimmed": trimmed,
        "before": before,
        "after": after,
    }
