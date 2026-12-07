import tkinter as tk
from tkinter import ttk, messagebox
import subprocess
import webbrowser
import threading
import urllib.request
import urllib.parse
import json
import os
import time
import queue
import signal
import atexit

os.environ["PATH"] += ":/usr/local/bin:/opt/homebrew/bin"

CONTEXT = "k3d-verimlops"
NAMESPACE = "verimlops-research"

BG = "#0f172a"
PANEL = "#1e293b"
WHITE = "#f8fafc"
MUTED = "#94a3b8"
GREEN = "#4ade80"
BLUE = "#60a5fa"
YELLOW = "#fbbf24"

TOOLS = {
    "Prediction API": ("taxi-api", 8000, "/docs"),
    "Grafana": ("grafana", 3000, ""),
    "MLflow": ("mlflow", 5000, ""),
    "Prometheus": ("prometheus", 9090, ""),
    "Jaeger": ("jaeger", 16686, ""),
}

HEALTH_PATHS = {
    "Prediction API": "/health/ready",
    "Grafana": "/api/health",
    "MLflow": "/health",
    "Prometheus": "/-/ready",
    "Jaeger": "/",
}

processes = {}
process_lock = threading.RLock()
connection_lock = threading.Lock()
ui_queue = queue.Queue()

auto_connect = threading.Event()
closing = threading.Event()

auto_connect.set()


def kubectl(*args):
    return subprocess.check_output(
        [
            "kubectl",
            "--context", CONTEXT,
            "-n", NAMESPACE,
            *args
        ],
        text=True,
        stderr=subprocess.STDOUT,
        timeout=20
    )


def request_json(url, data=None):
    body = (
        json.dumps(data).encode()
        if data is not None
        else None
    )

    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json"
        }
    )

    with urllib.request.urlopen(
        request, timeout=8
    ) as response:
        return json.loads(response.read())


def service_available(name):
    _, port, _ = TOOLS[name]

    url = (
        f"http://127.0.0.1:{port}"
        f"{HEALTH_PATHS[name]}"
    )

    try:
        with urllib.request.urlopen(
            url, timeout=2
        ) as response:
            return 200 <= response.status < 300
    except Exception:
        return False


def process_ui_queue():
    while not closing.is_set():
        try:
            callback = ui_queue.get_nowait()
        except queue.Empty:
            break

        callback()

    if not closing.is_set():
        root.after(100, process_ui_queue)


def log(message):
    def update():
        output.insert(
            tk.END,
            time.strftime("[%H:%M:%S] ")
            + message + "\n"
        )
        output.see(tk.END)

    ui_queue.put(update)


def set_value(variable, value):
    ui_queue.put(lambda: variable.set(value))


def background(function):
    def worker():
        try:
            function()
        except Exception as error:
            log(str(error))

    threading.Thread(
        target=worker,
        daemon=True
    ).start()


def prometheus_query(query):
    url = (
        "http://127.0.0.1:9090/api/v1/query?"
        + urllib.parse.urlencode({"query": query})
    )

    response = request_json(url)
    results = response["data"]["result"]

    if not results:
        return None

    return float(results[0]["value"][1])


