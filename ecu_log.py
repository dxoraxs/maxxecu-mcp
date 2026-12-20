"""Read MTune internal recordings in memory. Never unpack files to disk."""
import math
import operator
import re
import struct
from array import array
from bisect import bisect_left, bisect_right
from io import BytesIO
from itertools import accumulate, pairwise
from sys import byteorder
from zipfile import BadZipFile, ZipFile

import lz4.frame
from PIL import Image, ImageDraw

EXTENSIONS = (".maxxlog", ".maxxecu-zip-log")
LIMIT = 32_000_000
CLOCK = "Log Timestamp [498]"


def package(data):
    with ZipFile(BytesIO(data)) as archive:
        logs = [i for i in archive.infolist() if i.filename.lower().endswith(".maxxlog")]
        if not logs and any(i.lower().endswith(".maxxecu-log") for i in archive.namelist()):
            return None, None
        if len(logs) != 1 or logs[0].file_size > 16_000_000:
            raise ValueError("Ожидается один .maxxlog до 16 МБ")
        rate = None
        if "fileinfo01.LogMetaData" in archive.namelist():
            meta = archive.getinfo("fileinfo01.LogMetaData")
            if meta.file_size > 4096:
                raise ValueError("Слишком большой блок метаданных")
            match = re.search(rb"(?m)^LogRate=([^\r\n]+)", archive.read(meta))
            if match:
                rate = float(match[1])
        return archive.read(logs[0]), rate


def decode(data, rate=None):
    decoder = lz4.frame.LZ4FrameDecompressor()
    raw = decoder.decompress(data, max_length=LIMIT + 1)
    if len(raw) > LIMIT or not decoder.eof or decoder.unused_data or len(raw) < 8:
        raise ValueError("Повреждённый LZ4 или запись больше 32 МБ")
    n, size = struct.unpack_from("<II", raw)
    if not 1 <= n <= 512 or not 1 <= size <= 1_000_000:
        raise ValueError("Недопустимые размеры записи")
    pos = 8
    scales = {}
    for _ in range(n):
        length = raw[pos]
        pos += 1
        name = raw[pos:pos+length].decode("latin1")
        pos += length
        scale, = struct.unpack_from("<f", raw, pos)
        pos += 4
        if not name.isprintable() or not name or name in scales or not math.isfinite(scale):
            raise ValueError("Некорректный заголовок канала")
        scales[name] = float(f"{scale:.7g}")
    if len(raw) != pos + 2*n*size:
        raise ValueError("Размер массива каналов не совпадает с заголовком")
    values = array("h")
    values.frombytes(memoryview(raw)[pos:])
    if byteorder != "little":
        values.byteswap()
    channels = {key: (values[i*size:(i+1)*size], scale)
                for i, (key, scale) in enumerate(scales.items())}
    if CLOCK in channels:
        ticks, scale = channels[CLOCK]
        if scale <= 0 or min(ticks[1:], default=0) < 0:
            raise ValueError("Некорректные интервалы времени")
        # The first tick is a sentinel. Subsequent deltas are in scaled milliseconds.
        times = array("d", (round(t * scale, 8) for t in accumulate(ticks[1:], initial=0)))
        clock = CLOCK
    elif rate and math.isfinite(rate) and 0 < rate <= 3600:
        times = array("d", (round(i * rate * 1000, 8) for i in range(size)))
        clock = "estimated from LogRate"
    else:
        raise ValueError("Нет временной шкалы Log Timestamp или LogRate")
    return times, clock, channels


def load(key, data):
    try:
        rate = None
        if key.lower().endswith(".maxxecu-zip-log"):
            data, rate = package(data)
            if data is None:
                return None
        return decode(data, rate)
    except (BadZipFile, RuntimeError, IndexError, struct.error, EOFError, ValueError) as exc:
        raise ValueError(f"{key}: ошибка чтения записи ({exc})") from exc


