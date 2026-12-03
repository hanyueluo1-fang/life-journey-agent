"""把 CloudBase yima_records 全量导出到本地 SQLite（只读分页）。"""
import asyncio
import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

PAGE_SIZE = 100


async def main() -> int:
    load_dotenv(".env")
    env_id = os.getenv("CLOUDBASE_ENV_ID", "").strip()
    token = os.getenv("CLOUDBASE_ACCESS_TOKEN", "").strip()
    openid = os.getenv("WECHAT_HISTORY_OPENID", "").strip()
    if not (env_id and token and openid):
        print("缺少 CLOUDBASE_ENV_ID / CLOUDBASE_ACCESS_TOKEN / WECHAT_HISTORY_OPENID。", file=sys.stderr)
        return 2
    url = (f"https://{env_id}.api.tcloudbasegateway.com"
           "/v1/database/instances/(default)/databases/(default)/collections/yima_records/documents")
    out = Path("data/yima_records.sqlite3")
    out.parent.mkdir(parents=True, exist_ok=True)

    dates: dict = {"$gte": date.min.isoformat(), "$lte": date.max.isoformat()}
    total = 0
    with sqlite3.connect(out) as connection:
        connection.execute("DROP TABLE IF EXISTS records")
        connection.execute("CREATE TABLE records (date TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        async with httpx.AsyncClient(timeout=30) as http:
            while True:
                params = {
                    "query": json.dumps({"_openid": openid, "date": dates}),
                    "projection": json.dumps({"_id": 0, "_openid": 0}),
                    "order": json.dumps([{"field": "date", "direction": "desc"}]),
                    "limit": PAGE_SIZE,
                }
                response = await http.get(url, params=params, headers={
                    "Authorization": f"Bearer {token}", "Cache-Control": "no-cache, no-store",
                })
                if not response.is_success:
                    print(f"导出失败 HTTP {response.status_code}。", file=sys.stderr)
                    return 1
                rows = response.json().get("list", [])
                connection.executemany(
                    "INSERT OR REPLACE INTO records (date, doc) VALUES (?, ?)",
                    [(row["date"], json.dumps(row, ensure_ascii=False)) for row in rows],
                )
                total += len(rows)
                print(f"已导出 {total} 条（最新 {rows[0]['date'] if rows else '-'}）")
                if len(rows) < PAGE_SIZE:
                    break
                dates["$lt"] = rows[-1]["date"]
    print(f"完成 · {total} 条 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
