def clean_clips(clips):
    used = {}
    replayed = {}
    result = []

    last_was_replay = False

    def overlaps(a, b, ranges):
        return any(
            a < right and b > left
            for left, right in ranges
        )

    def is_covered(a, b, ranges):
        return any(
            left <= a and right >= b
            for left, right in ranges
        )

    def merge(ranges):
        merged = []

        for left, right in sorted(ranges):
            if not merged or left > merged[-1][1]:
                merged.append((left, right))
            else:
                previous = merged[-1]

                merged[-1] = (
                    previous[0],
                    max(previous[1], right),
                )

        return merged

    for clip in clips:
        source = str(clip.get("source") or "")
        start = float(clip["start"])
        end = float(clip["end"])

        if start < 0 or end <= start:
            continue

        title = str(
            clip.get("title", "")
        ).upper()

        replay = "[REPLAY]" in title
        source_used = used.setdefault(source, [])
        source_replayed = replayed.setdefault(source, [])

        if replay:
            valid = (
                end - start <= 4.05
                and not last_was_replay
                and is_covered(start, end, source_used)
                and not overlaps(start, end, source_replayed)
            )

            if valid:
                copy = dict(clip)

                copy["intentional_replay"] = True

                result.append(copy)

                source_replayed.append((start, end))

                last_was_replay = True

            continue

        fragments = [(start, end)]

        for used_start, used_end in source_used:
            remaining = []

            for left, right in fragments:
                if (
                    right <= used_start
                    or left >= used_end
                ):
                    remaining.append(
                        (left, right)
                    )
                    continue

                if left < used_start:
                    remaining.append(
                        (left, used_start)
                    )

                if right > used_end:
                    remaining.append(
                        (used_end, right)
                    )

            fragments = remaining

            if not fragments:
                break

        for left, right in fragments:
            if right <= left:
                continue

            # Не оставляем совсем короткие обрывки,
            # появившиеся после устранения пересечений.
            if (
                right - left < 1
                and (left != start or right != end)
            ):
                continue

            copy = dict(clip)

            copy["start"] = left
            copy["end"] = right

            result.append(copy)

            source_used.append((left, right))

            last_was_replay = False

        used[source] = merge(source_used)

    return result