def stop_process(process):
    if process.poll() is None:
        process.terminate()

        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def connect_service(name):
    service, port, _ = TOOLS[name]

    if closing.is_set() or not auto_connect.is_set():
        return False

    # Reuse an existing reachable endpoint.
    if service_available(name):
        return True

    with process_lock:
        existing = processes.get(name)

        if existing and existing.poll() is None:
            stop_process(existing)

        if closing.is_set() or not auto_connect.is_set():
            return False

        log(f"Connecting {name} on port {port}...")

        process = subprocess.Popen(
            [
                "kubectl",
                "--context", CONTEXT,
                "-n", NAMESPACE,
                "port-forward",
                "--address", "127.0.0.1",
                f"svc/{service}",
                f"{port}:{port}"
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        processes[name] = process

    # Wait for the service instead of using
    # a fixed startup delay.
    for _ in range(10):
        if closing.is_set() or not auto_connect.is_set():
            return False

        if process.poll() is not None:
            log(
                f"{name}: port-forward exited. "
                "Check the deployment or local port."
            )
            return False

        if service_available(name):
            log(f"{name}: connected.")
            return True

        time.sleep(1)

    log(f"{name}: service not ready.")
    return False


def start_system():
    if not connection_lock.acquire(blocking=False):
        return

    try:
        if closing.is_set() or not auto_connect.is_set():
            return

        set_value(connection_status, "Connecting...")
        log("Checking Kubernetes connection...")

        try:
            kubectl("get", "pods")
        except Exception:
            set_value(
                connection_status,
                "Kubernetes unavailable"
            )

            log(
                "Cannot reach Kubernetes. "
                "Check Docker Desktop and the k3d cluster."
            )
            return

        connected = 0

        for name in TOOLS:
            if closing.is_set() or not auto_connect.is_set():
                return

            if connect_service(name):
                connected += 1

        if not auto_connect.is_set():
            return

        set_value(
            connection_status,
            f"{connected}/{len(TOOLS)} services connected"
        )

        log(
            f"Connection check: "
            f"{connected}/{len(TOOLS)} services available."
        )

        refresh_status()

    finally:
        connection_lock.release()


def monitor_connections():
    while not closing.wait(15):
        if not auto_connect.is_set():
            continue

        unavailable = [
            name for name in TOOLS
            if not service_available(name)
        ]

        if unavailable:
            log(
                "Reconnecting unavailable services: "
                + ", ".join(unavailable)
            )
            start_system()


def connect_button_clicked():
    auto_connect.set()
    background(start_system)


def refresh_status():
    try:
        request_json(
            "http://127.0.0.1:8000/health/ready"
        )

        set_value(health, "Ready")

        version = request_json(
            "http://127.0.0.1:8000/version"
        )

        set_value(
            active_model,
            version.get("model", "Unknown")
        )

        log("Model identity:")
        log(json.dumps(version, indent=2))

    except Exception as error:
        set_value(health, "Unavailable")
        set_value(active_model, "Unknown")
        log(f"API connection: {error}")

    try:
        latency = prometheus_query(
            '1000 * histogram_quantile(0.95, '
            'sum by (le) (rate('
            'http_request_duration_highr_seconds_bucket'
            '{job="taxi-services",'
            'instance="taxi-api:8000"}[1m])))'
        )

        if latency is None or latency != latency:
            set_value(p95_latency, "No data")
        else:
            set_value(
                p95_latency,
                f"{latency:.2f} ms"
            )

        errors = prometheus_query(
            '100 * (sum(rate(http_requests_total'
            '{job="taxi-services",'
            'instance="taxi-api:8000",'
            'status=~"5.."}[1m])) or vector(0))'
            ' / sum(rate(http_requests_total'
            '{job="taxi-services",'
            'instance="taxi-api:8000"}[1m]))'
        )

        if errors is None or errors != errors:
            set_value(error_rate, "No data")
        else:
            set_value(
                error_rate,
                f"{errors:.2f}%"
            )

    except Exception as error:
        set_value(p95_latency, "Unavailable")
        set_value(error_rate, "Unavailable")
        log(f"Prometheus connection: {error}")


def generate_prediction():
    try:
        location = int(pickup_location.get())

        if not 1 <= location <= 265:
            raise ValueError

        data = {
            "pickup_datetime": pickup_time.get(),
            "pickup_location_id": location
        }

    except ValueError:
        messagebox.showerror(
            "Invalid input",
            "Pickup location must be between 1 and 265."
        )
        return

    def predict():
        try:
            log("Sending prediction request...")

            result = request_json(
                "http://127.0.0.1:8000/predict",
                data
            )

            seconds = float(
                result["trip_duration_seconds"]
            )

            set_value(
                prediction,
                f"{seconds / 60:.2f} minutes"
            )

            log(json.dumps(result, indent=2))

        except Exception as error:
            set_value(prediction, "Prediction failed")
            log(f"Prediction error: {error}")

    background(predict)


def open_tool(name):
    _, port, path = TOOLS[name]

    def open_service():
        if not service_available(name):
            auto_connect.set()
            start_system()

        if service_available(name):
            webbrowser.open(
                f"http://127.0.0.1:{port}{path}"
            )
        else:
            log(f"{name} is currently unavailable.")

    background(open_service)


def cleanup_processes():
    with process_lock:
        for process in processes.values():
            stop_process(process)

        processes.clear()


def stop_connections():
    auto_connect.clear()
    cleanup_processes()

    health.set("Disconnected")
    active_model.set("Unknown")
    p95_latency.set("--")
    error_rate.set("--")
    connection_status.set("Disconnected")

    log("Automatic reconnection disabled.")
    log("Dashboard-managed connections stopped.")


def close_window():
    closing.set()
    auto_connect.clear()
    cleanup_processes()
    root.destroy()


atexit.register(cleanup_processes)


root = tk.Tk()
root.title("VeriMLOps Research Dashboard")
root.geometry("1050x850")
root.configure(bg=BG)

health = tk.StringVar(value="Not connected")
active_model = tk.StringVar(value="Unknown")
p95_latency = tk.StringVar(value="--")
error_rate = tk.StringVar(value="--")
prediction = tk.StringVar(value="No prediction yet")

connection_status = tk.StringVar(
    value="Starting..."
)

pickup_time = tk.StringVar(
    value="2025-10-15T14:30:00"
)

pickup_location = tk.StringVar(value="161")


def heading(parent, text):
    tk.Label(
        parent,
        text=text,
        font=("Arial", 16, "bold"),
        bg=BG,
        fg=WHITE
    ).pack(anchor="w", pady=(15, 8))


def button(parent, text, command):
    return ttk.Button(
        parent,
        text=text,
        command=command
    )


header = tk.Frame(root, bg=BG)
header.pack(fill="x", padx=25, pady=20)

tk.Label(
    header,
    text="VeriMLOps",
    font=("Arial", 30, "bold"),
    bg=BG,
    fg=WHITE
).pack(anchor="w")

tk.Label(
    header,
    text="Self-Verifying and Adaptive Agents for MLOps",
    font=("Arial", 14),
    bg=BG,
    fg=MUTED
).pack(anchor="w")

tk.Label(
    header,
    textvariable=connection_status,
    font=("Arial", 12, "bold"),
    bg=BG,
    fg=BLUE
).pack(anchor="w", pady=(8, 0))

main = tk.Frame(root, bg=BG)
main.pack(fill="both", expand=True, padx=25)

controls = tk.Frame(main, bg=BG)
controls.pack(fill="x")

button(
    controls,
    "Connect System",
    connect_button_clicked
).pack(side="left", padx=(0, 8))

button(
    controls,
    "Refresh Status",
    lambda: background(refresh_status)
).pack(side="left", padx=8)

button(
    controls,
    "Stop Connections",
    stop_connections
).pack(side="left", padx=8)

heading(main, "System Overview")

cards = tk.Frame(main, bg=BG)
cards.pack(fill="x")

for index, (label, variable) in enumerate([
    ("API Readiness", health),
    ("Active Model", active_model),
    ("P95 Latency", p95_latency),
    ("HTTP 5xx Rate", error_rate)
]):
    card = tk.Frame(
        cards,
        bg=PANEL,
        padx=15,
        pady=18
    )

    card.grid(
        row=0,
        column=index,
        sticky="nsew",
        padx=4
    )

    cards.columnconfigure(index, weight=1)

    tk.Label(
        card,
        text=label,
        bg=PANEL,
        fg=MUTED,
        font=("Arial", 12)
    ).pack(anchor="w")

    tk.Label(
        card,
        textvariable=variable,
        bg=PANEL,
        fg=GREEN,
        font=("Arial", 18, "bold")
    ).pack(anchor="w", pady=8)

heading(main, "Generate Taxi Prediction")

form = tk.Frame(
    main,
    bg=PANEL,
    padx=20,
    pady=15
)

form.pack(fill="x")

tk.Label(
    form,
    text="Pickup Date and Time",
    bg=PANEL,
    fg=WHITE
).grid(row=0, column=0, sticky="w")

ttk.Entry(
    form,
    textvariable=pickup_time,
    width=30
).grid(row=1, column=0, padx=(0, 20), pady=8)

tk.Label(
    form,
    text="Pickup Location ID",
    bg=PANEL,
    fg=WHITE
).grid(row=0, column=1, sticky="w")

ttk.Entry(
    form,
    textvariable=pickup_location,
    width=15
).grid(row=1, column=1, pady=8)

button(
    form,
    "Generate Prediction",
    generate_prediction
).grid(row=1, column=2, padx=20)

tk.Label(
    form,
    textvariable=prediction,
    bg=PANEL,
    fg=GREEN,
    font=("Arial", 20, "bold")
).grid(
    row=2,
    column=0,
    columnspan=3,
    sticky="w",
    pady=10
)

heading(main, "Monitoring Tools")

tools_frame = tk.Frame(main, bg=BG)
tools_frame.pack(fill="x")

for name in TOOLS:
    button(
        tools_frame,
        name,
        lambda tool=name: open_tool(tool)
    ).pack(side="left", padx=5)

heading(main, "System Activity and Evidence")

output = tk.Text(
    main,
    bg=PANEL,
    fg=WHITE,
    font=("Courier", 11),
    height=12,
    relief="flat"
)

output.pack(
    fill="both",
    expand=True,
    pady=(0, 20)
)

root.protocol("WM_DELETE_WINDOW", close_window)

signal.signal(
    signal.SIGTERM,
    lambda *_: ui_queue.put(close_window)
)

signal.signal(
    signal.SIGINT,
    lambda *_: ui_queue.put(close_window)
)

# Process background updates safely.
root.after(100, process_ui_queue)

# Automatically connect when the dashboard opens.
root.after(500, connect_button_clicked)

# Monitor and reconnect interrupted services.
background(monitor_connections)

root.mainloop()
