#!/usr/bin/env python3
import argparse
from pathlib import Path
import matplotlib.pyplot as plt
import pandas as pd
import numpy as np

DEFAULT_FILE_FIXED    = "metrics_fixed.csv"
DEFAULT_FILE_ADAPTIVE = "metrics_adaptive.csv"
DEFAULT_OUT_DIR       = "metrics_analysis_v5"
DEFAULT_ROLLING_WIN   = 50

def load_metrics(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"[!] CSV not found: {path}")

    df = pd.read_csv(path)

    # --- 1) 컬럼 이름/alias 정규화 ---
    # C++: target_latency_ms / max_latency_ms / total_latency_ms
    # Py  : target_lat_ms    / max_lat_ms    / estimated_lat_ms
    col_rename = {}
    if "target_latency_ms" in df.columns and "target_lat_ms" not in df.columns:
        col_rename["target_latency_ms"] = "target_lat_ms"
    if "max_latency_ms" in df.columns and "max_lat_ms" not in df.columns:
        col_rename["max_latency_ms"] = "max_lat_ms"

    if col_rename:
        df = df.rename(columns=col_rename)

    if "total_latency_ms" in df.columns and "estimated_lat_ms" not in df.columns:
        df["estimated_lat_ms"] = df["total_latency_ms"]

    # --- 2) time axis 계산 (sample_rate, host_frames 지원) ---
    if "sample_rate" in df.columns:
        # C++에서 이제 sr을 넣어주면 그대로 사용
        sr = float(df["sample_rate"].iloc[0])
        df["time_sec"] = df["frame_index"] / sr
    elif "period_ms" in df.columns and "host_frames" in df.columns:
        # 혹시 host_frames도 CSV에 있다면 더 일반적인 계산
        period_ms   = float(df["period_ms"].iloc[0])
        host_frames = float(df["host_frames"].iloc[0])
        # frame_index는 "누적 프레임"이므로: time = frames / sr
        # sr = host_frames / (period_ms / 1000)
        if period_ms > 0 and host_frames > 0:
            sr = host_frames / (period_ms / 1000.0)
            df["time_sec"] = df["frame_index"] / sr
        else:
            df["time_sec"] = df["frame_index"] / 48000.0
    else:
        # 구버전 CSV 호환: 48k 가정
        df["time_sec"] = df["frame_index"] / 48000.0

    return df


def summarize(name: str, df: pd.DataFrame) -> None:
    print(f"\n===== {name} Summary =====")
    print(f"- total callbacks : {len(df)}")

    if "cb_ms" in df.columns:
        print(f"- cb_ms mean      : {df['cb_ms'].mean():.3f} ms")
        print(f"- cb_ms 99%ile    : {df['cb_ms'].quantile(0.99):.3f} ms")

    if "underrun" in df.columns:
        underruns = int(df["underrun"].sum())
        print(f"- underrun count  : {underruns}")

    if "block_size" in df.columns:
        print(f"- block_size uniq : {sorted(df['block_size'].unique())}")

    if "estimated_lat_ms" in df.columns and "target_lat_ms" in df.columns:
        target = float(df["target_lat_ms"].iloc[0])
        max_lat = float(df["max_lat_ms"].iloc[0]) if "max_lat_ms" in df.columns else target
        est = df["estimated_lat_ms"]

        within_target = (est <= target + 0.1).mean() * 100.0
        within_max    = (est <= max_lat + 0.1).mean() * 100.0

        print(f"- Latency <= target({target}ms) : {within_target:.1f}%")
        print(f"- Latency <= max   ({max_lat}ms): {within_max:.1f}%")


def plot_latency_budget(df: pd.DataFrame, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    t = df["time_sec"]
    est = df["estimated_lat_ms"]
    target = float(df["target_lat_ms"].iloc[0]) if "target_lat_ms" in df.columns else None
    max_lat = float(df["max_lat_ms"].iloc[0]) if "max_lat_ms" in df.columns else None

    plt.figure()
    plt.plot(t, est, label="Estimated total latency (ms)")
    if target is not None:
        plt.axhline(target, linestyle="--", label=f"Target ({target} ms)")
    if max_lat is not None:
        plt.axhline(max_lat, linestyle=":", label=f"Max ({max_lat} ms)")

    plt.xlabel("Time (sec)")
    plt.ylabel("Latency (ms)")
    plt.title("Latency vs Time (Adaptive)")
    plt.legend()
    plt.grid(True)

    out_path = out_dir / "latency_budget_adaptive.png"
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close()


def plot_load_vs_response(df: pd.DataFrame, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    if "cb_ms" not in df.columns or "block_size" not in df.columns:
        return

    t = df["time_sec"]
    cb = df["cb_ms"]
    bs = df["block_size"]

    # rolling mean for smoother visualization
    win = min(DEFAULT_ROLLING_WIN, len(df))
    cb_roll = cb.rolling(win, center=True, min_periods=1).mean()

    fig, ax1 = plt.subplots()

    ax1.plot(t, cb_roll, label=f"cb_ms (rolling {win})")
    ax1.set_xlabel("Time (sec)")
    ax1.set_ylabel("Callback time (ms)")
    ax1.grid(True)

    ax2 = ax1.twinx()
    ax2.step(t, bs, where="post", label="block_size", alpha=0.7)
    ax2.set_ylabel("Block size (frames)")

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper right")

    plt.title("Callback Time & Block Size (Adaptive)")
    out_path = out_dir / "load_vs_response_adaptive.png"
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixed", default=DEFAULT_FILE_FIXED)
    parser.add_argument("--adaptive", default=DEFAULT_FILE_ADAPTIVE)
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    fixed_path = Path(args.fixed)
    adapt_path = Path(args.adaptive)
    out_dir    = Path(args.out_dir)

    try:
        df_fixed   = load_metrics(fixed_path)
        df_adapt   = load_metrics(adapt_path)
    except Exception as e:
        print(f"Error loading CSV: {e}")
        return

    summarize("Fixed", df_fixed)
    summarize("Adaptive", df_adapt)

    # Fixed 모드는 block_size가 고정이라 budget 그래프 의미가 적음 → Adaptive만 그림
    if "estimated_lat_ms" in df_adapt.columns:
        plot_latency_budget(df_adapt, out_dir)
        plot_load_vs_response(df_adapt, out_dir)

    print(f"\nDone. Check {out_dir}")

if __name__ == "__main__":
    main()