def report(log, names, start, count, limits, ignore):
    times, clock, channels = log
    if not 0 <= start < len(times) or not 0 <= count <= 1000:
        raise ValueError("Проверь индекс start и count (0–1000)")
    selected = names or list(channels)
    if count and len(selected) > 8:
        raise ValueError("Для выборки укажи до восьми каналов")
    if set(limits) - set(selected):
        raise ValueError("Добавь каналы с ограничениями в выборку")
    if set(ignore) - set(selected):
        raise ValueError("Добавь каналы с исключениями в выборку")
    for numbers in ignore.values():
        if len(numbers) > 8 or not all(math.isfinite(x) for x in numbers):
            raise ValueError("Для исключений укажи до восьми конечных чисел на канал")
    result = {"samples": len(times), "duration_ms": times[-1], "clock": clock, "channels": {}}
    result["effective_hz"] = round(1000 * (len(times)-1) / times[-1], 3) if times[-1] else None
    result["max_interval_ms"] = round(max((b-a for a, b in pairwise(times)), default=0), 8)
    if count:
        result["time_ms"] = list(times[start:start+count])
    for name in dict.fromkeys(selected):
        if name not in channels:
            raise ValueError(f"Нет канала {name}")
        raw, scale = channels[name]
        kept = None
        if name in ignore:
            skip = set(ignore[name])
            kept = [i for i, x in enumerate(raw) if round(x*scale, 8) not in skip]
            values = [raw[i] for i in kept]
        else:
            values = raw
        info = dict.fromkeys(("min", "max", "min_ms", "max_ms", "mean"))
        if values:
            low, high = sorted((min(values), max(values)), key=lambda x: x * scale)
            at = (lambda x: raw.index(x)) if kept is None else (lambda x: kept[values.index(x)])
            info = {"min": round(low*scale, 8), "max": round(high*scale, 8),
                    "min_ms": times[at(low)], "max_ms": times[at(high)],
                    "mean": round(sum(values)*scale/len(values), 8)}
        if kept is not None:
            info["ignored_samples"] = len(raw) - len(kept)
        if count:
            info["values"] = [round(x*scale, 8) for x in raw[start:start+count]]
        if name in limits:
            lo, hi = limits[name]
            if not math.isfinite(lo) or not math.isfinite(hi) or lo > hi:
                raise ValueError("Проверь границы канала")
            outside = 0
            for i in range(len(raw)) if kept is None else kept:
                if not lo <= round(raw[i]*scale, 8) <= hi:
                    if not outside:
                        info["first_outside_ms"] = times[i]
                        info["first_outside_index"] = i
                    outside += 1
            info["outside_samples"] = outside
        result["channels"][name] = info
    return result


def events(log, channel, condition, threshold, channels, offset, limit):
    times, clock, data = log
    comparisons = {"lt": operator.lt, "gt": operator.gt, "eq": operator.eq, "ne": operator.ne}
    if condition not in comparisons or not math.isfinite(threshold):
        raise ValueError("Укажи lt, gt, eq или ne и конечный порог")
    names = list(dict.fromkeys([channel, *channels]))
    if len(names) > 8 or offset < 0 or not 1 <= limit <= 50:
        raise ValueError("До 8 каналов, offset >= 0, limit от 1 до 50")
    for name in names:
        if name not in data:
            raise ValueError(f"Нет канала {name}")

    compare = comparisons[condition]
    raw, scale = data[channel]
    page = []
    total = 0
    elapsed = 0.0
    start = None
    # Close an open run at the last timestamp without inventing an extra interval.
    for stop in range(len(times) + 1):
        if stop < len(times) and compare(round(raw[stop] * scale, 8), threshold):
            if start is None:
                start = stop
            continue
        if start is None:
            continue
        end = times[min(stop, len(times)-1)]
        duration = end - times[start]
        elapsed += duration
        if offset <= total < offset + limit:
            stats = {}
            for name in names:
                values, factor = data[name]
                part = values[start:stop]
                low, high = sorted((min(part)*factor, max(part)*factor))
                stats[name] = {
                    "before": round(values[start-1]*factor, 8) if start else None,
                    "min": round(low, 8), "max": round(high, 8),
                    "after": round(values[stop]*factor, 8) if stop < len(times) else None,
                }
            page.append({"start_index": start, "samples": stop-start, "start_ms": times[start],
                         "end_ms": end, "duration_ms": round(duration, 8),
                         "starts_at_boundary": start == 0, "ends_at_boundary": stop == len(times),
                         "channels": stats})
        total += 1
        start = None
    return {"clock": clock, "total": total, "total_ms": round(elapsed, 8), "events": page}


RPM = "RPM [61]"
VOLTAGE = "Battery voltage [21]"
SYNC = "In Sync [38]"
ERROR = "Last sync error [40]"
CAMS = {1: ("Intake cam 1 ctrl duty [192]", "Intake cam 1 position [188]"),
        2: ("Intake cam 2 ctrl duty [194]", "Intake cam 2 position [190]")}


def startup(log, threshold, offset):
    times, clock, data = log
    for name in (RPM, VOLTAGE):
        if name not in data:
            raise ValueError(f"Нет канала {name}")
    if not math.isfinite(threshold) or offset < 0:
        raise ValueError("Нужен конечный порог напряжения и неотрицательный offset")
    rpm, scale = data[RPM]
    volts, factor = data[VOLTAGE]
    starts = []
    total = 0
    stationary_start = 0
    for i, speed in enumerate(rpm):
        if speed == 0:
            continue
        if stationary_start == i or speed * scale <= 0:
            stationary_start = i + 1
            continue
        total += 1
        left = max(stationary_start, bisect_left(times, times[i]-2000))
        stationary_start = i + 1
        if total <= offset or len(starts) >= 20:
            continue
        right = bisect_right(times, times[i]+1000)
        # Stop before another attempt, including its stationary period.
        right = next((j for j in range(i+1, right) if rpm[j] == 0), right)
        values = [round(v*factor, 8) for v in volts[left:right]]
        low = min(values)
        below = sum(times[j+1]-times[j] for j in range(left, right-1) if values[j-left] < threshold)
        start = {"rpm_start_ms": times[i], "window_ms": [times[left], times[right-1]],
                 "min_voltage": low, "min_ms": times[left+values.index(low)],
                 "below_ms": round(below, 8), "sync_losses": None}
        if SYNC in data:
            sync, multiplier = data[SYNC]
            losses = []
            for j in range(left+1, right):
                if sync[j-1]*multiplier != 1 or sync[j] != 0:
                    continue
                recovery = next((k for k in range(j+1, right) if sync[k]*multiplier == 1), None)
                code = None
                if ERROR in data:
                    errors, unit = data[ERROR]
                    code = round(errors[j]*unit, 8)
                losses.append({"at_ms": times[j], "error": code,
                               "recovery_ms": None if recovery is None else round(times[recovery]-times[j], 8)})
                if len(losses) == 20:
                    break
            start["sync_losses"] = losses
        starts.append(start)
    return {"clock": clock, "threshold_v": threshold, "total": total, "starts": starts}


