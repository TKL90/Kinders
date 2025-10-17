import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import csv
import openpyxl
from datetime import datetime
import queue
import os
import re
from typing import List

import can
from can_interface import CanLogger


BUS_TYPE_OPTIONS = ["Socketcan", "Pcan", "Kvaser", "Vector", "Systec", "NI"]


def map_bus_type(ui_value: str) -> str:
    key = (ui_value or "").strip().lower()
    mapping = {
        "socketcan": "socketcan",
        "pcan": "pcan",
        "kvaser": "kvaser",
        "vector": "vector",
        "systec": "systec",
        "ni": "nican",
    }
    return mapping.get(key, key)


def detect_socketcan_channels() -> List[str]:
    # Look for CAN-like interfaces in /sys/class/net to avoid shelling out
    try:
        entries = os.listdir("/sys/class/net")
        # include vcan and slcan as they are valid channel names
        return [name for name in entries if re.match(r"^(can|vcan|slcan)[0-9]+$", name)]
    except Exception:
        return []


class CanTestApp:
    def __init__(self, root):
        self.root = root
        self.root.title("CANBUS Test Software")
        self.can_logger = None
        self.message_queue = queue.Queue()
        self.search_index = "1.0"
        self.setup_widgets()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.root.after(100, self.process_queue)

    def setup_widgets(self):
        # Connection settings
        conn_frame = ttk.LabelFrame(self.root, text="CAN Connection Settings")
        conn_frame.pack(padx=10, pady=5, fill="x")

        ttk.Label(conn_frame, text="Bus Type:").grid(row=0, column=0, padx=5, pady=5, sticky="w")
        self.bus_type_var = tk.StringVar(value="Socketcan")
        self.bus_type_menu = ttk.Combobox(conn_frame, textvariable=self.bus_type_var, values=BUS_TYPE_OPTIONS, state="readonly")
        self.bus_type_menu.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        ttk.Label(conn_frame, text="Channel:").grid(row=1, column=0, padx=5, pady=5, sticky="w")
        self.channel_var = tk.StringVar()
        self.channel_combo = ttk.Combobox(conn_frame, textvariable=self.channel_var)
        self.channel_combo.grid(row=1, column=1, padx=5, pady=5, sticky="ew")

        self.detect_btn = ttk.Button(conn_frame, text="Auto-Detect", command=self.detect_channels)
        self.detect_btn.grid(row=1, column=2, padx=5, pady=5, sticky="ew")

        self.connect_btn = ttk.Button(conn_frame, text="Connect", command=self.connect_to_can)
        self.connect_btn.grid(row=2, column=0, columnspan=3, pady=5)

        # Search area
        search_frame = ttk.LabelFrame(self.root, text="Search")
        search_frame.pack(padx=10, pady=5, fill="x")

        ttk.Label(search_frame, text="Search Term:").grid(row=0, column=0, padx=5, pady=5, sticky="w")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var)
        self.search_entry.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        self.search_btn = ttk.Button(search_frame, text="Search", command=self.find_text)
        self.search_btn.grid(row=0, column=2, padx=5, pady=5)

        # Data display and control
        data_frame = ttk.LabelFrame(self.root, text="CAN Data")
        data_frame.pack(padx=10, pady=5, fill="both", expand=True)

        self.data_display = tk.Text(data_frame, height=15, width=80, state='disabled')
        self.data_display.pack(padx=5, pady=5, fill="both", expand=True)
        self.data_display.tag_configure("highlight", background="yellow")

        ctrl_frame = ttk.Frame(data_frame)
        ctrl_frame.pack(fill="x")
        self.record_btn = ttk.Button(ctrl_frame, text="Start Record", state="disabled", command=self.start_record)
        self.record_btn.pack(side="left", padx=5, pady=5)
        self.stop_btn = ttk.Button(ctrl_frame, text="Stop Record & Save", state="disabled", command=self.stop_record)
        self.stop_btn.pack(side="left", padx=5, pady=5)

        # Transmit frame
        tx_frame = ttk.LabelFrame(self.root, text="Transmit")
        tx_frame.pack(padx=10, pady=5, fill="x")

        ttk.Label(tx_frame, text="ID (hex):").grid(row=0, column=0, padx=5, pady=5, sticky="w")
        self.tx_id_var = tk.StringVar(value="123")
        ttk.Entry(tx_frame, textvariable=self.tx_id_var, width=12).grid(row=0, column=1, padx=5, pady=5, sticky="w")

        self.tx_ext_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(tx_frame, text="Extended ID", variable=self.tx_ext_var).grid(row=0, column=2, padx=5, pady=5, sticky="w")

        ttk.Label(tx_frame, text="Data (hex, space-separated up to 8):").grid(row=1, column=0, padx=5, pady=5, sticky="w")
        self.tx_data_var = tk.StringVar(value="11 22 33 44 55 66 77 88")
        ttk.Entry(tx_frame, textvariable=self.tx_data_var).grid(row=1, column=1, columnspan=2, padx=5, pady=5, sticky="ew")

        self.tx_btn = ttk.Button(tx_frame, text="Send", state="disabled", command=self.transmit_message)
        self.tx_btn.grid(row=0, column=3, rowspan=2, padx=5, pady=5, sticky="nswe")

        # Make columns expand
        for frame in (conn_frame, search_frame, tx_frame):
            frame.grid_columnconfigure(1, weight=1)

    def detect_channels(self):
        bus_type_ui = self.bus_type_var.get()
        bustype = map_bus_type(bus_type_ui)
        channels: List[str] = []
        try:
            if bustype == "socketcan":
                channels = detect_socketcan_channels()
            # Other backends are vendor-specific; leave manual entry if not detected
            if not channels:
                messagebox.showwarning("No Channels Found", f"No channels detected for bus type '{bus_type_ui}'. Enter the channel manually.")
                self.channel_combo['values'] = []
                self.channel_var.set("")
            else:
                self.channel_combo['values'] = channels
                self.channel_var.set(channels[0])
        except Exception as e:
            messagebox.showerror("Detection Error", f"An error occurred during channel detection: {e}\nTry entering the channel manually.")
            self.channel_combo['values'] = []
            self.channel_var.set("")

    def connect_to_can(self):
        bus_type_ui = self.bus_type_var.get()
        bustype = map_bus_type(bus_type_ui)
        channel = self.channel_var.get().strip()
        if not channel:
            # provide a sensible default for socketcan
            if bustype == "socketcan":
                channel = "can0"
            elif bustype == "pcan":
                channel = "PCAN_USBBUS1"
        self.can_logger = CanLogger(channel, bustype)
        if self.can_logger.connect():
            self.connect_btn.config(text="Connected", state="disabled")
            self.record_btn.config(state="normal")
            self.tx_btn.config(state="normal")
            self.can_logger.start_listening(self.on_message_received)
        else:
            messagebox.showerror("Connection Error", "Failed to connect to the CAN bus. Check your hardware and settings.")

    def on_message_received(self, msg: can.Message):
        self.message_queue.put(msg)

    def process_queue(self):
        try:
            while True:
                msg = self.message_queue.get_nowait()
                self.update_data_display(msg)
        except queue.Empty:
            pass
        self.root.after(100, self.process_queue)

    def update_data_display(self, msg: can.Message):
        try:
            data_str = ' '.join(f'{byte:02X}' for byte in msg.data)
        except Exception:
            data_str = ""
        timestamp = getattr(msg, "timestamp", None)
        ts_str = f"{timestamp:.6f}" if isinstance(timestamp, (int, float)) else datetime.now().strftime("%H:%M:%S.%f")
        display_line = f"RX  Timestamp: {ts_str} ID: {msg.arbitration_id:03X} Data: {data_str}\n"

        self.data_display.config(state='normal')
        self.data_display.insert(tk.END, display_line)
        self.data_display.see(tk.END)
        self.data_display.config(state='disabled')

    def start_record(self):
        if self.can_logger:
            self.can_logger.start_recording()
            self.record_btn.config(text="Recording...", state="disabled")
            self.stop_btn.config(state="normal")
            self.data_display.config(state='normal')
            self.data_display.insert(tk.END, "--- Recording started ---\n")
            self.data_display.config(state='disabled')

    def stop_record(self):
        if self.can_logger:
            recorded_messages = self.can_logger.stop_recording()
            self.record_btn.config(text="Start Record", state="normal")
            self.stop_btn.config(state="disabled")
            self.data_display.config(state='normal')
            self.data_display.insert(tk.END, "--- Recording stopped ---\n")
            self.data_display.config(state='disabled')
            self.save_data(recorded_messages)

    def save_data(self, messages: List[can.Message]):
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("Excel files", "*.xlsx")],
        )
        if not file_path:
            return

        try:
            if file_path.endswith('.csv'):
                with open(file_path, 'w', newline='') as csvfile:
                    writer = csv.writer(csvfile)
                    writer.writerow(["Timestamp", "ID", "Data_Length", "Data"])
                    for msg in messages:
                        data_str = ' '.join(f'{byte:02X}' for byte in msg.data)
                        ts = getattr(msg, "timestamp", None)
                        ts_val = ts if isinstance(ts, (int, float)) else None
                        writer.writerow([ts_val, f"0x{msg.arbitration_id:03X}", msg.dlc, data_str])
            elif file_path.endswith('.xlsx'):
                workbook = openpyxl.Workbook()
                sheet = workbook.active
                sheet.title = "CAN Data"
                sheet.append(["Timestamp", "ID", "Data_Length", "Data"])
                for msg in messages:
                    data_str = ' '.join(f'{byte:02X}' for byte in msg.data)
                    ts = getattr(msg, "timestamp", None)
                    ts_val = ts if isinstance(ts, (int, float)) else None
                    sheet.append([ts_val, f"0x{msg.arbitration_id:03X}", msg.dlc, data_str])
                workbook.save(file_path)

            messagebox.showinfo("Success", f"Data saved to {file_path}")
        except Exception as e:
            messagebox.showerror("Save Error", f"An error occurred while saving the file: {e}")

    def find_text(self):
        search_term = self.search_var.get()
        if not search_term:
            messagebox.showwarning("Empty Search", "Please enter a search term.")
            return

        self.data_display.config(state='normal')
        self.data_display.tag_remove("highlight", "1.0", tk.END)

        start_index = "1.0"
        count = 0
        while True:
            pos = self.data_display.search(search_term, start_index, stopindex=tk.END, nocase=True)
            if not pos:
                break
            end_index = f"{pos}+{len(search_term)}c"
            self.data_display.tag_add("highlight", pos, end_index)
            start_index = end_index
            count += 1

        self.data_display.config(state='disabled')

        if count == 0:
            messagebox.showinfo("Search Result", f"'{search_term}' not found.")
        else:
            messagebox.showinfo("Search Result", f"Found {count} occurrence(s) of '{search_term}'.")

    def transmit_message(self):
        if not self.can_logger:
            messagebox.showwarning("Not Connected", "Connect to a CAN bus first.")
            return
        try:
            id_text = self.tx_id_var.get().strip()
            if id_text.lower().startswith("0x"):
                arb_id = int(id_text, 16)
            else:
                # interpret as hex for convenience
                arb_id = int(id_text, 16)
            data_text = self.tx_data_var.get().strip()
            data_bytes = [] if not data_text else [int(b, 16) for b in data_text.split()]
            if len(data_bytes) > 8:
                messagebox.showwarning("Data Too Long", "Classic CAN supports up to 8 bytes.")
                return
            ok = self.can_logger.send_message(arb_id, data_bytes, extended_id=self.tx_ext_var.get())
            if not ok:
                messagebox.showerror("Transmit Failed", "Failed to send CAN frame.")
                return
            # Echo TX to display
            data_str = ' '.join(f'{b:02X}' for b in data_bytes)
            self.data_display.config(state='normal')
            self.data_display.insert(tk.END, f"TX  Timestamp: {datetime.now().strftime('%H:%M:%S.%f')} ID: {arb_id:03X} Data: {data_str}\n")
            self.data_display.see(tk.END)
            self.data_display.config(state='disabled')
        except ValueError:
            messagebox.showerror("Invalid Input", "Please enter a valid hex ID and data bytes.")
        except Exception as e:
            messagebox.showerror("Error", f"Unexpected error: {e}")

    def on_closing(self):
        if self.can_logger:
            self.can_logger.disconnect()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = CanTestApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
