#!/usr/bin/env python3
"""Start the Intelligence Hub on this computer.

    python run.py                 sample mode: invented data, no Google, no Asana (the default)
    python run.py --live          live mode: your Google sign-in and Drive (or set HUB_MODE=live in hub/.env)
    python run.py --reset-sample  start sample mode from fresh sample data
"""
import argparse, os, socket, sys, threading, webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.config import Settings, load_env



def is_free(port):
    with socket.socket() as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port)); return True
        except OSError:
            return False


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="use Google sign-in and Drive")
    g.add_argument("--demo", "--sample", action="store_true", help="use sample data, whatever hub/.env says")
    g.add_argument("--reset-sample", action="store_true", help="discard changes made in sample mode, then start it")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    load_env()
    cfg = Settings(demo=False if a.live else True if a.demo or a.reset_sample else None)
    if a.reset_sample and os.path.exists(cfg.db_path):
        os.remove(cfg.db_path)                # only demo.db; live data is in hub.db
    port = a.port or cfg.port
    if not is_free(port):
        # live mode needs the port that is registered with Google; sample mode can use any
        port = next((p for p in range(port + 1, port + 20) if is_free(p)), None) if cfg.demo and not a.port else None
        if port is None:
            sys.exit("The Hub's port is already in use. Is the Hub already open in another window?")
    import uvicorn
    from app.main import create_app
    app = create_app(cfg)
    url = f"http://localhost:{port}"          # not 127.0.0.1: Google sign-in is registered for localhost
    print(f"\n  Intelligence Hub, {'SAMPLE mode (invented data)' if cfg.demo else 'live mode'}: {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if not a.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    # 127.0.0.1 only: other computers on the network cannot connect
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
