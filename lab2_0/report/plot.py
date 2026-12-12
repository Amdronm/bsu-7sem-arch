"""Builds report/img/*.png and report/summary.md from results/."""

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
IMG = ROOT / "report" / "img"
IMG.mkdir(parents=True, exist_ok=True)

SURFACE, TEXT, TEXT2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
COLORS = {
    "baseline": "#257de0",
    "cache-full": "#f47230",
    "cache": "#00b894",
    "redis-stop": "#257de0",
    "redis-flush": "#f47230",
    "redis-restart": "#00b894",
}
LABELS = {
    "baseline": "Baseline (только PostgreSQL)",
    "cache-full": "Кэш на все ключи (200 MB)",
    "cache": "Урезанный кэш (11 MB, ~35% ключей)",
    "redis-stop": "Отказ Redis: docker stop",
    "redis-flush": "Отказ Redis: FLUSHALL",
    "redis-restart": "Рестарт Redis: stop + сразу start",
}
SCENARIOS = ["baseline", "cache-full", "cache", "redis-stop", "redis-flush", "redis-restart"]
CHAOS = ["redis-stop", "redis-flush", "redis-restart"]
PCTS = [("med", "p50"), ("p(90)", "p90"), ("p(95)", "p95"), ("p(99)", "p99"), ("max", "max")]

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": GRID, "axes.labelcolor": TEXT2, "text.color": TEXT,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.axisbelow": True, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 10, "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False,
    "lines.linewidth": 2,
})


def load_summary(name):
    p = RES / name / "summary.json"
    if not p.exists():
        return None
    m = json.loads(p.read_text())["metrics"]
    d = m["http_req_duration"]
    d = d.get("values", d)
    reqs = m["http_reqs"]
    reqs = reqs.get("values", reqs)
    failed = m["http_req_failed"]
    failed = failed.get("values", failed)
    return {"dur": d, "count": reqs["count"], "rps": reqs["rate"],
            "fail_rate": failed.get("value", failed.get("rate", 0.0))}


def read_csv(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def load_timeline(name):
    d = RES / name
    events = {r["event"]: float(r["ts"]) for r in read_csv(d / "events.csv")}
    t0, t1 = events["load_start"], events["load_end"]
    app = [r for r in read_csv(d / "app_stats.csv") if t0 <= float(r["ts"]) <= t1 + 1]
    t = [float(r["ts"]) - t0 for r in app]
    col = lambda k: [float(r[k]) for r in app]
    hits, misses = col("cache_hits"), col("cache_misses")
    rps = col("rps")
    hit_ratio = [100 * h / r if r else 0 for h, r in zip(hits, rps)]
    pg = [r for r in read_csv(d / "docker_stats.csv")
          if r["name"] == "lab2_0-postgres" and t0 <= float(r["ts"]) <= t1]
    ev_t, ev_rate = [], []
    rs = [r for r in read_csv(d / "redis_stats.csv") if t0 <= float(r["ts"]) <= t1] \
        if (d / "redis_stats.csv").exists() else []
    for a, b in zip(rs, rs[1:]):
        dt = float(b["ts"]) - float(a["ts"])
        ev_t.append(float(b["ts"]) - t0)
        ev_rate.append(max(0.0, (int(b["evicted_keys"]) - int(a["evicted_keys"])) / dt))
    return {
        "ev_t": ev_t, "ev_rate": ev_rate,
        "t": t, "rps": rps, "p50": col("p50_ms"), "p99": col("p99_ms"), "hit": hit_ratio,
        "db": col("db_queries"), "redis_err": col("redis_errors"), "misses": misses,
        "pg_waits": col("pg_waits"),
        "pg_t": [float(r["ts"]) - t0 for r in pg], "pg_cpu": [float(r["cpu_pct"]) for r in pg],
        "events": {k: v - t0 for k, v in events.items()},
    }


def num(v):
    return f"{v:,.0f}".replace(",", "\u202f")


def fmt_ms(v):
    return f"{v:.2f}" if v < 10 else f"{v:.1f}" if v < 100 else f"{v:.0f}"


def save(fig, name):
    fig.savefig(IMG / name, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", IMG / name)


def plot_percentiles(sums):
    names = [n for n in ("baseline", "cache-full", "cache") if sums.get(n)]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    w = 0.27
    xs = range(len(PCTS))
    for i, n in enumerate(names):
        vals = [sums[n]["dur"][k] for k, _ in PCTS]
        pos = [x + (i - (len(names) - 1) / 2) * (w + 0.02) for x in xs]
        bars = ax.bar(pos, vals, w, color=COLORS[n], label=LABELS[n], zorder=2)
        for b, v in zip(bars, vals):
            ax.annotate(fmt_ms(v), (b.get_x() + b.get_width() / 2, v), xytext=(0, 3),
                        textcoords="offset points", ha="center", fontsize=8.5, color=TEXT)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: f"{v:g}" if f"{v:g}"[0] in "25" else ""))
    ax.set_xticks(list(xs), [lbl for _, lbl in PCTS])
    ax.set_ylabel("Задержка, мс (лог. шкала)")
    ax.set_title("Перцентили задержки HTTP (k6, клиентская сторона)")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left")
    save(fig, "latency_percentiles.png")


