# Video pacing for TVs on 100 Mbit/s Ethernet

This branch is [Apollo](https://github.com/ClassicOldSong/Apollo) v0.4.6 with optional per-client video pacing and Windows build scripts.

## The problem

An Android TV connected through its built-in 100 Mbit/s port stuttered at 1080p 20 Mbit/s, showed "slow connection" or dropped the stream after 10 s, and could not connect at all at 35 Mbit/s. The same TV was smooth through a USB Gigabit adapter, and its speed test showed 93 Mbit/s.

Apollo sends each video frame in batches of up to 64 KB at about 80% of 1 Gbit/s. The switch port that feeds the TV runs at 100 Mbit/s and could not absorb those bursts. See also [Ethernet connection instability](https://github.com/mariotaku/moonlight-tv/wiki/Ethernet-Connection-Instability).

Other ways around it:

- Setting the PC's network card to 100 Mbit/s should help, but slows down the whole PC.
- A Windows QoS throttle (`New-NetQosPolicy`) made it worse: Windows released the queued packets in bursts of up to ~190 KB per millisecond.

## What changed

Three new settings in `sunshine.conf` ([reference](../../docs/configuration.md#pacing_max_bitrate_kbps)):

```ini
pacing_max_bitrate_kbps = 80000
video_max_batch_size_kb = 16
pacing_client_ips = [192.168.1.50]
```

- Only the listed clients are paced, and other clients are sent to as before. An empty list applies the settings to every client.
- Paced clients get exact per-packet timing. The original whole-packets-per-millisecond math would turn 90 Mbit/s into 79 (with 1392-byte packets).
- Their video is sent from a separate thread, so the pauses don't delay other clients.
- A pacer that falls behind shifts its schedule instead of catching up with a burst.
- Without these settings Apollo behaves as before.

The first two settings are modelled on [ClassicOldSong/Apollo#1594](https://github.com/ClassicOldSong/Apollo/pull/1594), which was not merged.

Clients are matched by IP address, so reserve a fixed address for the TV in your router.

## Results

Host: Ryzen 5 5600X, Radeon RX 6600 (`hevc_amf`), 1 Gbit/s. Client: TCL 75P755 (Android TV, Artemis) on its built-in 100 Mbit/s port. 1080p.

Bytes leaving the PC within 1 ms, measured with `pktmon`:

| Client | Most in 1 ms |
|---|---|
| Default pacing (unchanged from stock Apollo) | up to 81 KB |
| TV with the settings above, 20 and 50 Mbit/s | 99.9% of the time at most 16 KB, never more than 25 KB |

On the TV:

| Stream | Result |
|---|---|
| 20 Mbit/s, YouTube video | smooth, no warnings |
| 30 Mbit/s, synthetic stress video | 0% of frames dropped |
| 50 Mbit/s, synthetic stress video | about 5% of frames dropped |

At 50 Mbit/s the PC still sent every frame on time, so the frames were lost further down: at the switch port or in the TV.

## Build on Windows

1. Install [MSYS2](https://www.msys2.org), [Git](https://git-scm.com) and, for measuring, Python 3. In an "MSYS2 UCRT64" shell:

   ```bash
   pacman -Syu
   p=mingw-w64-ucrt-x86_64
   pacman -S --needed git $p-toolchain $p-cmake $p-ninja $p-cppwinrt $p-curl-winssl $p-MinHook \
     $p-miniupnpc $p-nodejs $p-nsis $p-libvpl $p-opus $p-nlohmann-json
   ```

2. In PowerShell, clone into a path without spaces and build:

   ```powershell
   git -c core.autocrlf=false clone --recurse-submodules --branch tv-pacing https://github.com/eldarku/Apollo.git
   .\Apollo\scripts\tv-pacing\build.ps1
   ```

   The result is `Apollo\build\sunshine.exe`.

The script deals with changes in MSYS2 since Apollo 0.4.6 was released (as of December 2026):

- MSYS2 ships OpenSSL 4, so the script builds against OpenSSL 3.6.2 from the pacman cache or repo.msys2.org (SHA256 checked).
- CMake 4.5 rejects a `source_group()` call in Boost 1.88. `cmake-compat.cmake` turns IDE source groups off.
- Newer mingw-w64 headers declare `HSYNTHETICPOINTERDEVICE` themselves. This is fixed in `src/platform/windows/input.cpp`.

## Install

This replaces only `sunshine.exe` of an installed Apollo 0.4.6. Settings and paired clients are kept.

1. Add the settings above, with your TV's address, to `C:\Program Files\Apollo\config\sunshine.conf`.
2. In an elevated PowerShell, from the directory that contains the clone:

   ```powershell
   $dir = 'C:\Program Files\Apollo'
   Stop-Service ApolloService
   Copy-Item "$dir\sunshine.exe" "$dir\sunshine.exe.official-0.4.6"
   Copy-Item .\Apollo\build\sunshine.exe "$dir\sunshine.exe" -Force
   Start-Service ApolloService
   ```

`sunshine.log` then shows `Video pacing for [...]` when the TV connects. Updating or reinstalling Apollo overwrites `sunshine.exe`.

To roll back (the official build ignores the new settings):

```powershell
Stop-Service ApolloService
Copy-Item "C:\Program Files\Apollo\sunshine.exe.official-0.4.6" "C:\Program Files\Apollo\sunshine.exe" -Force
Start-Service ApolloService
```

## Measure

While clients are streaming, in an elevated PowerShell:

```powershell
.\Apollo\scripts\tv-pacing\measure.ps1 -Seconds 30
```

It captures the video with `pktmon` and prints for each client:

- the most bytes sent within 1 ms;
- how much a 100 Mbit/s switch port would have to queue;
- frames the PC did not send, and the time it took to send each frame;
- the number of IDR frames. After the first one, a client usually asks for one because it lost a frame.
