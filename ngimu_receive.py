#!/usr/bin/env python3
"""
Real-time vibration frequency measurement with an x-io NGIMU over UDP/OSC.
 
The NGIMU sends OSC bundles over Wi-Fi UDP. The "/sensors" message contains
10 floats:
    gyro X, Y, Z (deg/s) | accel X, Y, Z (g) | mag X, Y, Z (uT) | baro (hPa)
This script takes accel Z (index 5), uses the OSC bundle timetags for timing
(Wi-Fi arrival times jitter too much), resamples onto a uniform grid, and
estimates the dominant frequency with a windowed, zero-padded FFT plus
parabolic peak interpolation.
 
Requirements: Python 3.8+, numpy  (matplotlib only for --plot)
 
Usage examples:
    python ngimu_vibration_freq.py                       # listen on port 8001
    python ngimu_vibration_freq.py --port 8000 --plot
    python ngimu_vibration_freq.py --ngimu-ip 192.168.1.1 --set-rate 400
    python ngimu_vibration_freq.py --log calib.csv
    python ngimu_vibration_freq.py --simulate 37.5 --plot  # test without device
 
IMPORTANT: the measurable frequency is limited to < sensors_rate / 2 (Nyquist).
Set the "/sensors" send rate high enough (e.g. 400 Hz) for your vibrator.
Check the ports / IP in the NGIMU user manual or NGIMU GUI settings
(Wi-Fi > Send port / Receive port).
"""
 
import argparse
import collections
import math
import socket
import struct
import sys
import threading
import time
 
import numpy as np
 
# --------------------------------------------------------------------------
# Minimal OSC decoder/encoder (no external dependency)
# --------------------------------------------------------------------------
 
NTP_EPOCH_OFFSET = 2208988800  # seconds 1900 -> 1970
 
 
def _read_string(data, i):
    end = data.index(b"\0", i)
    s = data[i:end].decode("ascii", errors="replace")
    i = (end + 4) & ~3  # string + null, padded to 4 bytes
    return s, i
 
 
def _read_blob(data, i):
    (n,) = struct.unpack(">i", data[i:i + 4])
    i += 4
    blob = data[i:i + n]
    i += (n + 3) & ~3
    return blob, i
 
 
def parse_osc_message(data):
    """Return (address, [args])."""
    address, i = _read_string(data, 0)
    if i >= len(data):
        return address, []
    typetags, i = _read_string(data, i)
    args = []
    for t in typetags[1:]:
        if t == "f":
            args.append(struct.unpack(">f", data[i:i + 4])[0]); i += 4
        elif t == "i":
            args.append(struct.unpack(">i", data[i:i + 4])[0]); i += 4
        elif t == "d":
            args.append(struct.unpack(">d", data[i:i + 8])[0]); i += 8
        elif t == "h":
            args.append(struct.unpack(">q", data[i:i + 8])[0]); i += 8
        elif t == "t":
            args.append(struct.unpack(">Q", data[i:i + 8])[0]); i += 8
        elif t == "s":
            s, i = _read_string(data, i); args.append(s)
        elif t == "b":
            b, i = _read_blob(data, i); args.append(b)
        elif t == "T":
            args.append(True)
        elif t == "F":
            args.append(False)
        elif t in "NI":
            args.append(None)
        else:
            break  # unknown tag: stop parsing this message
    return address, args
 
 
def iter_osc_packet(data, timetag=None):
    """Yield (timestamp_seconds_or_None, address, args) for every message,
    recursing into bundles. Timestamp comes from the enclosing bundle."""
    if data.startswith(b"#bundle\0"):
        (tt,) = struct.unpack(">Q", data[8:16])
        ts = None if tt == 1 else (tt >> 32) + (tt & 0xFFFFFFFF) / 2**32
        i = 16
        while i + 4 <= len(data):
            (size,) = struct.unpack(">i", data[i:i + 4])
            i += 4
            yield from iter_osc_packet(data[i:i + size], ts)
            i += size
    elif data[:1] == b"/":
        address, args = parse_osc_message(data)
        yield timetag, address, args
 
 
def _pad_string(s):
    b = s.encode("ascii") + b"\0"
    return b + b"\0" * (-len(b) % 4)
 
 
def build_osc_message(address, *args):
    tags, payload = ",", b""
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            tags += "i"; payload += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"; payload += struct.pack(">f", a)
        elif isinstance(a, str):
            tags += "s"; payload += _pad_string(a)
        else:
            raise TypeError(f"unsupported OSC arg {a!r}")
    return _pad_string(address) + _pad_string(tags) + payload
 
 
def build_osc_bundle(timestamp, messages):
    sec = int(timestamp) + NTP_EPOCH_OFFSET
    frac = int((timestamp % 1) * 2**32)
    out = b"#bundle\0" + struct.pack(">Q", (sec << 32) | frac)
    for m in messages:
        out += struct.pack(">i", len(m)) + m
    return out
 
 
