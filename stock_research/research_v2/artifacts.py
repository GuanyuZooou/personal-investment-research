"""Write audit tables and traceable static figures for a completed research run."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from collections import defaultdict
from dataclasses import asdict
from math import isfinite
from pathlib import Path
from statistics import median


TABLES = (
    "folds", "universe", "training", "training_subperiods", "diagnostics", "oos",
    "equity", "trades", "summary", "regimes",
)
POLICY_LABELS = {
    "fixed_primary": "Fixed primary", "adaptive_train_selected": "Train-selected",
    "fixed_cost_stress": "Higher costs", "fixed_time_stress": "Timing stress",
}
POLICY_COLORS = {
    "fixed_primary": "#163c69", "adaptive_train_selected": "#008270",
    "fixed_cost_stress": "#a05105", "fixed_time_stress": "#76508d",
}
METRICS = (
    ("net_pnl", "Net P&L (USD)", True),
    ("max_drawdown_pct", "Maximum drawdown (%)", False),
    ("trades_per_252_sessions", "Closed trades per 252 sessions", False),
    ("average_capital_utilization_pct", "Mean close capital utilization (%)", False),
)


def sha256_file(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as data:
        for chunk in iter(lambda: data.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _encode_csv(value):
    if isinstance(value, (dict, tuple, list)):
        return json.dumps(value, sort_keys=True, allow_nan=False, default=str)
    return value


def write_csv(path: Path, rows: list[dict], *, empty_fields=()) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row)) or list(empty_fields)
    with path.open("w", newline="", encoding="utf-8") as output:
        if fields:
            writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows({key: _encode_csv(value) for key, value in row.items()} for row in rows)


def _numeric(value):
    return type(value) in (float, int) and isfinite(value)


def heatmap_values(rows: list[dict]) -> list[dict]:
    buckets = defaultdict(list)
    for row in rows:
        buckets[(row["symbol"], row["param_id"])].append(row)
    result = []
    for (symbol, param_id), fold_rows in sorted(buckets.items()):
        values = [row["net_return_pct"] for row in fold_rows if _numeric(row.get("net_return_pct"))]
        row = fold_rows[0]
        result.append({
            "symbol": symbol, "param_id": param_id, "discount_pct": row.get("discount_pct"),
            "take_profit_pct": row.get("take_profit_pct"), "stop_loss_pct": row.get("stop_loss_pct"),
            "max_hold_sessions": row.get("max_hold_sessions"), "folds_in_table": len(fold_rows),
            "folds_with_return": len(values), "median_net_return_pct": median(values) if values else None,
        })
    return result


def _save(fig, output: Path, name: str, plt) -> None:
    fig.savefig(output / f"{name}.png", dpi=180, facecolor="white", bbox_inches="tight")
    fig.savefig(output / f"{name}.pdf", facecolor="white", bbox_inches="tight")
    plt.close(fig)


def plot_tables(output: Path, heatmap: list[dict], oos: list[dict], *, synthetic=False) -> list[str]:
    if not heatmap and not oos:
        return []
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.colors import TwoSlopeNorm

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False,
        "axes.spines.right": False, "ytick.major.size": 2, "xtick.major.size": 2,
        "axes.titleweight": "bold", "pdf.fonttype": 42,
    })
    prefix = "Fictitious example | " if synthetic else ""
    names = []
    if heatmap:
        symbols = sorted({row["symbol"] for row in heatmap})
        params = sorted({row["param_id"] for row in heatmap})
        xi, yi = ({name: i for i, name in enumerate(values)} for values in (params, symbols))
        data = np.full((len(symbols), len(params)), np.nan)
        counts = np.zeros_like(data)
        definitions = {}
        for row in heatmap:
            col, line = xi[row["param_id"]], yi[row["symbol"]]
            if row["median_net_return_pct"] is not None:
                data[line, col] = row["median_net_return_pct"]
            counts[line, col] = row["folds_with_return"]
            definitions[row["param_id"]] = tuple(row[field] for field in (
                "discount_pct", "take_profit_pct", "stop_loss_pct", "max_hold_sessions",
            ))
        values = data[np.isfinite(data)]
        limit = max(0.01, float(np.abs(values).max())) if len(values) else 1
        figure, axes = plt.subplots(1, 2, figsize=(max(10, len(params) * 0.96), max(6.2, len(symbols) * 0.22)),
                                    sharey=True, layout="constrained")
        color = plt.get_cmap("PuOr").copy()
        color.set_bad("#d7dce3")
        plotted = axes[0].imshow(np.ma.masked_invalid(data), cmap=color,
                                 norm=TwoSlopeNorm(vmin=-limit, vcenter=0, vmax=limit), aspect="auto")
        count_plot = axes[1].imshow(counts, cmap="Blues", vmin=0, vmax=max(1, counts.max()), aspect="auto")
        for axis in axes:
            axis.set_xticks(range(len(params)), [f"{p}\n{'/'.join(str(v) for v in definitions[p])}" for p in params],
                            rotation=60, ha="right", fontsize=7)
            axis.set_yticks(range(len(symbols)), symbols)
            axis.set_xlabel("Policy ID and entry / target / stop (%) / max holding sessions")
            axis.spines[["left", "bottom"]].set_visible(False)
        axes[0].set_title("A   Median fold net return (gray = unavailable)")
        axes[1].set_title("B   Folds with an evaluable return")
        figure.colorbar(plotted, ax=axes[0], label="Standalone account return (%)", shrink=0.72)
        figure.colorbar(count_plot, ax=axes[1], label="Number of folds", shrink=0.72)
        figure.suptitle(prefix + "Out-of-sample parameter diagnostics", fontsize=12, fontweight="bold")
        _save(figure, output, "parameter_heatmaps", plt)
        names.append("parameter_heatmaps")

    if oos:
        folds = sorted({(row.get("test_start", ""), row["fold_id"]) for row in oos})
        labels = [start[:10] if start else str(fold_id) for start, fold_id in folds]
        fold_indexes = {fold_id: index for index, (_, fold_id) in enumerate(folds)}
        grouped = defaultdict(dict)
        for row in oos:
            grouped[row["policy"]][row["fold_id"]] = row
        figure, axes = plt.subplots(3, 2, figsize=(max(11, len(folds) * 0.72), 9.6),
                                    sharex=True, layout="constrained")
        x = list(range(len(folds)))
        for axis, (key, title, zero) in zip(axes.flat, METRICS):
            for policy, rows in grouped.items():
                values = np.full(len(folds), np.nan)
                for fold_id, row in rows.items():
                    if _numeric(row.get(key)):
                        values[fold_indexes[fold_id]] = row[key]
                axis.plot(x, values, marker="o", ms=3.5, lw=1.15,
                          color=POLICY_COLORS.get(policy), label=POLICY_LABELS.get(policy, policy))
            if zero:
                axis.axhline(0, lw=0.7, color="#687480")
            else:
                axis.set_ylim(bottom=0)
            axis.set_title(title, loc="left")
            axis.grid(axis="y", color="#e6eaef", lw=0.65)
        main = grouped.get("fixed_primary", {})
        benchmark_axis = axes[2, 0]
        for key, label, color, line in (
            ("net_return_pct", "Fixed primary", "#163c69", "-"),
            ("budget_benchmark_return_pct", "Fixed-budget hold", "#5b6976", "-"),
            ("full_benchmark_return_pct", "Full-investment hold", "#b36821", "--"),
            ("train_exposure_benchmark_return_pct", "Train-occupancy hold", "#008270", ":"),
        ):
            values = [main.get(fold_id, {}).get(key) for _, fold_id in folds]
            if any(_numeric(value) for value in values):
                benchmark_axis.plot(x, [value if _numeric(value) else np.nan for value in values],
                                    label=label, color=color, linestyle=line, marker="o", ms=3.5, lw=1.15)
        benchmark_axis.axhline(0, lw=0.7, color="#687480")
        benchmark_axis.grid(axis="y", color="#e6eaef", lw=0.65)
        benchmark_axis.set_title("Same-fold account returns (%)", loc="left")
        axes[2, 1].axis("off")
        handles, legend_labels = axes[0, 0].get_legend_handles_labels()
        if handles:
            policy_legend = axes[2, 1].legend(handles, legend_labels, frameon=False, loc="upper left",
                                             title="Strategy variants")
            axes[2, 1].add_artist(policy_legend)
        handles, legend_labels = benchmark_axis.get_legend_handles_labels()
        if handles:
            axes[2, 1].legend(handles, legend_labels, frameon=False, loc="lower left", title="Hold comparison")
        for axis in (axes[2, 0], axes[1, 1]):
            axis.set_xticks(x, labels, rotation=45, ha="right", fontsize=8)
            axis.tick_params(labelbottom=True)
            axis.set_xlabel("Test fold start")
        figure.suptitle(prefix + "Walk-forward results | same starting cash for each fold", fontsize=12, fontweight="bold")
        _save(figure, output, "walk_forward_metrics", plt)
        names.append("walk_forward_metrics")
    return [f"{name}.{extension}" for name in names for extension in ("png", "pdf")]


def export(result, output: Path, inputs: dict[str, Path], *, charts=True, context=None) -> dict:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError("Output directory must be empty so earlier outcomes are retained.")
    if charts and importlib.util.find_spec("matplotlib") is None:
        raise ValueError("Install the plotting requirements or pass --no-charts.")
    output.mkdir(parents=True, exist_ok=True)
    tables = asdict(result)
    for table in TABLES:
        write_csv(output / f"{table}.csv", tables[table], empty_fields=("fold_id",))
    heat = heatmap_values(tables["diagnostics"])
    write_csv(output / "heatmap_values.csv", heat, empty_fields=("symbol", "param_id"))
    figures = plot_tables(output, heat, tables["oos"], synthetic=bool(context and context.get("synthetic"))) if charts else []
    manifest = {
        "protocol": tables["protocol"], "context": context or {},
        "input_files": {kind: {"name": path.name, "sha256": sha256_file(path)} for kind, path in inputs.items()},
        "rows": {table: len(tables[table]) for table in TABLES} | {"heatmap_values": len(heat)},
        "figures": figures,
    }
    (output / "run_manifest.json").write_text(json.dumps(manifest, default=str, indent=2, allow_nan=False) + "\n",
                                              encoding="utf-8")
    return manifest
