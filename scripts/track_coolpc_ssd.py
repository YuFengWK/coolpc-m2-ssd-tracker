#!/usr/bin/env python3
"""
原價屋 (CoolPC) M.2 NVMe SSD 每日均價追蹤腳本
追蹤 2TB 與 4TB（含 Gen4 / Gen5 細分）的每日平均價、中位數與最低價，
輸出至 data/daily_summary.csv、data/latest_items.json，並自動更新 docs/index.html 與 README.md。
僅使用 Python 標準函式庫，無需額外安裝套件。
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import statistics
import urllib.request
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

COOLPC_SSD_URL = "https://www.coolpc.com.tw/m/m-list.php?G=7"
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DOCS_DIR = ROOT_DIR / "docs"
SUMMARY_CSV = DATA_DIR / "daily_summary.csv"
LATEST_JSON = DATA_DIR / "latest_items.json"
DASHBOARD_HTML = DOCS_DIR / "index.html"
README_MD = ROOT_DIR / "README.md"

TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))

CSV_FIELDS = [
    "date",
    "coolpc_updated",
    "m2_2tb_count",
    "m2_2tb_avg",
    "m2_2tb_median",
    "m2_2tb_min",
    "m2_2tb_gen4_count",
    "m2_2tb_gen4_avg",
    "m2_2tb_gen4_min",
    "m2_2tb_gen5_count",
    "m2_2tb_gen5_avg",
    "m2_2tb_gen5_min",
    "m2_4tb_count",
    "m2_4tb_avg",
    "m2_4tb_median",
    "m2_4tb_min",
    "m2_4tb_gen4_count",
    "m2_4tb_gen4_avg",
    "m2_4tb_gen4_min",
    "m2_4tb_gen5_count",
    "m2_4tb_gen5_avg",
    "m2_4tb_gen5_min",
]


@dataclass
class SSDItem:
    name: str
    category: str
    interface: str
    form_factor: str
    capacity_tb: int
    price_twd: int
    bundle_only: bool


class CoolPCParser(HTMLParser):
    """解析原價屋行動版報價頁面的分類與品項列（相容未閉合 <th>/<td> 標籤）。"""

    def __init__(self) -> None:
        super().__init__()
        self.mode: Optional[str] = None
        self.current_category = ""
        self._buf: list[str] = []
        self.rows: list[tuple[str, str]] = []
        self.all_text: list[str] = []

    def _flush(self) -> None:
        if not self.mode:
            return
        text = "".join(self._buf).strip()
        if text:
            if self.mode == "th":
                self.current_category = text
            elif self.mode == "td" and self.current_category:
                self.rows.append((self.current_category, text))
        self.mode = None
        self._buf = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in ("th", "td"):
            self._flush()
            self.mode = tag
            self._buf = []
        elif tag in ("tr", "table", "thead", "tbody"):
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("th", "td", "tr", "table", "thead", "tbody"):
            self._flush()

    def handle_data(self, data: str) -> None:
        self.all_text.append(data)
        if self.mode:
            self._buf.append(data)


def fetch_html(url: str = COOLPC_SSD_URL) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
    return raw.decode("cp950", errors="replace")


def detect_capacity_tb(text: str) -> Optional[int]:
    # 優先比對標準容量標示：2TB / 2T / 2048G / 2000G 與 4TB / 4T / 4096G / 4000G
    # 避免把型號裡的數字誤判，限定前後邊界或常見括號/空白
    if re.search(r"(?<![0-9.])(2\s*TB|2T(?=[\s｝}\)/])|2048\s*G|2000\s*G)", text, re.IGNORECASE):
        return 2
    if re.search(r"(?<![0-9.])(4\s*TB|4T(?=[\s｝}\)/])|4096\s*G|4000\s*G)", text, re.IGNORECASE):
        return 4
    return None


def detect_interface(category: str, text: str) -> str:
    combined = f"{category} {text}"
    if re.search(r"PCIe\s*5\.0|Gen\s*5", combined, re.IGNORECASE):
        return "Gen5"
    if re.search(r"PCIe\s*4\.0|Gen\s*4|Cen4", combined, re.IGNORECASE):
        return "Gen4"
    if re.search(r"PCIe\s*3\.0|Gen\s*3", combined, re.IGNORECASE):
        return "Gen3"
    return "Other"


def detect_form_factor(category: str, text: str) -> str:
    combined = f"{category} {text}"
    if "2230" in combined:
        return "2230"
    if "2242" in combined:
        return "2242"
    return "2280"


def parse_price(text: str) -> Optional[int]:
    # 原價屋價格格式如 ", $9299 Hot！" 或 ", $18000↘$12300 Hot！"
    # 取最後一個 $數字 作為目前售價
    matches = re.findall(r"\$\s*([0-9][0-9,]*)", text)
    if not matches:
        return None
    price = int(matches[-1].replace(",", ""))
    return price if price > 0 else None


def clean_name(text: str) -> str:
    # 去掉逗號後方的價格與 Hot 標記
    name = re.split(r",\s*\$", text, maxsplit=1)[0].strip()
    return re.sub(r"\s+", " ", name)


def parse_coolpc_ssd(html: str) -> tuple[str, list[SSDItem]]:
    parser = CoolPCParser()
    parser.feed(html)

    full_text = "".join(parser.all_text)
    updated_match = re.search(r"原價屋\s*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日\s*[0-9]{1,2}:[0-9]{2})\s*更新", full_text)
    coolpc_updated = updated_match.group(1) if updated_match else ""

    items: list[SSDItem] = []
    for category, raw_text in parser.rows:
        if "M.2" not in category:
            continue
        if raw_text.startswith("❤"):
            continue
        price = parse_price(raw_text)
        if price is None:
            continue
        cap = detect_capacity_tb(raw_text)
        if cap not in (2, 4):
            continue

        bundle_only = bool(re.search(r"搭機價|限組裝|限整機|組裝價", raw_text))
        items.append(
            SSDItem(
                name=clean_name(raw_text),
                category=category,
                interface=detect_interface(category, raw_text),
                form_factor=detect_form_factor(category, raw_text),
                capacity_tb=cap,
                price_twd=price,
                bundle_only=bundle_only,
            )
        )

    return coolpc_updated, items


def calc_stats(items: list[SSDItem]) -> dict[str, Optional[int]]:
    prices = [i.price_twd for i in items]
    if not prices:
        return {"count": 0, "avg": None, "median": None, "min": None, "max": None}
    return {
        "count": len(prices),
        "avg": round(statistics.mean(prices)),
        "median": round(statistics.median(prices)),
        "min": min(prices),
        "max": max(prices),
    }


def upsert_summary_csv(row: dict[str, object]) -> list[dict[str, str]]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, str]] = []
    if SUMMARY_CSV.exists():
        with SUMMARY_CSV.open("r", encoding="utf-8", newline="") as f:
            existing = list(csv.DictReader(f))

    by_date = {r["date"]: r for r in existing if r.get("date")}
    by_date[str(row["date"])] = {
        k: "" if row.get(k) is None else str(row.get(k, "")) for k in CSV_FIELDS
    }
    sorted_rows = [by_date[d] for d in sorted(by_date.keys())]

    with SUMMARY_CSV.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(sorted_rows)

    return sorted_rows


def write_latest_json(date_str: str, coolpc_updated: str, summary_row: dict[str, object], items: list[SSDItem]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "date": date_str,
        "coolpc_updated": coolpc_updated,
        "source_url": COOLPC_SSD_URL,
        "summary": summary_row,
        "items": [asdict(i) for i in sorted(items, key=lambda x: (x.capacity_tb, x.interface, x.price_twd))],
    }
    LATEST_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def generate_dashboard(history: list[dict[str, str]], latest_items: list[SSDItem], coolpc_updated: str) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    latest = history[-1] if history else {}
    history_json = json.dumps(history, ensure_ascii=False)
    items_json = json.dumps(
        [asdict(i) for i in sorted(latest_items, key=lambda x: (x.capacity_tb, x.price_twd))],
        ensure_ascii=False,
    )

    html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>台灣 M.2 SSD 每日均價追蹤（原價屋）</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <style>
    :root {{
      --bg: #0f172a; --card: #1e293b; --border: #334155;
      --text: #f1f5f9; --muted: #94a3b8;
      --c1: #38bdf8; --c2: #a78bfa; --c3: #34d399; --c4: #fb923c;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans TC", sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.5;
    }}
    .wrap {{ max-width: 1080px; margin: 0 auto; padding: 24px 16px 48px; }}
    h1 {{ margin: 0 0 4px; font-size: 1.5rem; }}
    .sub {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px;
    }}
    .label {{ font-size: 0.85rem; color: var(--muted); }}
    .val {{ font-size: 1.65rem; font-weight: 700; font-variant-numeric: tabular-nums; margin: 4px 0; }}
    .meta {{ font-size: 0.8rem; color: var(--muted); }}
    .chart-box {{ position: relative; height: 320px; width: 100%; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; align-items: center; }}
    button, input {{
      background: var(--bg); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 6px 12px; font-size: 0.85rem;
    }}
    button {{ cursor: pointer; }}
    button.active {{ background: #2563eb; border-color: #2563eb; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .tag {{
      display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 0.75rem;
      background: #334155; color: #e2e8f0;
    }}
    .table-wrap {{ overflow-x: auto; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>台灣 M.2 NVMe SSD 每日均價追蹤</h1>
    <div class="sub">
      資料來源：<a href="{COOLPC_SSD_URL}" target="_blank" style="color:#38bdf8;">原價屋 CoolPC</a>
      ｜報價更新：{coolpc_updated or latest.get('date', '')}｜紀錄日數：{len(history)} 天
    </div>

    <div class="grid">
      <div class="card">
        <div class="label">2TB M.2 Gen4 均價</div>
        <div class="val" style="color:var(--c1)">NT$ {int(latest.get('m2_2tb_gen4_avg') or 0):,}</div>
        <div class="meta">最低 NT$ {int(latest.get('m2_2tb_gen4_min') or 0):,} · 共 {latest.get('m2_2tb_gen4_count', 0)} 款</div>
      </div>
      <div class="card">
        <div class="label">2TB M.2 Gen5 均價</div>
        <div class="val" style="color:var(--c2)">NT$ {int(latest.get('m2_2tb_gen5_avg') or 0):,}</div>
        <div class="meta">最低 NT$ {int(latest.get('m2_2tb_gen5_min') or 0):,} · 共 {latest.get('m2_2tb_gen5_count', 0)} 款</div>
      </div>
      <div class="card">
        <div class="label">4TB M.2 Gen4 均價</div>
        <div class="val" style="color:var(--c3)">NT$ {int(latest.get('m2_4tb_gen4_avg') or 0):,}</div>
        <div class="meta">最低 NT$ {int(latest.get('m2_4tb_gen4_min') or 0):,} · 共 {latest.get('m2_4tb_gen4_count', 0)} 款</div>
      </div>
      <div class="card">
        <div class="label">4TB M.2 Gen5 均價</div>
        <div class="val" style="color:var(--c4)">NT$ {int(latest.get('m2_4tb_gen5_avg') or 0):,}</div>
        <div class="meta">最低 NT$ {int(latest.get('m2_4tb_gen5_min') or 0):,} · 共 {latest.get('m2_4tb_gen5_count', 0)} 款</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:20px;">
      <div class="controls">
        <strong id="chartTitle" style="margin-right:auto;">均價走勢（NT$）－ 所有（每日）</strong>
        <button class="mode-btn active" data-mode="all">所有（每日）</button>
        <button class="mode-btn" data-mode="monthly">以月為單位</button>
      </div>
      <div class="chart-box"><canvas id="trendChart"></canvas></div>
    </div>

    <div class="card">
      <div class="controls">
        <strong style="margin-right:auto;">今日在售品項清單（不含搭機限組裝價）</strong>
        <button class="cap-btn active" data-cap="all">全部</button>
        <button class="cap-btn" data-cap="2">2TB</button>
        <button class="cap-btn" data-cap="4">4TB</button>
        <input id="search" type="search" placeholder="搜尋品牌或型號..." />
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>容量</th>
              <th>介面</th>
              <th>型號規格</th>
              <th class="num">價格 (NT$)</th>
              <th class="num">每 TB 單價</th>
            </tr>
          </thead>
          <tbody id="tbody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <script>
    const HISTORY = {history_json};
    const ITEMS = {items_json};

    const SERIES = [
      {{ key: 'm2_2tb_gen4_avg', label: '2TB Gen4 均價', color: '#38bdf8' }},
      {{ key: 'm2_2tb_gen5_avg', label: '2TB Gen5 均價', color: '#a78bfa' }},
      {{ key: 'm2_4tb_gen4_avg', label: '4TB Gen4 均價', color: '#34d399' }},
      {{ key: 'm2_4tb_gen5_avg', label: '4TB Gen5 均價', color: '#fb923c' }}
    ];

    function buildMonthlyData(history) {{
      const groups = new Map();
      for (const row of history) {{
        const month = (row.date || '').slice(0, 7);
        if (!month) continue;
        if (!groups.has(month)) {{
          groups.set(month, {{ days: 0, sums: {{}}, counts: {{}} }});
        }}
        const g = groups.get(month);
        g.days += 1;
        for (const s of SERIES) {{
          const v = Number(row[s.key]);
          if (v > 0) {{
            g.sums[s.key] = (g.sums[s.key] || 0) + v;
            g.counts[s.key] = (g.counts[s.key] || 0) + 1;
          }}
        }}
      }}
      const months = Array.from(groups.keys()).sort();
      return months.map(m => {{
        const g = groups.get(m);
        const out = {{ date: m, _days: g.days }};
        for (const s of SERIES) {{
          out[s.key] = g.counts[s.key] ? Math.round(g.sums[s.key] / g.counts[s.key]) : null;
        }}
        return out;
      }});
    }}

    const MONTHLY_HISTORY = buildMonthlyData(HISTORY);
    let chartMode = 'all';
    const chartTitleEl = document.getElementById('chartTitle');

    const trendChart = new Chart(document.getElementById('trendChart'), {{
      type: 'line',
      data: {{ labels: [], datasets: [] }},
      options: {{
        responsive: true, maintainAspectRatio: false,
        interaction: {{ mode: 'index', intersect: false }},
        plugins: {{
          legend: {{ labels: {{ color: '#cbd5e1' }} }},
          tooltip: {{
            callbacks: {{
              title: items => {{
                if (!items.length) return '';
                const idx = items[0].dataIndex;
                if (chartMode === 'monthly') {{
                  const d = MONTHLY_HISTORY[idx];
                  return `${{d.date}}（月均價，共 ${{d._days}} 天紀錄）`;
                }}
                return items[0].label;
              }},
              label: ctx => ctx.parsed.y != null
                ? `${{ctx.dataset.label}}: NT$ ${{ctx.parsed.y.toLocaleString()}}`
                : `${{ctx.dataset.label}}: 無資料`
            }}
          }}
        }},
        scales: {{
          x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#1e293b' }} }},
          y: {{ ticks: {{ color: '#94a3b8', callback: v => 'NT$' + v.toLocaleString() }}, grid: {{ color: '#334155' }} }}
        }}
      }}
    }});

    function renderChart() {{
      const source = chartMode === 'monthly' ? MONTHLY_HISTORY : HISTORY;
      chartTitleEl.textContent = chartMode === 'monthly'
        ? '均價走勢（NT$）－ 以月為單位（月均價）'
        : '均價走勢（NT$）－ 所有（每日）';
      const pointRadius = source.length <= 3 ? 5 : 3;
      trendChart.data.labels = source.map(r => r.date);
      trendChart.data.datasets = SERIES.map(s => ({{
        label: s.label,
        data: source.map(r => Number(r[s.key]) || null),
        borderColor: s.color,
        backgroundColor: s.color,
        tension: 0.2,
        pointRadius,
        pointHoverRadius: 6
      }}));
      trendChart.update();
    }}

    document.querySelectorAll('.mode-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        chartMode = btn.dataset.mode;
        renderChart();
      }});
    }});
    renderChart();

    let capFilter = 'all';
    const tbody = document.getElementById('tbody');
    const searchEl = document.getElementById('search');

    function renderTable() {{
      const q = searchEl.value.trim().toLowerCase();
      const rows = ITEMS.filter(it => !it.bundle_only && it.form_factor === '2280')
        .filter(it => capFilter === 'all' || String(it.capacity_tb) === capFilter)
        .filter(it => !q || it.name.toLowerCase().includes(q));
      tbody.innerHTML = rows.map(it => `
        <tr>
          <td><span class="tag">${{it.capacity_tb}}TB</span></td>
          <td><span class="tag">${{it.interface}}</span></td>
          <td>${{it.name}}</td>
          <td class="num"><strong>NT$ ${{it.price_twd.toLocaleString()}}</strong></td>
          <td class="num">NT$ ${{Math.round(it.price_twd / it.capacity_tb).toLocaleString()}}/TB</td>
        </tr>
      `).join('');
    }}

    document.querySelectorAll('.cap-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.cap-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        capFilter = btn.dataset.cap;
        renderTable();
      }});
    }});
    searchEl.addEventListener('input', renderTable);
    renderTable();
  </script>
</body>
</html>
"""
    DASHBOARD_HTML.write_text(html, encoding="utf-8")


