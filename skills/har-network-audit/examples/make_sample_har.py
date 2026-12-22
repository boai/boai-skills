#!/usr/bin/env python3
"""
生成虚构的演示 HAR 1.2 文件（examples/sample-api.har），用于演练 har-network-audit。
所有域名、Token、手机号、VIN 等均为演示用虚构数据，与任何真实用户/车辆无关。

用法：
  python3 make_sample_har.py --out sample-api.har
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

BASE = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)

# 虚构的敏感值，仅用于验证「报告必须脱敏」
FAKE_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJkZW1vIn0.FAKE_SIG_1234"
FAKE_BEARER = "FAKE_BEARER_TOKEN_ABCDEF123456"
FAKE_HEADER_SECRET = "FAKE_HEADER_SECRET_XYZ"
FAKE_PASSWORD = "P@ssw0rd-FAKE"
FAKE_TRACE = "FAKE_TRACE_987654321"
FAKE_PHONE = "13800138000"
FAKE_EMAIL = "demo@example.com"
FAKE_VIN = "DEMVN123456789012"
FAKE_IDCARD = "11010519491231002X"


def ts(offset_s: float) -> str:
    t = BASE + timedelta(seconds=offset_s)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (t.microsecond // 1000)


def make_entry(offset, method, url, status=200, time_ms=300, wait_ms=100, size=1024,
               mime="application/json", req_headers=None, resp_headers=None,
               post_json=None, resp_text=None, error=None, rtype="xhr"):
    req_headers = req_headers or [{"name": "Accept", "value": "application/json"}]
    resp_headers = list(resp_headers or [])
    if mime and not any(h["name"].lower() == "content-type" for h in resp_headers):
        resp_headers.insert(0, {"name": "Content-Type", "value": mime})
    receive = max(0, time_ms - wait_ms - 10)
    req = {
        "method": method,
        "url": url,
        "httpVersion": "HTTP/2.0",
        "headers": req_headers,
        "queryString": [],
        "cookies": [],
        "headersSize": -1,
        "bodySize": len(post_json.encode("utf-8")) if post_json else -1,
    }
    if post_json is not None:
        req["postData"] = {"mimeType": "application/json", "text": post_json}
    content = {"size": size, "mimeType": mime}
    if resp_text is not None:
        content["text"] = resp_text
    entry = {
        "startedDateTime": ts(offset),
        "time": time_ms,
        "request": req,
        "response": {
            "status": status,
            "statusText": "OK" if status == 200 else ("Internal Server Error" if status == 500 else ""),
            "httpVersion": "HTTP/2.0",
            "headers": resp_headers,
            "cookies": [],
            "content": content,
            "redirectURL": "",
            "headersSize": -1,
            "bodySize": size,
            "_transferSize": size,
        },
        "cache": {},
        "timings": {
            "blocked": 5,
            "dns": -1,
            "connect": -1,
            "send": 10,
            "wait": wait_ms,
            "receive": receive,
            "ssl": -1,
        },
        "_resourceType": rtype,
    }
    if error:
        entry["_error"] = error
    return entry


def build():
    entries = []

    # 1-3. 车辆列表：3 次重复调用（相隔 1.5s），第 1 次压缩正常
    resp_list = '{"code":0,"data":{"total":20,"items":[]}}'
    hdr_logged = [
        {"name": "Content-Type", "value": "application/json"},
        {"name": "Content-Encoding", "value": "gzip"},
        {"name": "X-Request-Id", "value": "req-0001"},
    ]
    entries.append(make_entry(0.0, "GET", "https://api.example.com/v1/vehicles?page=1&size=20",
                              time_ms=420, wait_ms=180, size=12800, resp_headers=hdr_logged,
                              resp_text=resp_list))
    entries.append(make_entry(1.5, "GET", "https://api.example.com/v1/vehicles?page=1&size=20",
                              time_ms=380, wait_ms=160, size=12100, resp_headers=hdr_logged,
                              resp_text=resp_list))
    entries.append(make_entry(3.0, "GET", "https://api.example.com/v1/vehicles?page=1&size=20",
                              time_ms=390, wait_ms=170, size=12800, resp_headers=hdr_logged,
                              resp_text=resp_list))

    # 4. 慢接口：车辆状态查询（TTFB 2.8s，总耗时 3.2s）
    entries.append(make_entry(4.0, "GET", "https://api.example.com/v1/vehicles/%s/status" % FAKE_VIN,
                              time_ms=3200, wait_ms=2800, size=2048, resp_text='{"code":0,"data":{"status":"online"}}'))

    # 5. 大响应：行程历史 900KB，无压缩，响应体含个人信息
    big_text = ('{"code":0,"data":{"items":[{"phone":"%s","email":"%s","vin":"%s",'
                '"idCard":"%s","note":"%s"}]}}' % (FAKE_PHONE, FAKE_EMAIL, FAKE_VIN, FAKE_IDCARD, "x" * 200))
    entries.append(make_entry(5.0, "GET", "https://api.example.com/v1/trips/history?page=1",
                              time_ms=1500, wait_ms=400, size=921600,
                              resp_headers=[{"name": "Content-Type", "value": "application/json; charset=utf-8"}],
                              resp_text=big_text))

    # 6. 登录：token 出现在 URL、Bearer 请求头、请求体密码
    entries.append(make_entry(
        7.0, "POST", "https://api.example.com/v1/auth/login?token=%s" % FAKE_JWT,
        time_ms=600, wait_ms=300, size=512,
        req_headers=[
            {"name": "Accept", "value": "application/json"},
            {"name": "Authorization", "value": "Bearer %s" % FAKE_BEARER},
            {"name": "X-Debug-Token", "value": FAKE_HEADER_SECRET},
        ],
        resp_headers=[
            {"name": "Content-Type", "value": "application/json"},
            {"name": "Set-Cookie", "value": "session=FAKE_SESSION_VALUE; HttpOnly; Secure"},
        ],
        post_json=json.dumps({"username": "demo", "password": FAKE_PASSWORD, "remember": True}),
        resp_text='{"code":0,"data":{"uid":"u_demo"}}',
    ))

    # 7. 服务端错误 500
    entries.append(make_entry(8.0, "GET", "https://api.example.com/v1/remote/command",
                              status=500, time_ms=2100, wait_ms=1500, size=300,
                              resp_text='{"code":500,"message":"internal error","trace":"%s"}' % FAKE_TRACE))

    # 8. 无响应（连接超时）；_error 中带证件号与 VIN（报告必须脱敏）
    entries.append(make_entry(9.0, "GET", "https://api.example.com/v1/coupons",
                              status=0, time_ms=2500, wait_ms=-1, size=0,
                              error="net::ERR_CONNECTION_TIMED_OUT url=https://api.example.com/v1/verify/%s?vin=%s" % (FAKE_IDCARD, FAKE_VIN),
                              resp_headers=[]))

    # 9. 明文 HTTP 请求
    entries.append(make_entry(10.0, "GET", "http://api.example.com/v1/notice",
                              time_ms=300, wait_ms=100, size=400, resp_text='{"code":0,"data":[]}'))

    # 10-11. 静态资源 app.js：两次请求、缺少缓存头
    entries.append(make_entry(0.2, "GET", "https://cdn.example.com/static/app.js",
                              time_ms=180, wait_ms=60, size=245760, mime="application/javascript",
                              req_headers=[{"name": "Accept", "value": "*/*"}], rtype="script"))
    entries.append(make_entry(25.0, "GET", "https://cdn.example.com/static/app.js",
                              time_ms=150, wait_ms=50, size=245760, mime="application/javascript",
                              req_headers=[{"name": "Accept", "value": "*/*"}], rtype="script"))

    # 12. 静态资源 logo.png：缓存头正常
    entries.append(make_entry(0.3, "GET", "https://cdn.example.com/static/logo.png",
                              time_ms=120, wait_ms=40, size=40960, mime="image/png",
                              req_headers=[{"name": "Accept", "value": "image/*"}],
                              resp_headers=[
                                  {"name": "Content-Type", "value": "image/png"},
                                  {"name": "Cache-Control", "value": "public, max-age=31536000, immutable"},
                                  {"name": "ETag", "value": '"logo-v1"'},
                              ], rtype="image"))

    # 13. 路径中嵌入手机号（应脱敏为 <redacted>）
    entries.append(make_entry(11.0, "GET", "https://api.example.com/v1/users/u%s/profile" % FAKE_PHONE,
                              time_ms=350, wait_ms=120, size=3000, resp_text='{"code":0,"data":{"nick":"demo"}}'))

    # 14. 正常接口（带 no-store，用于对照）
    entries.append(make_entry(12.0, "GET", "https://api.example.com/v1/user/settings",
                              time_ms=280, wait_ms=110, size=1024,
                              resp_headers=[
                                  {"name": "Content-Type", "value": "application/json"},
                                  {"name": "Cache-Control", "value": "no-store"},
                              ], resp_text='{"code":0,"data":{}}'))

    entries.sort(key=lambda e: e["startedDateTime"])
    return {
        "log": {
            "version": "1.2",
            "creator": {"name": "skill-contest-demo", "version": "1.0"},
            "browser": {"name": "DemoCarApp", "version": "1.0.0"},
            "pages": [],
            "entries": entries,
            "_comment": "虚构演示数据：所有域名、Token、手机号、VIN 均为测试用途，与真实用户/车辆无关。",
        }
    }


def main():
    parser = argparse.ArgumentParser(description="生成虚构演示 HAR 文件")
    parser.add_argument("--out", required=True, help="输出 HAR 路径")
    args = parser.parse_args()
    har = build()
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(har, fh, ensure_ascii=False, indent=2)
    print("生成 %s（%d 条请求，%d 字节）" % (args.out, len(har["log"]["entries"]), len(json.dumps(har))))


if __name__ == "__main__":
    main()
