import os
import sys
import threading
import webbrowser
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS 

def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.dirname(os.path.abspath(__file__))

    return os.path.join(base_path, relative_path)

BASE_DIR = resource_path(".")
app = Flask(__name__)
CORS(app)


def clean_processes(raw_processes):
    processes = []

    for index, process in enumerate(raw_processes, start=1):
        process_id = str(process.get("id") or f"P{index}")
        arrival_time = int(process.get("arrivalTime", 0))
        burst_time = int(process.get("burstTime", 0))

        if arrival_time < 0:
            raise ValueError(f"{process_id} arrival time cannot be negative.")
        if burst_time <= 0:
            raise ValueError(f"{process_id} burst time must be greater than 0.")

        processes.append({
            "id": process_id,
            "arrivalTime": arrival_time,
            "burstTime": burst_time
        })

    if not processes:
        raise ValueError("Please add at least one process.")

    return processes


def add_metrics(scheduled_processes, timeline_steps):
    total_waiting_time = 0
    total_turnaround_time = 0

    # Kunin lamang ang mga totoong proseso (i-filter out ang IDLE)
    real_processes = [p for p in scheduled_processes if p["id"] != "IDLE"]
    unique_processes = {}
    
    for step in real_processes:
        p_id = step["id"]
        if p_id not in unique_processes:
            unique_processes[p_id] = {
                "id": p_id,
                "arrivalTime": step["arrivalTime"],
                "burstTime": step["burstTime"],
                "startTime": step["startTime"],
                "endTime": step["endTime"]
            }
        else:
            unique_processes[p_id]["startTime"] = min(unique_processes[p_id]["startTime"], step["startTime"])
            unique_processes[p_id]["endTime"] = max(unique_processes[p_id]["endTime"], step["endTime"])

    final_processes = list(unique_processes.values())

    for process in final_processes:
        turnaround_time = process["endTime"] - process["arrivalTime"]
        waiting_time = turnaround_time - process["burstTime"]

        process["waitingTime"] = waiting_time
        process["turnaroundTime"] = turnaround_time

        total_waiting_time += waiting_time
        total_turnaround_time += turnaround_time

    count = len(final_processes) if final_processes else 1

    return {
        "processes": final_processes,
        "ganttData": timeline_steps,
        "timeline": timeline_steps,
        "averageWaitingTime": round(total_waiting_time / count, 2),
        "averageTurnaroundTime": round(total_turnaround_time / count, 2)
    }


def calculate_fcfs(processes):
    sorted_processes = sorted(
        processes,
        key=lambda process: (process["arrivalTime"], process["id"])
    )
    current_time = 0
    timeline_steps = []
    scheduled_processes = []

    for process in sorted_processes:
        # Kung may gap sa pagitan ng kasalukuyang oras at arrival, lagyan ng IDLE
        if current_time < process["arrivalTime"]:
            timeline_steps.append({
                "id": "IDLE",
                "startTime": current_time,
                "endTime": process["arrivalTime"]
            })
            current_time = process["arrivalTime"]

        start_time = current_time
        end_time = start_time + process["burstTime"]

        step = {
            **process,
            "startTime": start_time,
            "endTime": end_time
        }
        timeline_steps.append(step)
        scheduled_processes.append(step)
        current_time = end_time

    return add_metrics(scheduled_processes, timeline_steps)


def calculate_sjf(processes):
    remaining_processes = processes[:]
    current_time = 0
    timeline_steps = []
    scheduled_processes = []

    while remaining_processes:
        available_processes = [
            process for process in remaining_processes
            if process["arrivalTime"] <= current_time
        ]

        if not available_processes:
            # Kung walang available, ibig sabihin idle ang CPU hanggang sa susunod na pinakamalapit na arrival
            next_arrival = min(process["arrivalTime"] for process in remaining_processes)
            timeline_steps.append({
                "id": "IDLE",
                "startTime": current_time,
                "endTime": next_arrival
            })
            current_time = next_arrival
            continue

        next_process = min(
            available_processes,
            key=lambda process: (
                process["burstTime"],
                process["arrivalTime"],
                process["id"]
            )
        )

        start_time = current_time
        end_time = start_time + next_process["burstTime"]

        step = {
            **next_process,
            "startTime": start_time,
            "endTime": end_time
        }
        timeline_steps.append(step)
        scheduled_processes.append(step)
        
        current_time = end_time
        remaining_processes.remove(next_process)

    return add_metrics(scheduled_processes, timeline_steps)


def calculate_rr(processes, quantum):
    if quantum <= 0:
        raise ValueError("Time quantum must be greater than 0.")

    sorted_processes = sorted(
        processes,
        key=lambda process: (process["arrivalTime"], process["id"])
    )
    remaining_times = {
        process["id"]: process["burstTime"] for process in sorted_processes
    }
    
    ready_queue = []
    timeline_steps = []
    current_time = 0
    next_process_index = 0

    while len([p for p in remaining_times if remaining_times[p] > 0]) > 0 or ready_queue or next_process_index < len(sorted_processes):
        # Ipasok ang mga bagong dating na proseso sa queue
        while (
            next_process_index < len(sorted_processes)
            and sorted_processes[next_process_index]["arrivalTime"] <= current_time
        ):
            ready_queue.append(sorted_processes[next_process_index])
            next_process_index += 1

        if not ready_queue:
            # Kung walang laman ang queue pero may parating pang proseso, mag-insert ng IDLE block
            if next_process_index < len(sorted_processes):
                next_arrival = sorted_processes[next_process_index]["arrivalTime"]
                timeline_steps.append({
                    "id": "IDLE",
                    "startTime": current_time,
                    "endTime": next_arrival
                })
                current_time = next_arrival
                continue
            else:
                break

        process = ready_queue.pop(0)
        process_id = process["id"]

        start_time = current_time
        time_slice = min(quantum, remaining_times[process_id])
        current_time += time_slice
        remaining_times[process_id] -= time_slice

        timeline_steps.append({
            "id": process_id,
            "arrivalTime": process["arrivalTime"],
            "burstTime": process["burstTime"],
            "startTime": start_time,
            "endTime": current_time
        })

        # Ipasok ang mga dumating habang nagpapatakbo ng slice
        while (
            next_process_index < len(sorted_processes)
            and sorted_processes[next_process_index]["arrivalTime"] <= current_time
        ):
            ready_queue.append(sorted_processes[next_process_index])
            next_process_index += 1

        if remaining_times[process_id] > 0:
            ready_queue.append(process)

    return add_metrics(timeline_steps, timeline_steps)


@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/calculate", methods=["POST"])
def calculate():
    try:
        data = request.get_json() or {}
        processes = clean_processes(data.get("processes", []))
        algorithm = str(data.get("algorithm", "FCFS")).upper()
        
        quantum_input = data.get("quantum")
        if quantum_input is None or str(quantum_input).strip() == "":
            quantum = 1
        else:
            quantum = int(quantum_input)

        if algorithm in ["FCFS", "FIRST-COME, FIRST-SERVED"]:
            result = calculate_fcfs(processes)
        elif algorithm in ["SJF", "SHORTEST JOB FIRST"]:
            result = calculate_sjf(processes)
        elif algorithm in ["RR", "ROUND ROBIN"]:
            result = calculate_rr(processes, quantum)
        else:
            result = calculate_fcfs(processes)

        return jsonify(result)

    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400


if __name__ == "__main__":
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:5050")).start()
    app.run(debug=False, port=5050, use_reloader=False)