def update_readme_table(summary: dict[str, object]) -> None:
    if not README_MD.exists():
        return
    content = README_MD.read_text(encoding="utf-8")
    start_marker = "<!-- LATEST_PRICES_START -->"
    end_marker = "<!-- LATEST_PRICES_END -->"
    if start_marker not in content or end_marker not in content:
        return

    def fmt(val: object) -> str:
        return f"NT$ {int(val):,}" if val not in (None, "") else "—"

    block = f"""{start_marker}
> 最後紀錄日期：**{summary['date']}**（原價屋更新：{summary['coolpc_updated'] or 'N/A'}）

| 規格（M.2 2280） | 品項數 | 平均價 | 最低價 |
| :--- | :---: | :---: | :---: |
| **2TB 全部** | {summary['m2_2tb_count']} | {fmt(summary['m2_2tb_avg'])}（中位數 {fmt(summary['m2_2tb_median'])}） | {fmt(summary['m2_2tb_min'])} |
| 2TB PCIe Gen4 | {summary['m2_2tb_gen4_count']} | {fmt(summary['m2_2tb_gen4_avg'])} | {fmt(summary['m2_2tb_gen4_min'])} |
| 2TB PCIe Gen5 | {summary['m2_2tb_gen5_count']} | {fmt(summary['m2_2tb_gen5_avg'])} | {fmt(summary['m2_2tb_gen5_min'])} |
| **4TB 全部** | {summary['m2_4tb_count']} | {fmt(summary['m2_4tb_avg'])}（中位數 {fmt(summary['m2_4tb_median'])}） | {fmt(summary['m2_4tb_min'])} |
| 4TB PCIe Gen4 | {summary['m2_4tb_gen4_count']} | {fmt(summary['m2_4tb_gen4_avg'])} | {fmt(summary['m2_4tb_gen4_min'])} |
| 4TB PCIe Gen5 | {summary['m2_4tb_gen5_count']} | {fmt(summary['m2_4tb_gen5_avg'])} | {fmt(summary['m2_4tb_gen5_min'])} |
{end_marker}"""

    updated = re.sub(
        rf"{re.escape(start_marker)}.*?{re.escape(end_marker)}",
        block,
        content,
        flags=re.DOTALL,
    )
    README_MD.write_text(updated, encoding="utf-8")


