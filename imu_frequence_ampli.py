#!/usr/bin/env python3
"""
Real-time vibration frequency AND displacement amplitude measurement with an
x-io NGIMU over UDP/OSC.

The NGIMU sends OSC bundles over Wi-Fi UDP. The "/sensors" message contains
10 floats:
    gyro X, Y, Z (deg/s) | accel X, Y, Z (g) | mag X, Y, Z (uT) | baro (hPa)

This script:
  * uses the OSC bundle timetags for timing (Wi-Fi arrival times jitter too much)
  * estimates the dominant frequency with a windowed, zero-padded FFT plus
    parabolic peak interpolation
  * estimates the acceleration amplitude with a least-squares sine fit at that
    frequency (on the raw, non-interpolated samples -> no attenuation from
    resampling or dropped packets)
  * converts it to displacement for a sinusoid:
        x(t) = X sin(wt)  ->  a(t) = -X w^2 sin(wt)  ->  X = A / (2*pi*f)^2
  * warns when the accelerometer saturates (NGIMU range: +/-16 g by default)

Requirements: Python 3.8+, numpy  (matplotlib only for --plot)

Usage examples:
    python ngimu_vibration_freq.py --set-rate 400
    python ngimu_vibration_freq.py --set-rate 400 --axis pca --plot
    python ngimu_vibration_freq.py --target-mm 1.0 --log essai.csv
    python ngimu_vibration_freq.py --simulate 90 --sim-amp-mm 0.3 --plot   # test without device

IMPORTANT:
  * measurable frequency < sensors_rate / 2 (Nyquist): use >= 400 Hz for 90 Hz.
  * displacement 1 mm peak at 90 Hz = 32.6 g peak acceleration, which is ABOVE
    the +/-16 g accelerometer range: the signal will clip and the amplitude
    will be underestimated. Max measurable at 90 Hz is ~0.49 mm peak.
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

G = 9.80665  # m/s^2 per g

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
    ACCEL_INDEX = slice(3, 6)  # accel X, Y, Z in /sensors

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
        # each entry: (t, ax, ay, az)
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
                        ax, ay, az = (float(v) for v in args[self.ACCEL_INDEX])
                        with self.lock:
                            self.buf.append((t - self._t0, ax, ay, az))
                            self.packets += 1
            except (ValueError, struct.error, IndexError):
                continue  # malformed packet

    def snapshot(self, seconds):
        """Return t (N,) and acc (N, 3) in g for the last `seconds`."""
        with self.lock:
            if not self.buf:
                return np.empty(0), np.empty((0, 3))
            arr = np.array(self.buf)
        t, acc = arr[:, 0], arr[:, 1:4]
        keep = t >= t[-1] - seconds
        return t[keep], acc[keep]

    def stop(self):
        self.running = False
        self.sock.close()


# --------------------------------------------------------------------------
# Signal processing
# --------------------------------------------------------------------------

def clean_timestamps(t, x):
    """Sort and dedupe timestamps (UDP can reorder / duplicate)."""
    order = np.argsort(t)
    t, x = t[order], x[order]
    t, idx = np.unique(t, return_index=True)
    return t, x[idx]


def select_axis(acc, axis):
    """Pick the vibration signal from the 3-axis accel (g).
    axis = 'x' | 'y' | 'z' | 'pca'. 'pca' projects on the direction of
    largest variance = actual vibration direction, whatever the IMU orientation."""
    if axis in "xyz":
        return acc[:, "xyz".index(axis)], None
    centered = acc - acc.mean(axis=0)
    w, v = np.linalg.eigh(np.cov(centered.T))
    direction = v[:, np.argmax(w)]
    return centered @ direction, direction


def estimate_frequency(t, x, fmin=1.0, fmax=None, zero_pad=8):
    """Dominant frequency of x(t). Returns dict or None."""
    if len(t) < 32:
        return None
    t, x = clean_timestamps(t, x)
    dt = np.median(np.diff(t))
    if not np.isfinite(dt) or dt <= 0:
        return None
    fs = 1.0 / dt
    # uniform resampling (handles dropped packets) -- used for FFT only
    tu = np.arange(t[0], t[-1], dt)
    xu = np.interp(tu, t, x)
    xu = xu - xu.mean()                       # remove gravity / offset
    n = len(xu)
    if n < 32:
        return None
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
    noise = np.median(spec[band]) + 1e-20
    return {
        "freq_hz": f_peak,
        "amp_fft_g": 2 * spec[k] / win.sum(),
        "fs_hz": fs,
        "snr_db": 20 * math.log10(spec[k] / noise),
        "window_s": n * dt,
        "freqs": freqs,
        "spec": spec / win.sum() * 2,
        "band": (fmin, fmax),
    }


def fit_sine(t, x, f, n_harm=3):
    """Least-squares fit of x(t) = c + sum_h [a_h cos(h w t) + b_h sin(h w t)]
    on the raw samples. Returns (fundamental amplitude, THD %, residual rms, fit)."""
    t, x = clean_timestamps(t, x)
    tc = t - t.mean()
    w = 2 * math.pi * f
    cols = [np.ones_like(tc)]
    for h in range(1, n_harm + 1):
        cols += [np.cos(h * w * tc), np.sin(h * w * tc)]
    M = np.column_stack(cols)
    coef, *_ = np.linalg.lstsq(M, x, rcond=None)
    amps = np.hypot(coef[1::2], coef[2::2])          # per harmonic
    a1 = amps[0]
    thd = 100 * math.sqrt(np.sum(amps[1:] ** 2)) / a1 if a1 > 0 else float("nan")
    resid = x - M @ coef
    return a1, thd, float(np.std(resid)), (t, M @ coef)


def accel_to_displacement_mm(amp_g, f_hz):
    """Peak displacement (mm) of a sinusoid with peak acceleration amp_g at f_hz."""
    w = 2 * math.pi * f_hz
    return amp_g * G / w**2 * 1000.0


def analyse(t, acc, args):
    """Full analysis: frequency, acceleration and displacement amplitude."""
    if len(t) < 32:
        return None
    x, direction = select_axis(acc, args.axis)
    r = estimate_frequency(t, x, args.fmin, args.fmax)
    if r is None:
        return None
    amp_g, thd, resid, fit = fit_sine(t, x, r["freq_hz"])
    disp_mm = accel_to_displacement_mm(amp_g, r["freq_hz"])
    # saturation: any raw sample close to the accelerometer full scale
    sat_frac = float(np.mean(np.any(np.abs(acc) >= 0.97 * args.accel_range, axis=1)))
    r.update({
        "amp_g": amp_g,
        "thd_pct": thd,
        "resid_g": resid,
        "disp_peak_mm": disp_mm,
        "disp_pp_mm": 2 * disp_mm,
        "sat_frac": sat_frac,
        "direction": direction,
        "signal": x,
        "fit": fit,
    })
    return r


# --------------------------------------------------------------------------
# Optional: configure the NGIMU, simulate a device
# --------------------------------------------------------------------------

def send_command(ip, port, address, *args):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(build_osc_message(address, *args), (ip, port))
    s.close()


def simulator(freq, port, rate=400.0, amp_mm=0.3, noise=0.05, accel_range=16.0):
    """Fake NGIMU sending /sensors bundles to localhost, with packet loss,
    a tilted vibration axis and accelerometer clipping."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    amp_g = amp_mm / 1000.0 * (2 * math.pi * freq) ** 2 / G
    tilt = np.array([0.3, 0.0, 0.954])               # ~17 deg off Z
    tilt /= np.linalg.norm(tilt)
    t0 = time.time()
    n = 0
    while True:
        t = t0 + n / rate
        vib = amp_g * math.sin(2 * math.pi * freq * (t - t0))
        a = np.array([0.0, 0.0, 1.0]) + vib * tilt + np.random.normal(0, noise, 3)
        a = np.clip(a, -accel_range, accel_range)
        msg = build_osc_message("/sensors", *[0.0] * 3, *map(float, a), *[0.0] * 4)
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
    p = argparse.ArgumentParser(description="NGIMU real-time vibration frequency & amplitude")
    p.add_argument("--port", type=int, default=8005,
                   help="UDP port the NGIMU sends to (NGIMU 'send port'). Default 8005")
    p.add_argument("--window", type=float, default=2.0,
                   help="analysis window in seconds (longer = finer resolution, slower response)")
    p.add_argument("--update", type=float, default=0.25, help="display update period (s)")
    p.add_argument("--fmin", type=float, default=2.0, help="ignore frequencies below (Hz)")
    p.add_argument("--fmax", type=float, default=None, help="ignore frequencies above (Hz)")
    p.add_argument("--axis", choices=["x", "y", "z", "pca"], default="z",
                   help="accel axis to analyse; 'pca' = auto-detect vibration direction")
    p.add_argument("--accel-range", type=float, default=16.0,
                   help="accelerometer full scale in g, for saturation warning (default 16)")
    p.add_argument("--target-mm", type=float, default=1.0,
                   help="target displacement amplitude in mm (default 1.0)")
    p.add_argument("--target-pp", action="store_true",
                   help="target is peak-to-peak (default: peak, i.e. x = A sin(wt))")
    p.add_argument("--ngimu-ip", default="192.168.2.101", help="NGIMU IP, needed for --set-rate")
    p.add_argument("--ngimu-port", type=int, default=9000, help="NGIMU receive port (default 9000)")
    p.add_argument("--set-rate", type=float, default=400,
                   help="send /rate/sensors <Hz> to the NGIMU at startup (0 = don't send)")
    p.add_argument("--log", default=None, help="CSV file to log results")
    p.add_argument("--plot", action="store_true", help="live plot (needs matplotlib)")
    p.add_argument("--simulate", type=float, default=None, metavar="HZ",
                   help="run a fake NGIMU on localhost vibrating at HZ (for testing)")
    p.add_argument("--sim-amp-mm", type=float, default=0.3,
                   help="simulated displacement amplitude, peak, mm")
    args = p.parse_args()

    rx = NGIMUReceiver(args.port)
    rx.start()
    print(f"Listening for NGIMU OSC on UDP port {args.port} ...")

    if args.simulate:
        threading.Thread(target=simulator,
                         kwargs=dict(freq=args.simulate, port=args.port,
                                     amp_mm=args.sim_amp_mm, accel_range=args.accel_range),
                         daemon=True).start()
        print(f"Simulator running at {args.simulate} Hz, {args.sim_amp_mm} mm peak")
        args.set_rate = 0

    if args.set_rate:
        send_command(args.ngimu_ip, args.ngimu_port, "/rate/sensors", float(args.set_rate))
        print(f"Sent /rate/sensors {args.set_rate} to {args.ngimu_ip}:{args.ngimu_port}")

    # info: acceleration needed for the target
    tgt_peak = args.target_mm / 2 if args.target_pp else args.target_mm
    print(f"Target: {args.target_mm} mm {'peak-to-peak' if args.target_pp else 'peak'} "
          f"(= {tgt_peak:.3f} mm peak)")

    logf = None
    if args.log:
        logf = open(args.log, "a", buffering=1)
        if logf.tell() == 0:
            logf.write("unix_time,freq_hz,amp_g,disp_peak_mm,disp_pp_mm,thd_pct,"
                       "sat_pct,snr_db,fs_hz\n")

    def compute():
        t, acc = rx.snapshot(args.window)
        r = analyse(t, acc, args)
        if r and logf:
            logf.write(f"{time.time():.3f},{r['freq_hz']:.4f},{r['amp_g']:.5f},"
                       f"{r['disp_peak_mm']:.5f},{r['disp_pp_mm']:.5f},{r['thd_pct']:.2f},"
                       f"{100 * r['sat_frac']:.2f},{r['snr_db']:.1f},{r['fs_hz']:.1f}\n")
        return t, r

    def status_line(r):
        if r is None:
            return f"waiting for data... packets={rx.packets}"
        warns = []
        if r["freq_hz"] > 0.45 * r["fs_hz"]:
            warns.append("near Nyquist, raise /rate/sensors!")
        if r["sat_frac"] > 0.001:
            warns.append(f"SATURATION {100 * r['sat_frac']:.0f}% samples -> amplitude underestimated!")
        err = 100 * (r["disp_peak_mm"] - tgt_peak) / tgt_peak
        warn = ("  <-- " + " | ".join(warns)) if warns else ""
        return (f"f = {r['freq_hz']:7.2f} Hz | A = {r['amp_g']:6.2f} g | "
                f"X = {r['disp_peak_mm']:.3f} mm pk ({r['disp_pp_mm']:.3f} pp) | "
                f"vs target {err:+5.1f}% | THD {r['thd_pct']:4.1f}% | "
                f"SNR {r['snr_db']:4.0f} dB | fs {r['fs_hz']:5.0f} Hz{warn}")

    try:
        if args.plot:
            import matplotlib.pyplot as plt
            from matplotlib.animation import FuncAnimation

            fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 6.5))
            (l_sig,) = ax1.plot([], [], ".", ms=2, label="mesure")
            (l_fit,) = ax1.plot([], [], lw=0.8, label="fit sinus")
            ax1.set_xlabel("Time (s)"); ax1.set_ylabel(f"Accel {args.axis} (g, centred)")
            ax1.legend(loc="upper right")
            (l_spec,) = ax2.plot([], [], lw=0.8)
            v_peak = ax2.axvline(0, color="r", ls="--")
            ax2.set_xlabel("Frequency (Hz)"); ax2.set_ylabel("Amplitude (g)")
            title = fig.suptitle("", fontsize=9)
            fig.tight_layout(rect=(0, 0, 1, 0.95))

            def update(_):
                t, r = compute()
                if r:
                    ts, xs = clean_timestamps(t, r["signal"])
                    tf, xf = r["fit"]
                    xm = xf.mean()
                    l_sig.set_data(ts, xs - xm)
                    l_fit.set_data(tf, xf - xm)
                    # zoom on the last ~10 periods so the sine is visible
                    span = min(10 / max(r["freq_hz"], 1e-3), ts[-1] - ts[0])
                    ax1.set_xlim(ts[-1] - span, ts[-1])
                    lim = max(np.abs(xs - xm).max(), 1e-3) * 1.1
                    ax1.set_ylim(-lim, lim)
                    l_spec.set_data(r["freqs"], r["spec"])
                    ax2.set_xlim(0, r["fs_hz"] / 2)
                    ax2.set_ylim(0, r["spec"].max() * 1.1 + 1e-9)
                    v_peak.set_xdata([r["freq_hz"]] * 2)
                title.set_text(status_line(r))
                return l_sig, l_fit, l_spec, v_peak, title

            _anim = FuncAnimation(fig, update, interval=int(args.update * 1000),
                                  cache_frame_data=False)
            plt.show()
        else:
            while True:
                _, r = compute()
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
