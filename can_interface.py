import threading
from typing import Callable, Iterable, List, Optional

import can


class CanLogger:
    def __init__(self, channel: str, bus_type: str):
        self.bus: Optional[can.BusABC] = None
        self.channel = channel
        self.bus_type = bus_type
        self.is_logging = False
        self.recorded_data: List[can.Message] = []
        self.listener_thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()

    def _normalize_bustype(self, bus_type: str) -> str:
        mapping = {
            "pcan": "pcan",
            "pcan-usb": "pcan",
            "kvaser": "kvaser",
            "vector": "vector",
            "socketcan": "socketcan",
            "socketcan_native": "socketcan",
            "systec": "systec",
            "ni": "nican",
            "nican": "nican",
        }
        key = (bus_type or "").strip().lower()
        # Accept UI-friendly names (capitalized)
        ui_map = {
            "ni": "nican",
            "systec": "systec",
            "kvaser": "kvaser",
            "pcan": "pcan",
            "vector": "vector",
            "socketcan": "socketcan",
        }
        if key in mapping:
            return mapping[key]
        if key in ui_map:
            return ui_map[key]
        return key  # best effort

    def connect(self) -> bool:
        try:
            bustype = self._normalize_bustype(self.bus_type)
            # Prefer can.Bus() factory
            self.bus = can.Bus(channel=self.channel, bustype=bustype)
            print(f"Connected to CAN bus on channel '{self.channel}' using '{bustype}'")
            return True
        except Exception as e:
            print(f"Failed to connect to CAN bus: {e}")
            self.bus = None
            return False

    def start_listening(self, callback: Callable[[can.Message], None]) -> None:
        if not self.bus:
            print("Cannot start listening: Not connected to a bus.")
            return
        if self.listener_thread and self.listener_thread.is_alive():
            return  # already listening

        self.stop_event.clear()
        self.listener_thread = threading.Thread(target=self._listen, args=(callback,), daemon=True)
        self.listener_thread.start()

    def _listen(self, callback: Callable[[can.Message], None]) -> None:
        try:
            while not self.stop_event.is_set():
                try:
                    msg = self.bus.recv(timeout=1.0) if self.bus else None
                except Exception as recv_error:
                    print(f"Error receiving CAN message: {recv_error}")
                    msg = None
                if msg is None:
                    continue
                try:
                    callback(msg)
                except Exception as cb_error:
                    print(f"Callback error: {cb_error}")
                if self.is_logging:
                    self.recorded_data.append(msg)
        except Exception as e:
            print(f"Listener thread stopped due to error: {e}")

    def start_recording(self) -> None:
        self.is_logging = True
        self.recorded_data = []
        print("CAN data recording started.")

    def stop_recording(self) -> List[can.Message]:
        self.is_logging = False
        print("CAN data recording stopped.")
        return list(self.recorded_data)

    def send_message(
        self,
        arbitration_id: int,
        data_bytes: Iterable[int],
        *,
        extended_id: bool = False,
        is_fd: bool = False,
        bitrate_switch: bool = False,
        remote_frame: bool = False,
    ) -> bool:
        if not self.bus:
            print("Cannot send: bus is not connected.")
            return False
        try:
            clean_data = bytearray(int(b) & 0xFF for b in data_bytes)
            msg = can.Message(
                arbitration_id=int(arbitration_id),
                data=clean_data,
                is_extended_id=bool(extended_id),
                is_fd=bool(is_fd),
                bitrate_switch=bool(bitrate_switch),
                is_remote_frame=bool(remote_frame),
            )
            self.bus.send(msg)
            return True
        except Exception as e:
            print(f"Failed to send message: {e}")
            return False

    def disconnect(self) -> None:
        self.stop_event.set()
        if self.listener_thread and self.listener_thread.is_alive():
            self.listener_thread.join(timeout=2.0)
        try:
            if self.bus is not None:
                self.bus.shutdown()
        except Exception as e:
            print(f"Error shutting down bus: {e}")
        finally:
            self.bus = None