def send_webhook_if_configured(summary: dict[str, object]) -> None:
    webhook_url = os.environ.get("WEBHOOK_URL", "").strip()
    if not webhook_url:
        return
    msg = (
        f"📊 原價屋 M.2 SSD 每日均價 ({summary['date']})\n"
        f"• 2TB Gen4：均 NT$ {summary['m2_2tb_gen4_avg']:,}（低 NT$ {summary['m2_2tb_gen4_min']:,}）\n"
        f"• 2TB Gen5：均 NT$ {summary['m2_2tb_gen5_avg']:,}（低 NT$ {summary['m2_2tb_gen5_min']:,}）\n"
        f"• 4TB Gen4：均 NT$ {summary['m2_4tb_gen4_avg']:,}（低 NT$ {summary['m2_4tb_gen4_min']:,}）\n"
        f"• 4TB Gen5：均 NT$ {summary['m2_4tb_gen5_avg']:,}（低 NT$ {summary['m2_4tb_gen5_min']:,}）"
    )
    payload = json.dumps({"content": msg, "text": msg}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "m2-ssd-price-tracker/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15):
        pass


def main() -> None:
    html = fetch_html()
    coolpc_updated, items = parse_coolpc_ssd(html)

    # 統計標準 M.2 2280 且非搭機限定價的品項
    std_items = [i for i in items if i.form_factor == "2280" and not i.bundle_only]
    s_2tb = calc_stats([i for i in std_items if i.capacity_tb == 2])
    s_2tb_g4 = calc_stats([i for i in std_items if i.capacity_tb == 2 and i.interface == "Gen4"])
    s_2tb_g5 = calc_stats([i for i in std_items if i.capacity_tb == 2 and i.interface == "Gen5"])

    s_4tb = calc_stats([i for i in std_items if i.capacity_tb == 4])
    s_4tb_g4 = calc_stats([i for i in std_items if i.capacity_tb == 4 and i.interface == "Gen4"])
    s_4tb_g5 = calc_stats([i for i in std_items if i.capacity_tb == 4 and i.interface == "Gen5"])

    today = dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")
    summary_row: dict[str, object] = {
        "date": today,
        "coolpc_updated": coolpc_updated,
        "m2_2tb_count": s_2tb["count"],
        "m2_2tb_avg": s_2tb["avg"],
        "m2_2tb_median": s_2tb["median"],
        "m2_2tb_min": s_2tb["min"],
        "m2_2tb_gen4_count": s_2tb_g4["count"],
        "m2_2tb_gen4_avg": s_2tb_g4["avg"],
        "m2_2tb_gen4_min": s_2tb_g4["min"],
        "m2_2tb_gen5_count": s_2tb_g5["count"],
        "m2_2tb_gen5_avg": s_2tb_g5["avg"],
        "m2_2tb_gen5_min": s_2tb_g5["min"],
        "m2_4tb_count": s_4tb["count"],
        "m2_4tb_avg": s_4tb["avg"],
        "m2_4tb_median": s_4tb["median"],
        "m2_4tb_min": s_4tb["min"],
        "m2_4tb_gen4_count": s_4tb_g4["count"],
        "m2_4tb_gen4_avg": s_4tb_g4["avg"],
        "m2_4tb_gen4_min": s_4tb_g4["min"],
        "m2_4tb_gen5_count": s_4tb_g5["count"],
        "m2_4tb_gen5_avg": s_4tb_g5["avg"],
        "m2_4tb_gen5_min": s_4tb_g5["min"],
    }

    history = upsert_summary_csv(summary_row)
    write_latest_json(today, coolpc_updated, summary_row, items)
    generate_dashboard(history, items, coolpc_updated)
    update_readme_table(summary_row)
    send_webhook_if_configured(summary_row)

    def _fmt(v: Optional[int]) -> str:
        return f"NT${v:,}" if v is not None else "N/A"

    print(f"[{today}] 已更新原價屋 M.2 SSD 統計（更新時間：{coolpc_updated}）")
    print(f"  2TB 全部 ({s_2tb['count']}款): 均 {_fmt(s_2tb['avg'])} / 中位 {_fmt(s_2tb['median'])} / 低 {_fmt(s_2tb['min'])}")
    print(f"    - Gen4 ({s_2tb_g4['count']}款): 均 {_fmt(s_2tb_g4['avg'])} / 低 {_fmt(s_2tb_g4['min'])}")
    print(f"    - Gen5 ({s_2tb_g5['count']}款): 均 {_fmt(s_2tb_g5['avg'])} / 低 {_fmt(s_2tb_g5['min'])}")
    print(f"  4TB 全部 ({s_4tb['count']}款): 均 {_fmt(s_4tb['avg'])} / 中位 {_fmt(s_4tb['median'])} / 低 {_fmt(s_4tb['min'])}")
    print(f"    - Gen4 ({s_4tb_g4['count']}款): 均 {_fmt(s_4tb_g4['avg'])} / 低 {_fmt(s_4tb_g4['min'])}")
    print(f"    - Gen5 ({s_4tb_g5['count']}款): 均 {_fmt(s_4tb_g5['avg'])} / 低 {_fmt(s_4tb_g5['min'])}")


if __name__ == "__main__":
    main()
