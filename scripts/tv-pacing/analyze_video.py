"""Reports how Apollo's video left the PC, per client, from a pktmon pcapng capture.

python analyze_video.py capture.pcapng [video_port]

Needs unencrypted video (the default on a LAN). Each UDP payload is then
RTP (12 bytes) + reserved (4) + NV_VIDEO_PACKET (16) + data.
"""
import struct
import sys
from collections import defaultdict

LINE_OVERHEAD = 24  # preamble, FCS and inter-frame gap per Ethernet frame
SLOW_PORT = 100e6 / 8  # bytes per second


def read_pcapng(path):
    """Yields (seconds, captured bytes, original length) for every packet."""
    with open(path, "rb") as capture:
        data = capture.read()
    offset, order, resolutions = 0, "<", []
    while offset + 12 <= len(data):
        kind = struct.unpack_from(order + "I", data, offset)[0]
        if kind == 0x0A0D0D0A:  # section header
            order = "<" if data[offset + 8:offset + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            resolutions = []
        length = struct.unpack_from(order + "I", data, offset + 4)[0]
        body = data[offset + 8:offset + length - 4]
        if kind == 1:  # interface description; option 9 is the timestamp resolution
            position, resolution = 8, 1e-6
            while position + 4 <= len(body):
                code, size = struct.unpack_from(order + "HH", body, position)
                if code == 0:
                    break
                if code == 9:
                    value = body[position + 4]
                    resolution = 2.0 ** -(value & 0x7F) if value & 0x80 else 10.0 ** -value
                position += 4 + (size + 3) // 4 * 4
            resolutions.append(resolution)
        elif kind == 6:  # enhanced packet
            interface, high, low, captured, original = struct.unpack_from(order + "IIIII", body, 0)
            yield ((high << 32) | low) * resolutions[interface], body[20:20 + captured], original
        offset += length


def read_video(path, port):
    """Returns {client: [(time, length, RTP sequence, frame index, frame header or None)]}."""
    clients, seen = defaultdict(list), {}
    for moment, frame, length in read_pcapng(path):
        if len(frame) < 74 or frame[12:14] != b"\x08\x00" or frame[23] != 17:  # IPv4 UDP only
            continue
        udp = 14 + (frame[14] & 0x0F) * 4
        source_port, client_port = struct.unpack_from(">HH", frame, udp)
        rtp = udp + 8
        if source_port != port or len(frame) < rtp + 36:
            continue
        address = ".".join(map(str, frame[30:34]))
        sequence = struct.unpack_from(">H", frame, rtp + 2)[0]
        frame_index, flags = struct.unpack_from("<IB", frame, rtp + 20)
        fec_blocks, fec_info = struct.unpack_from("<BI", frame, rtp + 27)
        key = (address, client_port, sequence, frame_index, fec_info)
        if key in seen and moment - seen[key] < 0.005:
            continue  # the same packet seen at another network adapter component
        seen[key] = moment
        header = None
        first_of_frame = flags & 0x4 and not (fec_blocks >> 4) & 0x3 and not (fec_info >> 12) & 0x3FF
        if first_of_frame and frame[rtp + 32] == 1:
            latency_ms = struct.unpack_from("<H", frame, rtp + 33)[0] / 10
            header = (latency_ms, frame[rtp + 35] == 2)  # frame type 2 is IDR
        clients[f"{address}:{client_port}"].append((moment, length, sequence, frame_index, header))
    return clients


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def report(client, packets):
    start_time = packets[0][0]
    span = packets[-1][0] - start_time
    per_second, frames = defaultdict(int), {}
    window_start, window, windows = 0, 0, []
    backlog, previous_time, backlogs = 0.0, start_time, []
    sequence_gaps, previous_sequence = 0, None
    for number, (moment, length, sequence, frame_index, _) in enumerate(packets):
        if previous_sequence is not None:
            sequence_gaps += (sequence - previous_sequence - 1) % 65536
        previous_sequence = sequence
        per_second[int(moment - start_time)] += length + LINE_OVERHEAD
        window += length
        while moment - packets[window_start][0] > 0.001:
            window -= packets[window_start][1]
            window_start += 1
        windows.append(window)
        # What a 100 Mbit/s switch port would have to queue
        backlog = max(0.0, backlog - (moment - previous_time) * SLOW_PORT) + length + LINE_OVERHEAD
        previous_time = moment
        backlogs.append(backlog)
        size, first, _ = frames.get(frame_index, (0, moment, moment))
        frames[frame_index] = (size + length, first, moment)

    total = sum(length + LINE_OVERHEAD for _, length, *_ in packets)
    missing = max(frames) - min(frames) + 1 - len(frames)
    sizes = [size for size, _, _ in frames.values()]
    send_times = [(last - first) * 1000 for _, first, last in frames.values()]
    headers = [header for *_, header in packets if header]

    print(f"{client}: {span:.0f} s, {len(packets)} packets, {total * 8 / span / 1e6:.1f} Mbit/s average, "
          f"{max(per_second.values()) * 8 / 1e6:.1f} in the busiest second")
    print(f"  most within 1 ms: {max(windows) / 1000:.1f} KB (99.9%: {percentile(windows, .999) / 1000:.1f} KB); "
          f"a 100 Mbit/s port would queue up to {max(backlogs) / 1000:.1f} KB (99.9%: {percentile(backlogs, .999) / 1000:.1f} KB)")
    print(f"  {len(frames)} frames ({len(frames) / span:.1f}/s), {missing} not sent by the PC, {sequence_gaps} RTP gaps; "
          f"frame median {percentile(sizes, .5) / 1000:.0f} KB, max {max(sizes) / 1000:.0f} KB; "
          f"time to send a frame median {percentile(send_times, .5):.1f} ms, max {max(send_times):.1f} ms")
    if headers:
        print(f"  host latency median {percentile([latency for latency, _ in headers], .5):.1f} ms, "
              f"max {max(latency for latency, _ in headers):.1f} ms; "
              f"IDR frames: {sum(is_idr for _, is_idr in headers)} (after the first one, usually requested for a lost frame)")


def main():
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 47998
    clients = read_video(sys.argv[1], port)
    for client, packets in sorted(clients.items(), key=lambda item: -len(item[1])):
        if len(packets) >= 200:
            report(client, packets)


if __name__ == "__main__":
    main()
