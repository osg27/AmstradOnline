"""Local static server for Atari ST Link Play tests (never used in production).

Serves frontend/public at /, this folder at /__sttest/, and substitutes a test
Hatari core for /emulatorjs/data/cores/hatari-wasm.data, so the production
core file is never replaced. Local-only files are passed by path, never copied:
  --core PATH         test core archive (WebGL2 browsers), e.g. .tmp-hatari-build/out/hatari-wasm-serial.data
  --legacy-core PATH  legacy core archive (browsers without WebGL2, incl. headless Chrome)
  --game PATH   optional disk image served as /__sttest/game.st
"""
import argparse, functools, http.server, pathlib
here = pathlib.Path(__file__).resolve().parent
public = here.parents[1] / "public"
ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8766)
ap.add_argument("--core")
ap.add_argument("--legacy-core")
ap.add_argument("--game")
args = ap.parse_args()
extra = {"/__sttest/game.st": args.game}
if args.core:
    extra["/emulatorjs/data/cores/hatari-wasm.data"] = args.core
if args.legacy_core:
    extra["/emulatorjs/data/cores/hatari-legacy-wasm.data"] = args.legacy_core

class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if extra.get(clean):
            return extra[clean]
        if clean.startswith("/__sttest/"):
            return str(here / clean[len("/__sttest/"):])
        return super().translate_path(path)
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()
    def log_message(self, *a):
        pass

http.server.ThreadingHTTPServer(("127.0.0.1", args.port), functools.partial(Handler, directory=str(public))).serve_forever()
