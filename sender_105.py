import tkinter as tk
from tkinter import scrolledtext, Menu, messagebox
import sys
import socket
import sqlite3
import threading
import datetime
import time
import cv2
import numpy as np
import os
import requests
try:
    import vlc
except ImportError:
    from os import environ
    vlc_path = 'C:\\Program Files\\VideoLAN\\VLC'
    environ['PATH'] += ';' + vlc_path
    import vlc

# Configuration
HOST = '0.0.0.0'  # Listen on all interfaces
NOTIF_PORT = 5001  # Notification port
STREAM_URL = 'http://192.168.56.4:8080/my_webcam_stream'  # Jetson MJPEG stream
VIDEO_DIR = 'C:/PyPro/recorded_videos'  # Directory for video chunks
CHUNK_SIZE_MB = 10  # 10 MB per chunk
FPS = 30  # Assumed FPS
DB_FILE = 'C:/PyPro/sqlite_datbase/notifications.db'  # Local SQLite on Windows
VIDEO_WIDTH = 640  # Match Jetson stream resolution
VIDEO_HEIGHT = 480

class VideoPlayer:
    def __init__(self, root):
        self.root = root
        self.root.title("Tkinter VLC Streaming Player")

        # VLC instance and media player
        self.instance = vlc.Instance()
        self.player = self.instance.media_player_new()

        # Video panel (set size to match stream)
        self.video_panel = tk.Frame(root, bg="black", width=VIDEO_WIDTH, height=VIDEO_HEIGHT)
        self.video_panel.pack(fill=tk.BOTH, expand=1)
        if sys.platform.startswith('win'):
            self.player.set_hwnd(self.video_panel.winfo_id())
        elif sys.platform.startswith('darwin'):
            self.player.set_cocoa_window(self.video_panel.winfo_id())
        else:
            self.player.set_xwindow(self.video_panel.winfo_id())

        # Control panel
        self.controls = tk.Frame(root)
        self.controls.pack(fill=tk.X, padx=10, pady=5)

        self.url_label = tk.Label(self.controls, text="Stream URL:")
        self.url_label.pack(side=tk.LEFT)

        self.url_entry = tk.Entry(self.controls, width=50)
        self.url_entry.pack(side=tk.LEFT, padx=5)
        self.url_entry.insert(0, STREAM_URL)

        self.play_button = tk.Button(self.controls, text="Play Stream", command=self.play_stream)
        self.play_button.pack(side=tk.LEFT, padx=5)

        self.stop_button = tk.Button(self.controls, text="Stop", command=self.stop_stream)
        self.stop_button.pack(side=tk.LEFT, padx=5)

        # Status label
        self.status_label = tk.Label(root, text="Status: Starting stream...")
        self.status_label.pack(fill=tk.X, padx=10, pady=5)

        # Dropdown menu
        menubar = Menu(root)
        root.config(menu=menubar)
        actions_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Actions", menu=actions_menu)
        actions_menu.add_command(label="Start Recording", command=self.start_recording)
        actions_menu.add_command(label="Stop Recording", command=self.stop_recording)
        actions_menu.add_command(label="Reset Notifications", command=self.reset_notifications)

        # Notification window
        self.notif_window = tk.Toplevel(root)
        self.notif_window.title("Notification Monitor")
        self.text_area = scrolledtext.ScrolledText(self.notif_window, width=60, height=20)
        self.text_area.pack(padx=10, pady=10)

        # Recording variables
        self.recording = False
        self.writer = None
        self.current_file = None
        self.chunk_count = 0
        self.frame_shape = (VIDEO_WIDTH, VIDEO_HEIGHT)

        # Create video directory
        os.makedirs(VIDEO_DIR, exist_ok=True)

        # Initialize SQLite
        init_db()

        # Start notification listener
        threading.Thread(target=receive_notifications, args=(self.text_area,), daemon=True).start()

        # Auto-start stream and recording
        self.root.after(100, self.auto_start)

    def auto_start(self):
        self.play_stream()
        self.start_recording()

    def play_stream(self):
        stream_url = self.url_entry.get()
        if stream_url:
            media = self.instance.media_new(stream_url)
            self.player.set_media(media)
            self.player.play()
            self.status_label.config(text="Status: Streaming")
            # Start frame capture for recording
            threading.Thread(target=self.capture_frames, daemon=True).start()

    def stop_stream(self):
        self.player.stop()
        if self.recording:
            self.stop_recording()
        self.status_label.config(text="Status: Stream stopped")

    def capture_frames(self):
        try:
            stream = requests.get(STREAM_URL, stream=True)
            if stream.status_code != 200:
                self.status_label.config(text="Status: Error - Failed to connect to stream")
                return

            bytes_data = bytes()
            while self.player.is_playing():
                for chunk in stream.iter_content(chunk_size=1024):
                    if not self.player.is_playing():
                        break
                    bytes_data += chunk
                    a = bytes_data.find(b'\xff\xd8')  # JPEG start
                    b = bytes_data.find(b'\xff\xd9')  # JPEG end
                    if a != -1 and b != -1:
                        jpg = bytes_data[a:b+2]
                        bytes_data = bytes_data[b+2:]
                        frame = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                        if frame is not None and self.recording:
                            self.record_frame(frame)
                        time.sleep(0.033)  # ~30 FPS
        except Exception as e:
            self.status_label.config(text=f"Status: Error - {e}")

    def record_frame(self, frame):
        if self.writer is None:
            self.start_new_chunk()
        self.writer.write(frame)
        if self.current_file and os.path.getsize(self.current_file) > CHUNK_SIZE_MB * 1024 * 1024:
            self.writer.release()
            self.start_new_chunk()

    def start_new_chunk(self):
        self.chunk_count += 1
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        self.current_file = os.path.join(VIDEO_DIR, f"video_chunk_{timestamp}_{self.chunk_count}.avi")
        fourcc = cv2.VideoWriter_fourcc(*'XVID')
        self.writer = cv2.VideoWriter(self.current_file, fourcc, FPS, self.frame_shape)
        print(f"Started new chunk: {self.current_file}")

    def start_recording(self):
        if not self.recording:
            self.recording = True
            messagebox.showinfo("Recording", "Recording started.")
        else:
            messagebox.showinfo("Recording", "Recording already in progress.")

    def stop_recording(self):
        if self.recording:
            self.recording = False
            if self.writer:
                self.writer.release()
                self.writer = None
            messagebox.showinfo("Recording", "Recording stopped.")
        else:
            messagebox.showinfo("Recording", "No recording in progress.")

    def reset_notifications(self):
        self.text_area.delete(1.0, tk.END)
        self.text_area.insert(tk.END, "Notification display cleared.\n")

    def on_close(self):
        self.player.stop()
        if self.recording and self.writer:
            self.writer.release()
        self.root.destroy()
        self.notif_window.destroy()

# SQLite initialization
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message TEXT NOT NULL,
            timestamp DATETIME NOT NULL
        )
    ''')
    conn.commit()
    conn.close()

# Log notification to database
def log_notification(message):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    timestamp = datetime.datetime.now()
    cursor.execute('INSERT INTO notifications (message, timestamp) VALUES (?, ?)', (message, timestamp))
    conn.commit()
    conn.close()

# Receive notifications
def receive_notifications(text_area):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, NOTIF_PORT))
        s.listen()
        print(f"Listening for notifications on {HOST}:{NOTIF_PORT}")
        while True:
            conn, addr = s.accept()
            with conn:
                data = conn.recv(1024)
                if data:
                    message = data.decode('utf-8')
                    text_area.insert(tk.END, message + '\n')
                    text_area.see(tk.END)
                    log_notification(message)

if __name__ == "__main__":
    root = tk.Tk()
    player_app = VideoPlayer(root)
    root.protocol("WM_DELETE_WINDOW", player_app.on_close)
    root.mainloop()