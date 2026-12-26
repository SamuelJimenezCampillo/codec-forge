#!/usr/bin/env python3
"""Auditoría visual de Codec Forge por CDP (sin Playwright).

Captura cada vista a 1440/768/390 px y mide si la página desborda en
horizontal. Requiere el Chrome headless con --remote-debugging-port
(p. ej. 9222) y la app arrancada. Dependencias: requests, websocket-client.

    CF_APP_URL=http://127.0.0.1:8099/ CF_CDP_URL=http://127.0.0.1:9222 \
        python3 scripts/design_audit.py --out /tmp/auditoria

Salida: PNG por vista/viewport y auditoria.json con scrollWidth, ancho de
ventana y elementos que se salen. Código de salida 1 si algo desborda.
"""
import argparse
import base64
import json
import os
import sys
import time

import requests
import websocket

VIEWS = ["home", "lib", "pending", "queue", "tests", "presets", "settings"]
SIZES = [("desktop", 1440, 900, False), ("tablet", 768, 1024, True), ("mobile", 390, 844, True)]

OVERFLOW_JS = r"""
(() => {
  const vw = innerWidth, out = [];
  for (const el of document.querySelectorAll('#table thead th, #table tbody tr:first-child td')) {
    out.push(['celda', el.tagName.toLowerCase(), Math.round(el.getBoundingClientRect().right)]);
  }
  const wide = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.right > vw + 1) wide.push([el.tagName.toLowerCase(), el.id || el.className, Math.round(r.right)]);
  }
  return {vw, sw: document.documentElement.scrollWidth,
          header: document.querySelector('#table thead')?.innerText.replace(/\s+/g, ' ').trim() || '',
          celdas: out.slice(0, 30), wide: wide.slice(0, 10)};
})()
"""


class Page:
    def __init__(self, cdp):
        self.cdp = cdp.rstrip("/")
        ver = requests.get(self.cdp + "/json/version", timeout=10).json()
        self.bws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
        target = requests.put(self.cdp + "/json/new?about:blank", timeout=10).json()
        self.tid = target.get("id")
        self.tws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
        self.mid = 0
        for method in ("Page.enable", "Runtime.enable"):
            self.send(method)
        self.send("Network.enable")
        self.send("Network.setCacheDisabled", cacheDisabled=True)

    def send(self, method, **params):
        self.mid += 1
        mid = self.mid
        self.tws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.tws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def size(self, w, h, mobile=False):
        self.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)

    def goto(self, url, wait=1.5):
        self.send("Page.navigate", url=url)
        for _ in range(40):
            time.sleep(0.25)
            try:
                if self.js("document.readyState") == "complete":
                    break
            except Exception:
                pass
        time.sleep(wait)

    def js(self, expr):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(str(r["exceptionDetails"]))
        return r.get("result", {}).get("value")

    def shot(self, path):
        data = self.send("Page.captureScreenshot", format="png")["data"]
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(data))

    def close(self):
        for ws in (self.tws, self.bws):
            try:
                ws.close()
            except Exception:
                pass
        if self.tid:
            try:
                requests.get(self.cdp + f"/json/close/{self.tid}", timeout=5)
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default=os.environ.get("CF_APP_URL", "http://127.0.0.1:8099/"))
    ap.add_argument("--cdp", default=os.environ.get("CF_CDP_URL", "http://127.0.0.1:9222"))
    ap.add_argument("--out", default="auditoria")
    ap.add_argument("--views", default=",".join(VIEWS))
    ap.add_argument("--sizes", default="desktop,tablet,mobile")
    ap.add_argument("--theme", help="id de tema (light, oled…) aplicado desde Ajustes antes de capturar")
    args = ap.parse_args()

    views = [v.strip() for v in args.views.split(",") if v.strip()]
    sizes = [s for s in SIZES if s[0] in args.sizes.split(",")]
    os.makedirs(args.out, exist_ok=True)
    page = Page(args.cdp)
    report = []
    bad = 0
    original = None
    try:
        page.goto(args.app)
        # el selector de temas guarda al instante: recordamos el del usuario
        original = page.js("(typeof state !== 'undefined' && state.settings) ? state.settings.theme : null")
        for sname, w, h, mobile in sizes:
            page.size(w, h, mobile)
            page.goto(args.app)
            if args.theme:
                page.js("document.querySelector('#tab-settings').click()")
                time.sleep(0.8)
                page.js(f"document.querySelector('[data-theme-pick=\"{args.theme}\"]').click()")
                time.sleep(0.5)
            for view in views:
                sel = "#presetsbtn" if view == "presets" else f"#tab-{view}"
                page.js(f"document.querySelector('{sel}').click()")
                time.sleep(1.0)
                page.shot(os.path.join(args.out, f"{view}-{sname}.png"))
                data = page.js(OVERFLOW_JS)
                data.update({"vista": view, "viewport": sname, "pixel": w})
                report.append(data)
                over = data["sw"] > data["vw"]
                bad += over
                print(f"{'DESBORDA' if over else 'ok'} {view:9s} {sname:7s} "
                      f"sw={data['sw']} vw={data['vw']} celdas={len(data['celdas'])}", flush=True)
    finally:
        if args.theme and original and original != args.theme:
            try:
                page.size(1440, 900, False)
                page.goto(args.app)
                page.js("document.querySelector('#tab-settings').click()")
                time.sleep(0.8)
                page.js(f"document.querySelector('[data-theme-pick=\"{original}\"]').click()")
                time.sleep(0.6)
                print(f"tema restaurado a {original}")
            except Exception as exc:
                print(f"no se pudo restaurar el tema ({original}): {exc}", file=sys.stderr)
        page.close()
    with open(os.path.join(args.out, "auditoria.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"{len(report)} capturas, {bad} con desbordamiento horizontal")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