def plot_percentile_profile(sums):
    fig, ax = plt.subplots(figsize=(9, 5))
    names = [n for n in SCENARIOS if sums.get(n)]
    palette = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
    xs = list(range(len(PCTS)))
    for n, c in zip(names, palette):
        vals = [sums[n]["dur"][k] for k, _ in PCTS]
        ax.plot(xs, vals, color=c, marker="o", markersize=6, label=LABELS[n],
                markeredgecolor=SURFACE, markeredgewidth=1.5, zorder=3)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: f"{v:g}" if f"{v:g}"[0] in "25" else ""))
    ax.set_xticks(xs, [lbl for _, lbl in PCTS])
    ax.set_ylabel("Задержка, мс (лог. шкала)")
    ax.set_title("Распределение задержек по перцентилям — все сценарии")
    ax.legend(loc="upper left", fontsize=9)
    save(fig, "latency_profile_all.png")


def plot_rps(sums):
    names = [n for n in SCENARIOS if sums.get(n)]
    fig, ax = plt.subplots(figsize=(9, 3.6))
    vals = [sums[n]["rps"] for n in names]
    y = list(range(len(names)))[::-1]
    ax.barh(y, vals, 0.6, color="#257de0", zorder=2)
    for yi, v in zip(y, vals):
        ax.annotate(num(v), (v, yi), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=9)
    ax.set_yticks(y, [LABELS[n] for n in names])
    ax.set_xlabel("Средний RPS за тест (k6, вкл. разгон)")
    ax.set_title("Пропускная способность")
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, max(vals) * 1.15)
    save(fig, "throughput.png")


def mark_events(ax, ev, first):
    for key, label in (("redis_stop", "stop"), ("redis_start", "start"), ("redis_flushall", "FLUSHALL")):
        if key in ev:
            ax.axvline(ev[key], color=TEXT2, linestyle="--", linewidth=1, zorder=1)
            if first:
                ax.annotate(label, (ev[key], 1), xycoords=("data", "axes fraction"),
                            xytext=(3, -12), textcoords="offset points", fontsize=8, color=TEXT2)


def plot_chaos_single(name, tl):
    fig, axes = plt.subplots(6, 1, figsize=(10, 13), sharex=True)
    c = "#257de0"
    panels = [
        ("rps", "RPS", "Пропускная способность (сервер)", False),
        ("p99", "мс", "Задержка p99 / p50 (сервер, лог.)", True),
        ("hit", "%", "Cache hit ratio", False),
        ("db", "запросов/с", "Запросы в PostgreSQL", False),
    ]
    for ax, (key, unit, title, log) in zip(axes, panels):
        ax.plot(tl["t"], tl[key], color=c, label="p99" if key == "p99" else None)
        if key == "p99":
            ax.plot(tl["t"], tl["p50"], color="#f47230", label="p50")
            ax.legend(loc="upper right", fontsize=8)
        if log:
            ax.set_yscale("log")
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
            ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: f"{v:g}" if f"{v:g}"[0] in "25" else ""))
        ax.set_ylabel(unit)
        ax.set_title(title)
    axes[4].plot(tl["pg_t"], tl["pg_cpu"], color=c, marker="o", markersize=3)
    axes[4].set_ylabel("% (200 = лимит)")
    axes[4].set_title("CPU контейнера PostgreSQL (docker stats)")
    axes[5].plot(tl["ev_t"], tl["ev_rate"], color=c, marker="o", markersize=3)
    axes[5].set_ylabel("ключей/с")
    axes[5].set_title("Вытеснения из Redis (LRU, maxmemory)")
    axes[5].set_xlabel("Время от начала нагрузки, с")
    for ax in axes:
        mark_events(ax, tl["events"], True)
        ax.set_ylim(bottom=0 if ax.get_yscale() == "linear" else None)
    fig.suptitle(LABELS[name], x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()
    save(fig, f"timeline_{name}.png")


def plot_chaos_compare(tls):
    names = [n for n in CHAOS if n in tls]
    palette = {"redis-stop": "#257de0", "redis-flush": "#f47230", "redis-restart": "#00b894"}
    fig, axes = plt.subplots(4, 1, figsize=(10, 10), sharex=True)
    panels = [("rps", "RPS", "Пропускная способность", False),
              ("p99", "мс", "Задержка p99 (лог.)", True),
              ("hit", "%", "Cache hit ratio", False),
              ("db", "запросов/с", "Запросы в PostgreSQL", False)]
    for ax, (key, unit, title, log) in zip(axes, panels):
        for n in names:
            ax.plot(tls[n]["t"], tls[n][key], color=palette[n], label=LABELS[n], linewidth=1.6)
        if log:
            ax.set_yscale("log")
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
            ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: f"{v:g}" if f"{v:g}"[0] in "25" else ""))
        else:
            ax.set_ylim(bottom=0)
        ax.set_ylabel(unit)
        ax.set_title(title)
    ref = tls.get("redis-stop") or tls[names[0]]
    ev = ref["events"]
    for ax in axes:
        if "redis_stop" in ev and "redis_start" in ev:
            ax.axvspan(ev["redis_stop"], ev["redis_start"], color="#efefef", zorder=0)
        if "redis-flush" in tls and "redis_flushall" in tls["redis-flush"]["events"]:
            ax.axvline(tls["redis-flush"]["events"]["redis_flushall"], color=TEXT2,
                       linestyle="--", linewidth=1)
    axes[0].annotate("Redis остановлен (stop) / FLUSHALL", (ev.get("redis_stop", 60), 1),
                     xycoords=("data", "axes fraction"), xytext=(4, -12),
                     textcoords="offset points", fontsize=8, color=TEXT2)
    axes[0].legend(loc="upper center", bbox_to_anchor=(0.5, 1.45), ncol=3, fontsize=9)
    axes[-1].set_xlabel("Время от начала нагрузки, с")
    fig.tight_layout()
    save(fig, "timeline_compare.png")


