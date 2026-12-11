import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

HOST = "127.0.0.1"
FLASK_TIMEOUT = 10


def check_port(port):
    with socket.socket() as connection:
        connection.settimeout(0.5)
        if connection.connect_ex((HOST, port)) == 0:
            raise RuntimeError(f"Port {port} er optaget. Stop serveren, eller vælg en anden port.")


def wait_for_flask(process, url):
    deadline = time.monotonic() + FLASK_TIMEOUT
    with httpx.Client(timeout=0.5, trust_env=False) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Flask afsluttede med kode {process.returncode}.")
            try:
                response = client.get(f"{url}/health")
                if response.is_success:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.1)
    raise RuntimeError(f"Flask svarede ikke på {url}/health inden for {FLASK_TIMEOUT} sekunder.")


def stop_processes(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description="Start Flask og Streamlit til Frokostordning.")
    parser.add_argument(
        "--api-port",
        type=int,
        default=os.environ.get("FROKOST_API_PORT", "5001"),
        help="Flasks port. Standard er 5001 eller FROKOST_API_PORT.",
    )
    parser.add_argument(
        "--streamlit-port",
        type=int,
        default=os.environ.get("STREAMLIT_SERVER_PORT", "8501"),
        help="Streamlits port. Standard er 8501 eller STREAMLIT_SERVER_PORT.",
    )
    args = parser.parse_args()

    processes: list[subprocess.Popen[bytes]] = []
    try:
        api_port = args.api_port
        ui_port = args.streamlit_port
        if not all(1 <= port <= 65535 for port in (api_port, ui_port)):
            raise ValueError("Portnumre skal ligge mellem 1 og 65535.")
        if api_port == ui_port:
            raise ValueError("Flask og Streamlit skal have hver sin port.")
        check_port(api_port)
        check_port(ui_port)

        api_url = f"http://{HOST}:{api_port}"
        flask = subprocess.Popen([
            sys.executable, "-m", "flask", "--app", "backend.api", "--no-debug", "run",
            "--host", HOST, "--port", str(api_port), "--no-reload",
        ])
        processes.append(flask)
        wait_for_flask(flask, api_url)

        script = Path(__file__).with_name("main.py")
        streamlit = subprocess.Popen([
            sys.executable, "-m", "streamlit", "run", str(script),
            "--server.address", HOST, "--server.port", str(ui_port), "--server.headless", "false",
        ], env={**os.environ, "FROKOST_API_URL": api_url})
        processes.append(streamlit)

        while flask.poll() is None and streamlit.poll() is None:
            time.sleep(0.2)
        if flask.returncode is not None:
            raise RuntimeError(f"Flask afsluttede med kode {flask.returncode}.")
        return streamlit.returncode
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Frokostordning kunne ikke køre. {error}", file=sys.stderr)
        return 1
    finally:
        stop_processes(processes)