def vvt(log, bank, change_deg, offset, min_duty):
    if bank not in CAMS or not math.isfinite(change_deg) or change_deg <= 0:
        raise ValueError("Выбери впуск 1 или 2 и положительный порог угла")
    if not math.isfinite(min_duty) or min_duty < 0:
        raise ValueError("min_duty должен быть конечным и неотрицательным")
    times, _, data = log
    duty, position = CAMS[bank]
    extra = [CAMS[3-bank][1], RPM, VOLTAGE, "Engine Oil Pressure [804]", "Engine Oil Temp [805]", SYNC]
    result = events(log, duty, "gt", min_duty, [position] + [n for n in extra if n in data], offset, 10)
    angles, scale = data[position]
    commands, factor = data[duty]
    for pulse in result["events"]:
        start = pulse["start_index"]
        stop = start + pulse["samples"]
        baseline = pulse["channels"][position]["before"]
        peak = delay = None
        end = bisect_right(times, pulse["end_ms"]+500)
        for j in range(start, end):
            if j >= stop and round(commands[j]*factor, 8) > min_duty:
                break
            pulse["observed_until_ms"] = times[j]
            if baseline is None:
                continue
            delta = round(angles[j]*scale - baseline, 8)
            if peak is None or abs(delta) > abs(peak):
                peak = delta
            if delay is None and abs(delta) >= change_deg:
                delay = round(times[j]-times[start], 8)
        pulse.update(first_change_ms=delay, peak_delta_deg=peak)
    return result


def shifts(log, status, gear, idle, channels, offset):
    if offset < 0:
        raise ValueError("offset должен быть неотрицательным")
    if status == gear:
        raise ValueError("Укажи разные каналы статуса и передачи")
    result = events(log, status, "ne", idle, [gear, *channels], max(0, offset-1), 11 if offset else 10)
    page = result["events"]
    previous = page.pop(0)["end_ms"] if offset and page else None
    for shift in page:
        values = shift["channels"][gear]
        shift.update(from_gear=values["before"], to_gear=values["after"],
                     pause_ms=None if previous is None else round(shift["start_ms"]-previous, 8))
        previous = shift["end_ms"]
    return result


def plot(log, names, start_ms, end_ms):
    times, clock, channels = log
    if end_ms is None:
        end_ms = times[-1]
    if not 1 <= len(names) <= 6 or not 0 <= start_ms < end_ms <= times[-1]:
        raise ValueError("Укажи 1–6 каналов и интервал внутри записи")
    first = bisect_left(times, start_ms)
    last = bisect_right(times, end_ms) - 1
    if last <= first:
        raise ValueError("В интервале меньше двух отсчётов")
    img = Image.new("RGB", (1100, 55+180*len(names)), "white")
    draw = ImageDraw.Draw(img)
    draw.text((15, 8), f"Time (ms)   /   {clock}", fill="#334155", font_size=16)
    for row, name in enumerate(names):
        if name not in channels:
            raise ValueError(f"Нет канала {name}")
        raw, scale = channels[name]
        part = raw[first:last+1]
        lo, hi = sorted((min(part)*scale, max(part)*scale))
        top = 56+180*row
        draw.text((80, top-24), name, fill="#0f172a", font_size=16)
        for j in range(6):
            x = 80+196*j
            draw.line((x, top, x, top+112), fill="#dbe4ed")
            draw.text((x, top+118), f"{start_ms+(end_ms-start_ms)*j/5:.2f}", anchor="mt", fill="#475569", font_size=13)
        for j in range(3):
            y = top+56*j
            draw.line((80, y, 1060, y), fill="#dbe4ed")
            draw.text((73, y), f"{hi-(hi-lo)*j/2:.5g}", anchor="rm", fill="#475569", font_size=13)
        # Preserve brief peaks even when many samples share one pixel.
        prev = None
        for i, value in enumerate(part, first):
            x = 80+round(980*(times[i]-start_ms)/(end_ms-start_ms))
            y = top+(round(112*(hi-value*scale)/(hi-lo)) if hi != lo else 56)
            if prev != (x, y):
                draw.line((prev or (x, y), (x, y)), fill="#0369a1", width=2)
                prev = (x, y)
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