def phase_stats(tl, a, b):
    idx = [i for i, t in enumerate(tl["t"]) if a <= t < b]
    if not idx:
        return None
    avg = lambda k: sum(tl[k][i] for i in idx) / len(idx)
    return {"rps": avg("rps"), "p50": avg("p50"), "p99": avg("p99"), "hit": avg("hit"),
            "db": avg("db"), "redis_err": avg("redis_err"), "pg_waits": avg("pg_waits"),
            "p99_max": max(tl["p99"][i] for i in idx)}


def write_summary(sums, tls):
    lines = ["# Сводка результатов (генерируется report/plot.py)", "",
             "## k6 (клиентская сторона, весь тест)", "",
             "| Сценарий | Запросов | RPS | avg, мс | p50 | p90 | p95 | p99 | max | Ошибки |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n in SCENARIOS:
        s = sums.get(n)
        if not s:
            continue
        d = s["dur"]
        lines.append(f"| {LABELS[n]} | {num(s['count'])} | {num(s['rps'])} | {fmt_ms(d['avg'])} | "
                     f"{fmt_ms(d['med'])} | {fmt_ms(d['p(90)'])} | {fmt_ms(d['p(95)'])} | "
                     f"{fmt_ms(d['p(99)'])} | {fmt_ms(d['max'])} | {100 * s['fail_rate']:.2f}% |")
    lines += ["", "## Фазы сценариев отказа (сервер, средние посекундных значений)", "",
              "| Сценарий | Фаза | RPS | p50, мс | p99, мс | худшая секунда p99, мс | hit, % | "
              "запросов в БД/с | ошибок Redis/с | ожиданий пула PG/с |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n in CHAOS:
        tl = tls.get(n)
        if not tl:
            continue
        ev = tl["events"]
        t_fail = ev.get("redis_stop", ev.get("redis_flushall"))
        t_back = ev.get("redis_start")
        end = ev["load_end"] - 5
        phases = [("до отказа", 20, t_fail)]
        if t_back:
            phases += [("Redis недоступен", t_fail, t_back),
                       ("первые 15 с после старта", t_back, t_back + 15),
                       ("восстановление", t_back + 15, end)]
        else:
            phases += [("первые 15 с после FLUSHALL", t_fail, t_fail + 15),
                       ("восстановление", t_fail + 15, end)]
        for ph, a, b in phases:
            p = phase_stats(tl, a, b)
            if p:
                lines.append(f"| {LABELS[n]} | {ph} | {num(p['rps'])} | {p['p50']:.2f} | {p['p99']:.2f} | "
                             f"{p['p99_max']:.1f} | {p['hit']:.1f} | {num(p['db'])} | {num(p['redis_err'])} | "
                             f"{num(p['pg_waits'])} |")
    lines.append("")
    out = ROOT / "report" / "summary.md"
    out.write_text("\n".join(lines))
    print("wrote", out)


def main():
    sums = {n: load_summary(n) for n in SCENARIOS}
    tls = {n: load_timeline(n) for n in SCENARIOS if (RES / n / "events.csv").exists()}
    plot_percentiles(sums)
    plot_percentile_profile(sums)
    plot_rps(sums)
    for n in CHAOS:
        if n in tls:
            plot_chaos_single(n, tls[n])
    plot_chaos_compare({n: tls[n] for n in CHAOS if n in tls})
    write_summary(sums, tls)


if __name__ == "__main__":
    main()