# --------------------------------------------------------------------------
# UDP receiver thread
# --------------------------------------------------------------------------
 
class NGIMUReceiver(threading.Thread):
    ACCEL_Z_INDEX = 5  # in /sensors
 
    def __init__(self, port, buffer_seconds=30.0, max_rate=2000):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        self.sock.bind(("", port))
        self.sock.settimeout(0.5)
        self.lock = threading.Lock()
        self.buf = collections.deque(maxlen=int(buffer_seconds * max_rate))
        self.packets = 0
        self.last_sender = None
        self.running = True
        self._t0 = None
 
    def run(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            self.last_sender = addr[0]
            arrival = time.monotonic()
            try:
                for ts, address, args in iter_osc_packet(data):
                    if address == "/sensors" and len(args) >= 6:
                        t = ts if ts is not None else arrival
                        if self._t0 is None:
                            self._t0 = t
                        with self.lock:
                            self.buf.append((t - self._t0, float(args[self.ACCEL_Z_INDEX])))
                            self.packets += 1
            except (ValueError, struct.error, IndexError):
                continue  # malformed packet
 
    def snapshot(self, seconds):
        with self.lock:
            if not self.buf:
                return np.empty(0), np.empty(0)
            arr = np.array(self.buf)
        t, z = arr[:, 0], arr[:, 1]
        keep = t >= t[-1] - seconds
        return t[keep], z[keep]
 
    def stop(self):
        self.running = False
        self.sock.close()
 
 
# --------------------------------------------------------------------------
# Frequency estimation
# --------------------------------------------------------------------------
 
def estimate_frequency(t, x, fmin=1.0, fmax=None, zero_pad=8):
    """Dominant frequency of x(t). Returns dict or None."""
    if len(t) < 32:
        return None
    # sort / dedupe timestamps (UDP can reorder)
    order = np.argsort(t)
    t, x = t[order], x[order]
    t, idx = np.unique(t, return_index=True)
    x = x[idx]
    dt = np.median(np.diff(t))
    if not np.isfinite(dt) or dt <= 0:
        return None
    fs = 1.0 / dt
    # uniform resampling (handles dropped packets)
    tu = np.arange(t[0], t[-1], dt)
    xu = np.interp(tu, t, x)
    xu = xu - xu.mean()                       # remove gravity / offset (1 g)
    n = len(xu)
    win = np.hanning(n)
    nfft = 1 << int(math.ceil(math.log2(n * zero_pad)))
    spec = np.abs(np.fft.rfft(xu * win, nfft))
    freqs = np.fft.rfftfreq(nfft, dt)
    fmax = min(fmax or fs / 2, fs / 2)
    band = (freqs >= fmin) & (freqs <= fmax)
    if not band.any():
        return None
    k = np.flatnonzero(band)[np.argmax(spec[band])]
    # parabolic interpolation on log magnitude
    if 0 < k < len(spec) - 1:
        a, b, c = np.log(spec[k - 1:k + 2] + 1e-20)
        denom = a - 2 * b + c
        delta = 0.5 * (a - c) / denom if denom != 0 else 0.0
    else:
        delta = 0.0
    f_peak = (k + delta) * (freqs[1] - freqs[0])
    amp_g = 2 * spec[k] / win.sum()            # peak acceleration amplitude (g)
    noise = np.median(spec[band]) + 1e-20
    return {
        "freq_hz": f_peak,
        "amp_g": amp_g,
        "rms_g": float(np.std(xu)),
        "fs_hz": fs,
        "snr_db": 20 * math.log10(spec[k] / noise),
        "window_s": n * dt,
        "freqs": freqs,
        "spec": spec / win.sum() * 2,
        "band": (fmin, fmax),
    }
 
 
# --------------------------------------------------------------------------
# Optional: configure the NGIMU, simulate a device
# --------------------------------------------------------------------------
 
def send_command(ip, port, address, *args):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(build_osc_message(address, *args), (ip, port))
    s.close()
 
 
def simulator(freq, port, rate=400.0, amp=0.5, noise=0.02):
    """Fake NGIMU sending /sensors bundles to localhost, with jitter."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t0 = time.time()
    n = 0
    while True:
        t = t0 + n / rate
        az = 1.0 + amp * math.sin(2 * math.pi * freq * (t - t0)) + np.random.normal(0, noise)
        msg = build_osc_message("/sensors", *[0.0] * 5, float(az), *[0.0] * 4)
        if np.random.rand() > 0.02:  # 2 % packet loss
            s.sendto(build_osc_bundle(t, [msg]), ("127.0.0.1", port))
        n += 1
        sleep = t0 + n / rate - time.time()
        if sleep > 0:
            time.sleep(sleep)
 
 
# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
 
def main():
    p = argparse.ArgumentParser(description="NGIMU real-time Z-axis vibration frequency")
    p.add_argument("--port", type=int, default=8005,
                   help="UDP port the NGIMU sends to (NGIMU 'send port'). Default 8005")
    p.add_argument("--window", type=float, default=2.0,
                   help="analysis window in seconds (longer = finer resolution, slower response)")
    p.add_argument("--update", type=float, default=0.25, help="display update period (s)")
    p.add_argument("--fmin", type=float, default=2.0, help="ignore frequencies below (Hz)")
    p.add_argument("--fmax", type=float, default=None, help="ignore frequencies above (Hz)")
    p.add_argument("--ngimu-ip", default="192.168.2.101", help="NGIMU IP, needed for --set-rate")
    p.add_argument("--ngimu-port", type=int, default=9000, help="NGIMU receive port (default 9000)")
    p.add_argument("--set-rate", type=float, default=100,
                   help="send /rate/sensors <Hz> to the NGIMU at startup (e.g. 400)")
    p.add_argument("--log", default=None, help="CSV file to log time, freq, amplitude")
    p.add_argument("--plot", action="store_true", help="live plot (needs matplotlib)")
    p.add_argument("--simulate", type=float, default=None, metavar="HZ",
                   help="run a fake NGIMU on localhost vibrating at HZ (for testing)")
    args = p.parse_args()
 
    rx = NGIMUReceiver(args.port)
    rx.start()
    print(f"Listening for NGIMU OSC on UDP port {args.port} ...")
 
    if args.simulate:
        threading.Thread(target=simulator, args=(args.simulate, args.port), daemon=True).start()
        print(f"Simulator running at {args.simulate} Hz")
 
    if args.set_rate:
        if not args.ngimu_ip:
            print("--set-rate needs --ngimu-ip", file=sys.stderr)
        else:
            send_command(args.ngimu_ip, args.ngimu_port, "/rate/sensors", float(args.set_rate))
            print(f"Sent /rate/sensors {args.set_rate} to {args.ngimu_ip}:{args.ngimu_port}")
 
    logf = None
    if args.log:
        logf = open(args.log, "a", buffering=1)
        if logf.tell() == 0:
            logf.write("unix_time,freq_hz,amp_g,rms_g,snr_db,fs_hz\n")
 
    def compute():
        t, z = rx.snapshot(args.window)
        r = estimate_frequency(t, z, args.fmin, args.fmax)
        if r and logf:
            logf.write(f"{time.time():.3f},{r['freq_hz']:.4f},{r['amp_g']:.5f},"
                       f"{r['rms_g']:.5f},{r['snr_db']:.1f},{r['fs_hz']:.1f}\n")
        return t, z, r
 
    def status_line(r):
        if r is None:
            return f"waiting for data... packets={rx.packets}"
        warn = "  <-- near Nyquist, raise /rate/sensors!" if r["freq_hz"] > 0.45 * r["fs_hz"] else ""
        return (f"f = {r['freq_hz']:8.3f} Hz | amp = {r['amp_g']:.4f} g | "
                f"SNR = {r['snr_db']:5.1f} dB | fs = {r['fs_hz']:6.1f} Hz | "
                f"win = {r['window_s']:.2f} s{warn}")
 
    try:
        if args.plot:
            import matplotlib.pyplot as plt
            from matplotlib.animation import FuncAnimation
 
            fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6))
            (l_sig,) = ax1.plot([], [], lw=0.8)
            ax1.set_xlabel("Time (s)"); ax1.set_ylabel("Accel Z (g)")
            (l_spec,) = ax2.plot([], [], lw=0.8)
            v_peak = ax2.axvline(0, color="r", ls="--")
            ax2.set_xlabel("Frequency (Hz)"); ax2.set_ylabel("Amplitude (g)")
            title = fig.suptitle("")
            fig.tight_layout()
 
            def update(_):
                t, z, r = compute()
                if len(t):
                    l_sig.set_data(t, z)
                    ax1.set_xlim(t[0], max(t[-1], t[0] + 1e-3))
                    ax1.set_ylim(z.min() - 0.05, z.max() + 0.05)
                if r:
                    l_spec.set_data(r["freqs"], r["spec"])
                    ax2.set_xlim(0, r["fs_hz"] / 2)
                    ax2.set_ylim(0, r["spec"].max() * 1.1 + 1e-9)
                    v_peak.set_xdata([r["freq_hz"]] * 2)
                title.set_text(status_line(r))
                return l_sig, l_spec, v_peak, title
 
            _anim = FuncAnimation(fig, update, interval=int(args.update * 1000),
                                  cache_frame_data=False)
            plt.show()
        else:
            while True:
                _, _, r = compute()
                print("\r" + status_line(r) + " " * 5, end="", flush=True)
                time.sleep(args.update)
    except KeyboardInterrupt:
        pass
    finally:
        rx.stop()
        if logf:
            logf.close()
        print()
 
 
if __name__ == "__main__":
    main()
 